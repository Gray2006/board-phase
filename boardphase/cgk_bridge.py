"""Optional AGH-CGK v0.15 learning bridge; no implicit model calls or installs.

Only artifact-relative component-presence and exact pad/net records are eligible. A source
document record and a native netlist export must independently contain the
same designator, and the export's sheet must match the selected source manifest.
This is cross-format consistency, NOT independent electrical verification.
"""
from __future__ import annotations

import json
from pathlib import Path

from .board_context import hash_json, read_artifact
from .eprj3 import open_project, safe_item_name
from .material import build_material
from .netlist import parse_collected, parse_jlc_eda, parse_protel2, _iter_pins


class CGKBridgeError(ValueError):
    pass


def _source_pair(project: Path, netlist: Path, ref: str):
    if not isinstance(ref,str) or not ref or len(ref)>100 or not ref.isprintable():
        raise CGKBridgeError("需要明确的器件位号")
    p=open_project(project)
    if not p.documents or any(d.bad_lines for d in p.documents):
        raise CGKBridgeError("源文档不完整，拒绝学习")
    src=build_material(p)
    source_hits=[c for c in src.components if c.designator==ref]
    raw, net_hash=read_artifact(netlist)
    value=raw.get("value")
    if raw.get("ok") is not True or not isinstance(value,dict) or value.get("ok") is not True:
        raise CGKBridgeError("需要真实采集格式且成功的官方网表信封")
    sheet=value.get("sheet",{}).get("uuid")
    profiles=p.manifest.get("profile",{})
    known=profiles.get("sheets",{}) if isinstance(profiles,dict) else {}
    if not isinstance(known,dict) or not sheet or sheet not in known:
        raise CGKBridgeError("官方网表的原理图页标识与工程清单不匹配")
    data=value.get("netlist",{})
    if not isinstance(data,dict) or not isinstance(data.get("jlcEda"),dict) or not isinstance(data.get("protel2"),str):
        raise CGKBridgeError("需要两种引擎网表格式交叉核对")
    primary=parse_jlc_eda(data["jlcEda"])
    secondary=parse_protel2(data["protel2"])
    # The two views from one export are NOT two separate evidence producers.
    n=parse_collected(value)
    if n.caveats or primary.nets!=secondary.nets:
        raise CGKBridgeError("双格式网表不一致或存在解析缺口，拒绝知识写入")
    targets=[c for c in primary.components if c.designator==ref]
    if len(source_hits)!=1 or len(targets)!=1:
        raise CGKBridgeError("源工程及引擎网表均须唯一包含该位号")
    # Compare source metadata labels when both actually exist. Differing
    # labels might reflect library naming but should not be silently learned.
    a,b=source_hits[0],targets[0]
    if a.device and b.device and a.device!=b.device:
        raise CGKBridgeError("源记录与引擎网表的器件描述不同，拒绝学习")
    import hashlib
    from .engine import _manifest_of
    manifest=_manifest_of(project)
    source_files={manifest.name:hashlib.sha256(manifest.read_bytes()).hexdigest()}
    for d in p.documents:
        source_files[d.path.relative_to(p.root).as_posix()]=hashlib.sha256(d.path.read_bytes()).hexdigest()
    source_hash=hash_json(source_files)
    if net_hash==source_hash:
        raise CGKBridgeError("不能重复使用同一证据")
    # Claim only the bounded identity observable in each artifact. Sheet UUID
    # provides a relationship check but does not authenticate an export.
    claim=f"板级记录一致性：位号 {ref} 出现在源文档 {source_hash} 与对应页网表 {net_hash} 的器件清单中"
    proof={"claim":claim,"ref":ref,"source_hashes":[source_hash,net_hash],
            "sheet_uuid":sheet,"scope":"source_record_and_engine_export_presence_agreement_not_electrical_truth",
            "source_record":{"ref":ref,"kind":"persisted_project_document","sha256":source_hash},
            "engine_record":{"ref":ref,"kind":"native_schematic_netlist_export","sha256":net_hash},
            "not_attested":True}
    return proof,src,primary,p,data["jlcEda"]


def presence_observation(project: Path, netlist: Path, ref: str) -> dict:
    return _source_pair(project,netlist,ref)[0]


