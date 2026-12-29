"""Native EasyEDA copy-only repair, independently rechecked after save/reopen."""
from __future__ import annotations

import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

from .drc import load_any_result
from .engine import Engine, EngineError, _manifest_of, collect, script_dir
from .eprj3 import open_project
from .kicad import write_json_new
from .layout import check_layout
from .material import parse_stackup
from .netlist import load_netlist

SCHEMA = "boardphase.easyeda-repair/1"


def _files(root: Path) -> dict[str, str]:
    # Hash only the selected project directory, excluding VCS and local caches.
    result = {}
    for p in root.rglob("*"):
        rel = p.relative_to(root)
        if any(part.startswith(".") or part in {"__pycache__", "node_modules"} for part in rel.parts):
            continue
        if p.is_symlink():
            raise ValueError("试修不接受工程目录中的符号链接")
        if p.is_file():
            with p.open("rb") as stream:
                result[rel.as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def _snapshot(project: Path) -> dict[tuple, dict]:
    """Document-scoped final records, preserving all design payloads except DOCHEAD metadata."""
    p = open_project(project)
    result = {}
    if len(p.pcbs) != 1:
        raise ValueError("当前试修只支持单 PCB 的工程")
    for doc in p.documents:
        if doc.bad_lines:
            raise ValueError("源文件有无法解析的记录，拒绝试修")
        key = None
        for row in doc.records:
            if row.elem_type == "DOCHEAD":
                key = (doc.path.relative_to(p.root).as_posix(), row.payload.get("uuid"),
                       row.payload.get("docType"))
                if not key[1] or not key[2]:
                    raise ValueError("文档头缺少持久标识")
            elif key is None:
                raise ValueError("记录没有所属文档头")
            else:
                rid = (*key,row.elem_type,row.elem_id)
                if row.deleted:
                    result.pop(rid,None)
                else:
                    result[rid] = row.payload
    return result


def _expect(before: dict, attempts: list[dict]) -> dict:
    expected = dict(before)
    for a in attempts:
        if a.get("status") != "accepted_candidate":
            continue
        hits = [k for k in expected if k[-2:] == ("LINE",a["uuid"]) and k[2] == "PCB"]
        if len(hits) != 1:
            raise ValueError("目标线无法唯一映射到持久 PCB 文件")
        k = hits[0]
        if expected[k].get("width") != a["beforeMil"]:
            raise ValueError("持久线宽和编辑器报告不一致")
        expected[k] = {**expected[k],"width":a["afterMil"]}
    return expected


def _load(root: Path) -> dict:
    pcb = load_any_result(root / "pcb-drc.json")
    sch = load_any_result(root / "sch-drc.json")
    raw = json.loads((root / "pcb-drc.json").read_text(encoding="utf-8-sig"))["value"]
    if not pcb.complete or not sch.complete or raw.get("source")!="checkDetailed":
        raise ValueError("引擎 DRC 不完整或不是重新检查")
    net = load_netlist(root / "netlist.json")
    stack = parse_stackup(json.loads((root / "stackup.json").read_text(encoding="utf-8-sig")))
    if stack is None or not stack.layers or not stack.unit_known:
        raise ValueError("叠层资料无法确认")
    return dict(pcb=raw["value"]["violations"],sch=sch,net=net,stack=stack)


def _pcb_bag(rows: list[dict]) -> Counter:
    return Counter(json.dumps({k:v for k,v in r.items() if k!="globalIndex"},
                              sort_keys=True,ensure_ascii=False) for r in rows)


def _gate(a: dict,b: dict,attempts: list[dict]) -> None:
    if _pcb_bag(b["pcb"]) - _pcb_bag(a["pcb"]):
        raise ValueError("重新打开副本后存在新增或变化的 PCB 判词")
    if (a["sch"].findings!=b["sch"].findings or a["sch"].locations!=b["sch"].locations
        or a["sch"].total_count!=b["sch"].total_count):
        raise ValueError("重新打开副本后原理图判词发生变化")
    if a["net"] != b["net"] or a["stack"] != b["stack"]:
        raise ValueError("重新打开副本后网表或叠层发生变化")
    for row in attempts:
        if row["status"]=="accepted_candidate" and any(
            r.get("obj1")==row["uuid"] and r.get("errorType")=="Track Error" and r.get("ruleName")==row["rule"]
            for r in b["pcb"]
        ):
            raise ValueError("重新打开副本后目标违规再次出现")


def _fresh_collect(path: Path, out: Path, exe: str) -> dict:
    rows=collect(path,out,engine=exe)
    if len(rows)!=4 or any(not row.ok for row in rows):
        raise ValueError("原生完整采集失败："+"；".join(r.detail for r in rows if not r.ok))
    return _load(out)


def _close(cli: Engine, sid: str) -> None:
    result=cli.run("session","close",sid,"--destroy",timeout=30)
    if not result.get("ok"):
        raise ValueError("独立候选会话未正常关闭")


def easyeda_repair(project: Path, out: Path, engine: str | None = None, max_attempts: int = 4, *, reverse=False, minimal=False) -> dict:
    src=_manifest_of(project)
    root=src.parent
    out=out.resolve()
    if out.is_relative_to(root):
        raise ValueError("试修输出目录必须位于原工程外")
    if type(max_attempts) is not int or not 1<=max_attempts<=8:
        raise ValueError("原生试修次数为 1 到 8")
    if not check_layout(src).ok:
        raise ValueError("先修复清单布局，再进行原生试修")
    original=_files(root)
    out.mkdir(parents=True,exist_ok=False)
    working=out/"working"
    for name in sorted(original):
        p=working/name
        p.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(root/name,p)
    board=working/src.name
    cli=Engine.connect(engine)
    sid=None
    try:
        sid=cli.open_project(board,mode="offline")
        cli.wait_project_ready(sid,board)
        mode=cli.run("mode","query","--session",sid)
        if mode.get("ok") is not True or mode.get("value",{}).get("mode")!="OFFLINE":
            raise ValueError("原生修复只允许明确的离线副本会话")
        before=_fresh_collect(board,out/"before",cli.exe)
        records=_snapshot(board)
        raw=cli.run("invoke","--session",sid,"--code-file",str(script_dir()/"repair_easyeda_width.js"),
                    "--args",json.dumps({"maxAttempts":max_attempts, "reverse":reverse, "minimal":minimal}),"--timeout","360000",timeout=380)
        write_json_new(out/"native-attempts.json",raw)
        if raw.get("ok") is not True or not isinstance(raw.get("value"),dict) or raw["value"].get("ok") is not True:
            raise ValueError("原生试修或内存回滚失败")
        summary=raw["value"]
        attempts=summary["attempts"]
        expected=_expect(records,attempts)
        _close(cli,sid)
        sid=None
        # Reopen the saved file in a new session: memory-only edits cannot pass.
        sid=cli.open_project(board,mode="offline")
        cli.wait_project_ready(sid,board)
        mode=cli.run("mode","query","--session",sid)
        if mode.get("ok") is not True or mode.get("value",{}).get("mode")!="OFFLINE":
            raise ValueError("复检会话没有保持离线")
        after=_fresh_collect(board,out/"after",cli.exe)
        _gate(before,after,attempts)
        persisted=_snapshot(board)
        if persisted!=expected:
            differing=[k for k in sorted(set(persisted)|set(expected),key=str) if persisted.get(k)!=expected.get(k)]
            raise ValueError(f"源记录和受约束修复计划不一致（{len(differing)} 条；首项 {differing[:3]}）")
        _close(cli,sid)
        sid=None
        if _snapshot(board)!=expected:
            raise ValueError("关闭复检会话后持久设计记录发生变化")
        if _files(root)!=original:
            raise ValueError("原始工程在试修期间发生变化")
        candidate=out/"candidate"
        working.rename(candidate)
        result={"schema":SCHEMA,"candidate":str(Path("candidate")/src.name),"attempts":attempts,
                "accepted_count":sum(a["status"]=="accepted_candidate" for a in attempts),
                "rolled_back_count":sum(a["status"]=="rolled_back" for a in attempts),
                "source_unchanged":True,"reopened_verified":True,
                "source_files_sha256":original,"candidate_files_sha256":_files(candidate),
                "pcb_observations_before":len(before["pcb"]),"pcb_observations_after":len(after["pcb"]),
                "limits":"仅支持明确规则的未锁定顶层直线最小线宽试修；未改变网络、路径、原理图、规则或原工程。候选仍需工程师复核。"}
        write_json_new(out/"repair.json",result)
        return result
    except (OSError,ValueError,EngineError,KeyError,TypeError) as exc:
        if sid:
            try:
                _close(cli,sid)
            except (EngineError,ValueError):
                pass
        # Never label unverified output as a candidate. Keep raw diagnostics;
        # discard the working copy created solely by this transaction.
        for path in (working, out/"candidate"):
            if path.exists():
                shutil.rmtree(path)
        write_json_new(out/"failed.json",{"status":"discarded","reason":str(exc),"original_not_written":True})
        raise ValueError(str(exc)) from exc
