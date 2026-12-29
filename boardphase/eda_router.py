"""Single-network EasyEDA routing. Never open the source in a writable session."""

import json
import math
import shutil
from collections import Counter
from contextlib import contextmanager
from itertools import pairwise

from shapely.affinity import rotate
from shapely.geometry import LineString, Point, box

from .board_context import hash_json
from .copper import MIL, eda_features
from .eda_repair import _close, _files, _fresh_collect, _gate, _snapshot
from .engine import Engine, script_dir
from .kicad import write_json_new
from .layout import check_layout
from .physical import Physical
from .router import VIA, pathfind


class EdaGeometry:
    def __init__(self, board):
        self.order = board.order
        self.blocks = []
        self.pads = {}
        stats = Counter()
        areas = []
        for kind, layers, net, obj in eda_features(board, stats):
            if kind == "pad":
                (x, y), w, h, angle, _, ident = obj
                self.blocks.append(
                    (
                        layers,
                        net,
                        rotate(box(x - w / 2, y - h / 2, x + w / 2, y + h / 2), angle),
                    )
                )
                self.pads[ident] = (net, x, y, layers, min(w, h) / 2)
            elif kind == "edge":
                areas.append(box(*obj[0], *obj[2]))
        if len(areas) != 1 or stats["unknown_edge"] or stats["unknown_pad"]:
            raise ValueError("需要单一矩形板框和完整焊盘几何")
        self.area = areas[0]
        _, rows, names = board.eda_geometry
        for typ, _, record in rows:
            layer_id = record.get("layerId")
            layer = names.get(layer_id)
            if typ == "POLY" and layer_id == 11:
                rect = record["path"]
                if rect[0] != "R":  # eda_features already validated the linear rectangle
                    continue
                if len(rect) < 5 or rect[0] != "R" or any(rect[5:6]):
                    raise ValueError("暂不支持旋转板框")
                radius = abs(rect[6]) * MIL if len(rect) > 6 else 0
                if radius:
                    self.area = self.area.buffer(-radius).buffer(radius)
            if typ == "REGION" and record.get("regionType") == "PROHIBIT":
                if not set(record.get("prohibitType", [])) & {"TRACK", "VIA"}:
                    continue
                if not record.get("path"):
                    raise ValueError("无法解析禁布区")
                for path in record["path"]:
                    if len(path) != 4 or path[0] != "CIRCLE":
                        raise ValueError("暂不支持该禁布区轮廓")
                    _, x, y, r = path
                    self.blocks.append(
                        (
                            [layer] if layer in self.order else self.order,
                            None,
                            Point(x * MIL, y * MIL).buffer(r * MIL),
                        )
                    )
        for r in board.records:
            if r["kind"] == "trace":
                if r["subtype"] != "line":
                    raise ValueError("暂不支持带圆弧走线的嘉立创工程")
                wire = LineString(
                    [tuple(map(float, r[k])) for k in ("start_mm", "end_mm")]
                )
                self.blocks.append(
                    (
                        r["copper_layers"],
                        r["net"],
                        wire.buffer(float(r["width_mm"]) / 2),
                    )
                )
            elif r["kind"] == "via":
                point = Point(*map(float, r["center_mm"]))
                self.blocks.append(
                    (
                        r["span_layers"] or self.order,
                        None,
                        point.buffer(float(r["diameter_mm"]) / 2),
                    )
                )


def plan(board, net, width, gap, grid, layers=None, vias=True):
    ids = [r["id"] for r in board.records if r["kind"] == "pad" and r["net"] == net]
    if not net or len(set(ids)) != 2 or len(ids) != 2:
        raise ValueError("请选择恰有两个独立焊盘的网络")
    if any(
        r["net"] == net and r["kind"] in ("trace", "via", "zone") for r in board.records
    ):
        raise ValueError("目标网络已有走线、过孔或覆铜，不做自动拆改")
    geo = EdaGeometry(board)
    pair = [geo.pads[i] for i in ids]
    outer = [board.order[0], board.order[-1]]
    if layers is None:
        layers = outer
    if (
        not layers
        or len(set(layers)) != len(layers)
        or not set(layers) <= set(board.order)
    ):
        raise ValueError("请选择有效且不重复的铜层")
    for layer in set(layers) - set(outer):
        if board.layers[layer]["declared_type"] != "SIGNAL" or any(
            r["kind"] == "zone" and layer in r["copper_layers"] for r in board.records
        ):
            raise ValueError("内层仅允许无覆铜的信号层")
    groups = [[layer] for layer in layers if all(layer in p[3] for p in pair)]
    if vias and len(layers) > 1:
        groups.append(layers)
    for group in groups:
        for step in (grid, grid / 2, grid / 4):
            path = pathfind(geo, pair, group, width, gap, step, len(group) > 1)
            if len(path) > 1:
                stack = [board.layers[l]["source_layer_id"] for _, _, l in path]
                points = [[round(x / MIL, 4), round(y / MIL, 4)] for x, y, _ in path]
                return {
                    "net": net,
                    "pads": ids,
                    "layer": stack[0],
                    "stack": stack,
                    "drill": 12,
                    "diameter": round(VIA / MIL, 4),
                    "width": round(width / MIL, 4),
                    "points": points,
                    "path": path,
                    "width_mm": width,
                }
    raise ValueError("没有找到允许层上的可用路径")