def connection_observation(project: Path, netlist: Path, ref: str, pin: str, net: str) -> dict:
    if not isinstance(pin,str) or not 1<=len(pin)<=100 or not pin.isprintable():
        raise CGKBridgeError("需要明确的焊盘/引脚号")
    if not isinstance(net,str) or not 1<=len(net)<=240 or not net.isprintable():
        raise CGKBridgeError("需要明确的网络名")
    proof,src,primary,p,jlc=_source_pair(project,netlist,ref)
    # Source material derives these records from persisted PCB PAD_NET;
    # the engine export is schematic data. Compare exact names and pin
    # membership, not counts, substrings or a guessed electrical equivalent.
    a={r.net for r in src.nets if r.designator==ref and r.pad==pin}
    b={r.net for r in primary.pins if r.designator==ref and r.pin==pin}
    if a!={net} or b!={net}:
        raise CGKBridgeError("源 PCB 焊盘记录与原理图网表没有唯一一致的目标连接")
    # The legacy material parser normalizes unusual names. Require literal
    # identities from both raw records too, rejecting normalization collisions.
    if any(safe_item_name(x)!=x for x in (ref,pin,net)):
        raise CGKBridgeError("目标名称无法无损进入规范化材料")
    raw_sources=[]
    ids=[]
    for doc in p.pcbs:
        live=doc.live()
        attrs=[(str(r.payload.get("parentId","")),str(r.payload.get("value","")))
               for r in live if r.elem_type=="ATTR" and r.payload.get("key") in ("Designator","RefDes")]
        matched={parent for parent,raw in attrs if safe_item_name(raw)==ref}
        for parent in matched:
            if {v for k,v in attrs if k==parent and safe_item_name(v)==ref}!={ref}:
                raise CGKBridgeError("PCB 位号存在名称规范化碰撞")
            if not any(r.elem_type=="COMPONENT" and r.elem_id==parent for r in live):
                raise CGKBridgeError("PCB 位号缺少对应器件记录")
            ids.append((doc.name,parent))
            for r in live:
                parts=r.elem_id.split(":")
                if r.elem_type=="PAD_NET" and len(parts)>=3 and parts[1]==parent and safe_item_name(parts[2])==pin:
                    raw_sources.append((parts[2],str(r.payload.get("padNet",""))))
    targets=[r for r in jlc["components"].values() if isinstance(r,dict) and
             safe_item_name(str(r.get("props",{}).get("Designator","")))==ref]
    if len(ids)!=1 or set(raw_sources)!={(pin,net)} or len(targets)!=1:
        raise CGKBridgeError("缺少唯一字面 PCB 连接记录或 JLCEDA 器件")
    target=targets[0]
    if target["props"]["Designator"]!=ref:
        raise CGKBridgeError("JLCEDA 位号存在名称规范化碰撞")
    raw_pins=_iter_pins(target.get("pinInfoMap") or target.get("pins"),[],ref)
    if {(p,n) for p,n in raw_pins if safe_item_name(p)==pin}!={(pin,net)}:
        raise CGKBridgeError("原始 JLCEDA 连接名称不一致")
    source_hash,net_hash=proof["source_hashes"]
    proof.update(claim=f"板级记录一致性：{ref} 的引脚 {pin} 在源 PCB 文档 {source_hash} 和原理图网表 {net_hash} 中均记录于网络 {net}",
                 pin=pin,net=net,scope="persisted_pcb_pad_net_and_schematic_export_record_agreement_not_electrical_truth",
                 source_record={"ref":ref,"pin":pin,"net":net,"kind":"persisted_pcb_pad_net_record","sha256":source_hash},
                 engine_record={"ref":ref,"pin":pin,"net":net,"kind":"native_schematic_netlist_export","sha256":net_hash})
    return proof


def learn_presence(project: Path, netlist: Path, ref: str, journal=None) -> dict:
    return _learn(lambda:presence_observation(project,netlist,ref),ref,journal)


def learn_connection(project: Path, netlist: Path, ref: str, pin: str, net: str, journal=None, *, context=None) -> dict:
    return _learn(lambda:connection_observation(project,netlist,ref,pin,net),f"{ref}.{pin}",journal,context=context)


