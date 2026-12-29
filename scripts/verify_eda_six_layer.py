"""OptoChess r12 controlled six-layer challenge. Offline unless --engine is set."""

import argparse
import json
from collections import Counter
from itertools import pairwise
from pathlib import Path

from shapely import LineString, union_all
from boardphase.copper import eda_features
from boardphase.eda_repair import _files
from boardphase.eda_router import plan
from boardphase.kicad import write_json_new
from boardphase.physical import Physical
from boardphase.router import route

REV = "0b7201566e17079657862ab1f96077132516a645"
PROJECT = "optochess-v2.eprj3"
PCB = "pcb/pcb1.epcb2"
ADAPTER = "pcb/can-adapter-r9.epcb2"
NET = "PB11_USART3_RX"
STACK = [
    "Top Layer",
    "In1 GND",
    "In2 Signal",
    "In3 VBAT / 5V_REG",
    "In4 GND",
    "Bottom Layer",
]
LAYERS = [STACK[0], STACK[2]]
FILES = {
    "optochess-v2.eprj3": "de119215026578f53b82f613ac96a428d1f3e0b5d374fcdcdd210f70ea403d37",
    "panel/panel1.epan2": "91c68cc1a1fff798d112d01f4dafa3c8a76ba0a3d4b0995dcb66be180d276d63",
    "pcb/can-adapter-r9.epcb2": "30a67db1865da53dd22b54a7b127e8bf4b641ebcea5ae5724e1b726be9f09e36",
    "pcb/pcb1.epcb2": "618a4d10daf959e62837ae4e144c272c83808ca34382a3d5d58a2ce4db11d2f7",
    "sch/Schematic1/p1.esch2": "1de3ece9e2b7dd5cf3813ac826965a1b8a4990e3290f5ccd34435cbf31bab2ae",
    "sch/Schematic1/schematic1.ecfg": "ef2603c36d6f6d41c4871f0820984c0cf7ec85254cca15345eb011d41c50b996",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def isolate(src, dest):
    import hashlib

    for name, digest in FILES.items():
        path = src / name
        require(
            not path.is_symlink() and path.resolve().is_relative_to(src),
            "不接受外部工程引用",
        )
        data = path.read_bytes()
        require(
            hashlib.sha256(data).hexdigest() == digest, "工程内容与固定版本不符 " + name
        )
        if name == ADAPTER:
            continue
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    project = dest / PROJECT
    manifest = json.loads(project.read_bytes())
    pcbs = manifest["profile"]["pcbs"]
    require(
        pcbs.pop("f4f77cdb5efd99c3")["title"] == "CAN-adapter-r9"
        and list(pcbs) == ["f3472bee9950fb41"],
        "无法隔离主板",
    )
    project.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return project


def cut(project):
    board = Physical("easyeda", project)
    require(board.order == STACK, "不是目标六层板")
    records = [r for r in board.records if r["net"] == NET]
    require(
        Counter(r["kind"] for r in records) == {"pad": 2, "trace": 10, "via": 1},
        "目标网络不符",
    )
    ids = {r["id"] for r in records if r["kind"] in ("trace", "via")}
    pcb = project.parent / PCB
    kept = []
    for row in pcb.read_bytes().splitlines(keepends=True):
        if b"||" in row:
            head, body = row.split(b"||", 1)
            header = json.loads(head)
            if header.get("id") in ids:
                obj = json.loads(body.rstrip()[:-1])
                require(
                    header["type"] in ("LINE", "VIA")
                    and obj.get("netName") == NET
                    and not obj.get("locked"),
                    "不可移除该图元",
                )
                ids.remove(header["id"])
                continue
        kept.append(row)
    require(not ids, "故障注入不完整")
    pcb.write_bytes(b"".join(kept))


def projection(board, path):
    lines = union_all(
        [
            LineString([a[:2], b[:2]])
            for a, b in pairwise(path)
            if a[2] == b[2] == STACK[2]
        ]
    )
    fills = [
        (layers[0], poly)
        for kind, layers, net, poly in eda_features(board, Counter())
        if kind == "fill" and net == "GND" and len(layers) == 1
    ]
    require({STACK[1], STACK[4]} <= {l for l, _ in fills}, "参考地铜缺失")
    ground = union_all([poly for layer, poly in fills if layer == STACK[1]])
    require(lines.length > 0, "未使用 In2")
    return dict(
        in2_mm=round(lines.length, 4),
        outside_in1_ground_mm=round(lines.difference(ground).length, 4),
    )


def verify(project, out, engine=None):
    src = Path(project).resolve(strict=True)
    out = Path(out).resolve()
    require(not out.is_relative_to(src), "输出须位于工程外")
    original = _files(src)
    out.mkdir(parents=True)
    board = isolate(src, out / "input")
    cut(board)
    baseline = _files(board.parent)
    physical = Physical("easyeda", board)
    for layer in (STACK[1], STACK[3], STACK[4]):
        try:
            plan(physical, NET, 0.254, 0.1524, 0.2, [STACK[0], layer])
        except ValueError as exc:
            if "覆铜" not in str(exc):
                raise
        else:
            raise ValueError("参考层未被拒绝")
    try:
        plan(physical, NET, 0.254, 0.1524, 0.2, LAYERS, False)
    except ValueError as exc:
        if "没有找到允许层" not in str(exc):
            raise
    else:
        raise ValueError("禁用换层对照意外找到路径")
    settings = dict(selected=[NET], layers=LAYERS, width=0.254, gap=0.1524, grid=0.2)
    task = route(board, out / "preview", plan_only=True, **settings)["plan"]
    path = task["path"]
    vias = sum(a[2] != b[2] for a, b in pairwise(path))
    require(set(task["stack"]) == {1, 16} and vias > 0, "未发生预期换层")
    report = dict(
        revision=REV,
        pcb_sha256=FILES[PCB],
        net=NET,
        stack=STACK,
        removed_lines=10,
        removed_vias=1,
        protected_layers=[STACK[1], STACK[3], STACK[4]],
        no_via_control="no_path",
        planned_lines=len(path) - 1 - vias,
        planned_vias=vias,
        stored_fill_projection=projection(physical, path),
        native_verified=False,
    )
    if engine:
        result = route(board, out / "native", engine, **settings)
        require(
            result["verified"]
            and result["attempts"] == [task]
            and result["remaining"] < result["before"],
            "原生结果不符",
        )
        saved = Physical("easyeda", out / "native" / result["candidate"])
        require(saved.order == STACK, "重开后叠层变化")
        report.update(
            native_verified=True,
            saved_fill_projection=projection(saved, path),
            native={
                k: result[k]
                for k in (
                    "before",
                    "remaining",
                    "violations",
                    "accepted",
                    "rolled_back",
                )
            },
        )
    require(
        _files(src) == original and _files(board.parent) == baseline, "输入文件变化"
    )
    report["source_unchanged"] = True
    write_json_new(out / "summary.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "project", type=Path, help="hardware/optochess-v2-r12 directory"
    )
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--engine", help="Run native verification with an offline EDA CLI"
    )
    print(json.dumps(verify(**vars(parser.parse_args()))))