def _matches(row, task):
    if row.get("errorType") != "No Connection":
        return False
    keys = set()
    for pad in task["pads"]:
        _, component, _, local = pad.split(":")
        keys.update((component + local, pad))
    return any(row.get(k) in keys for k in ("obj1", "obj2"))


def _check_records(before, after, task, ids):
    """Only planned lines/vias and derived pour fills may change."""
    cross = len(set(task.get("stack", []))) > 1

    def unchanged(k, v):
        if after.get(k) == v:
            return True
        if (
            not cross
            or k[2:4] != ("PCB", "POURED")
            or not after.get(k, {}).get("pourFill")
        ):
            return False
        return {**v, "pourFill": after[k]["pourFill"]} == after[k]

    if not all(unchanged(k, v) for k, v in before.items()):
        raise ValueError("已有设计记录发生变化")
    additions = after.keys() - before.keys()
    if (
        len(additions) != len(ids)
        or len(set(ids)) != len(ids)
        or len(ids) != len(task["points"]) - 1
    ):
        raise ValueError("新增图元数与计划不符")
    (pcb,) = {k[:3] for k in before if k[2] == "PCB"}
    stack = task.get("stack", [task["layer"]] * len(task["points"]))
    for i, (ident, (a, b)) in enumerate(zip(ids, pairwise(task["points"]))):
        via = stack[i] != stack[i + 1]
        key = (*pcb, "VIA" if via else "LINE", ident)
        if key not in additions:
            raise ValueError("保存后未找到新增走线或过孔")
        line = after[key]
        if line.get("netName") != task["net"]:
            raise ValueError("网络发生变化")
        if via:
            if a != b or line.get("viaType") != "NORMAL":
                raise ValueError("过孔类型或换层坐标异常")
            fields = ("centerX", "centerY", "holeDiameter", "viaDiameter")
            values = [*a, task["drill"], task["diameter"]]
        else:
            if line.get("layerId") != stack[i]:
                raise ValueError("走线层发生变化")
            fields = ("startX", "startY", "endX", "endY", "width")
            values = [*a, *b, task["width"]]
        for field, value in zip(fields, values):
            if not math.isclose(line[field], value, abs_tol=0.00011, rel_tol=0):
                raise ValueError("走线坐标或线宽与计划不符")


@contextmanager
def _session(cli, board):
    sid = cli.open_project(board, mode="offline")
    try:
        cli.wait_project_ready(sid, board)
        mode = cli.run("mode", "query", "--session", sid)
        if not mode.get("ok") or mode["value"]["mode"] != "OFFLINE":
            raise ValueError("自动布线仅允许离线副本")
        yield sid
    finally:
        _close(cli, sid)


def route_eda(
    src, out, engine, net, width, gap, grid, plan_only=False, layers=None, vias=True
):
    if not check_layout(src).ok:
        raise ValueError("嘉立创工程目录布局不完整")
    original = _files(src.parent)
    physical = Physical("easyeda", src)
    task = plan(physical, net, width, gap, grid, layers, vias)
    if len(task["points"]) > 65:
        raise ValueError("路径超过 64 段，暂不支持")
    out.mkdir(parents=True, exist_ok=False)
    write_json_new(
        out / "plan.json", dict(**task, unit="mil", path_unit="mm", verified=False)
    )
    if plan_only:
        return {"plan": task, "verified": False, "candidate": None}
    records = _snapshot(src)
    work = out / "working"
    board = work / src.name
    try:
        for name in original:
            target = work / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src.parent / name, target)
        if _files(work) != original:
            raise ValueError("副本与原工程不一致")
        cli = Engine.connect(engine)
        with _session(cli, board) as sid:
            before = _fresh_collect(board, out / "before", cli.exe)
            if _snapshot(board) != records or not any(
                _matches(r, task) for r in before["pcb"]
            ):
                raise ValueError("未找到对应焊盘的原生未连接判词，拒绝写入")
            raw = cli.run(
                "invoke",
                "--session",
                sid,
                "--code-file",
                str(script_dir() / "route_easyeda.js"),
                "--args",
                json.dumps(task),
                "--timeout",
                "180000",
                timeout=200,
            )
            write_json_new(out / "native.json", raw)
            if not raw.get("ok") or not raw.get("value", {}).get("ok"):
                raise ValueError("原生布线失败，已丢弃副本")
            ids = raw["value"]["ids"]
        with _session(cli, board):
            after = _fresh_collect(board, out / "after", cli.exe)
        _gate(before, after, [])
        if any(_matches(r, task) for r in after["pcb"]):
            raise ValueError("重新打开后目标飞线仍存在")
        _check_records(records, _snapshot(board), task, ids)
        if _files(src.parent) != original:
            raise ValueError("布线期间原工程变化")

        def count(rows):
            return sum(r.get("errorType") == "No Connection" for r in rows)

        summary = {
            "before": count(before["pcb"]),
            "remaining": count(after["pcb"]),
            "accepted": 1,
            "rolled_back": 0,
            "violations": len(after["pcb"]) - count(after["pcb"]),
            "candidate": "candidate/" + src.name,
            "board_sha256": hash_json(_files(work)),
            "original_sha256": hash_json(original),
            "verified": True,
            "attempts": [task],
        }
        write_json_new(out / "routing.json", summary)
        work.rename(out / "candidate")
        return summary
    except Exception as exc:
        write_json_new(out / "rejected.json", {"candidate": None, "reason": str(exc)})
        raise
    finally:
        if work.exists():
            shutil.rmtree(work)