def _learn(observation, key: str, journal=None, *, context=None) -> dict:
    try:
        from agh_cgk.loop import CGKContext, LearningLoop
        from agh_cgk.adapters.retrieval import RetrievalResult
    except ImportError as exc:
        raise CGKBridgeError("CGK 可选模块未安装或与当前 AGH 不兼容；请安装兼容的 AGH-CGK 1.1.0") from exc
    proof=observation()
    records=[proof["source_record"],proof["engine_record"]]
    claim=proof["claim"]
    rows=[RetrievalResult(source_uri=f"local://{r['sha256']}/{r['kind']}/{hash_json([key,claim])[:16]}",
                          source_type="boardphase",content=json.dumps(r,ensure_ascii=False,sort_keys=True),
                          claim=claim,license="local-factual-observation",polluted=False)
          for r in records]
    class LocalRetriever:
        default_sources=["boardphase"]
        calls=0
        def search(self,query,*,sources,max_tokens):
            self.calls+=1
            return rows if "boardphase" in sources and max_tokens>=2 else []
    def gate(eligible,rejected):
        # Re-read both sources. No accepting generated summaries, hypotheses,
        # untrusted user claims, duplicate rows or changed artifacts.
        try:
            current=observation()
        except (OSError,ValueError,RuntimeError,TypeError,KeyError):
            return False
        return rejected==0 and len(eligible)==2 and current==proof and all(r in rows for r in eligible) and len({r.source_uri for r in eligible})==2
    ctx=CGKContext() if context is None else context
    if ctx.llm is not None:
        raise CGKBridgeError("仅允许没有配置模型的本地 CGK 上下文")
    retriever=LocalRetriever()
    result=LearningLoop(ctx,retriever).run_learning_cycle(question=f"板级记录 {key} 的双来源记录是否一致？",
                                                          query=key,use_llm=False,evidence_gate=gate)
    if ctx.llm is not None or not result.get("learned"):
        raise CGKBridgeError("CGK 证据学习门禁未通过")
    memory=ctx.memory.retrieve_verified(result["memory_id"])
    if memory is None or memory.content!=claim or len(memory.evidence_refs)!=2:
        raise CGKBridgeError("CGK 记忆不能独立核验")
    urls=[ctx.evidence.verify_entry(r).source_uri for r in memory.evidence_refs]
    receipt={**proof,"receipt_id":hash_json(proof),"retrieval_calls":retriever.calls,
             "cgk_memory_verified":True,"cgk_source_uris":urls,"model_calls":0,
             "persistent_scope":"local minimal receipt, not CGK model weights or hardware certification"}
    receipt["cgk_memory_id"]=result["memory_id"]
    if journal is not None:
        receipt["journal_added"]=journal.remember_cgk(receipt)
    return receipt


def build_cgk_read_tools(agent, ctx) -> dict:
    """Expose bounded read-only BoardPhase tools inside CGK's governance layer.

    Long-running native repair is deliberately NOT wrapped in the current
    FrameworkRun lease (which is short-lived). It remains an explicit bounded
    BoardPhase Agent request in its operator-approved workspace. This preserves
    supervision/rollback instead of pretending a long hardware task fits a
    short framework budget.
    """
    try:
        from agh_cgk.adapters.frameworks import FrameworkRun, ToolSpec, build_governed_tools
    except ImportError as exc:
        raise CGKBridgeError("缺少兼容的 CGK framework adapter") from exc
    from .agent import REQUEST, describe
    permitted={"describe","inspect","repair_report","strategy","cgk_receipts","topology","compare_boards","board_history"}
    run=FrameworkRun(ctx=ctx,framework="boardphase",entrypoint="verified_board_read_tools")
    def fn(action):
        def call(**args):
            if action=="repair_report" and args.get("write") is True:
                raise CGKBridgeError("CGK 只读治理工具不允许创建报告文件")
            request={"schema":REQUEST,"id":"cgk-"+hash_json([action,args])[:16],
                     "action":action,"args":args}
            return agent.execute(request)
        return call
    specs=[ToolSpec(name=f"boardphase_{d['name']}",fn=fn(d["name"]),
                    purpose="execution",estimate_tokens=8,max_tokens=128,
                    description=d["description"])
           for d in describe()["tools"] if d["name"] in permitted]
    return build_governed_tools(run,specs)
