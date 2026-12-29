"""Bounded 45-degree routing of native KiCad pad-to-pad airwires on copies."""

import hashlib
import json
import math
import shutil
from collections import Counter
from heapq import heappop, heappush
from itertools import count, pairwise
from pathlib import Path
from uuid import uuid4

import numpy as np
from shapely import intersects_xy, prepare
from shapely.affinity import rotate
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import linemerge

from . import kicad
from .copper import features
from .physical import Physical, _children, _fields, _one
from .repair import Atom, _atoms, _copy_project, _kind

VIA = 0.6
DRILL = 0.3
STEPS = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))


def _point(values):
    x, y = map(float, values)
    if not all(math.isfinite(v) and abs(v) < 1e6 for v in (x, y)):
        raise ValueError("无效布线坐标")
    return x, y


def _arc(start, mid, end):
    """Approximate a three-point arc to within 0.01 mm."""
    x, y = start
    a, b = mid[0] - x, mid[1] - y
    c, d = end[0] - x, end[1] - y
    cross = a * d - b * c
    if not cross:
        raise ValueError("圆弧坐标退化")
    u = x + ((a * a + b * b) * d - (c * c + d * d) * b) / (2 * cross)
    v = y + ((c * c + d * d) * a - (a * a + b * b) * c) / (2 * cross)
    radius = math.hypot(u - x, v - y)
    first = math.atan2(y - v, x - u)
    sweep = (math.atan2(end[1] - v, end[0] - u) - first) % math.tau
    if cross < 0:
        sweep -= math.tau
    n = max(2, math.ceil(abs(sweep) * math.sqrt(radius / 0.08)))
    if n > 10000:
        raise ValueError("圆弧超出布线范围")
    return (
        [start]
        + [
            (
                u + radius * math.cos(first + sweep * i / n),
                v + radius * math.sin(first + sweep * i / n),
            )
            for i in range(1, n)
        ]
        + [end]
    )


def _polygon(row):
    (pts,) = _children(row, "pts")
    shape = Polygon([_point([a.value for a in pt[1:]]) for pt in _children(pts, "xy")])
    if not shape.is_valid or not shape.area:
        raise ValueError("无法核实板框或禁布区")
    return shape


def _outline(root):
    shapes, lines = [], []
    for row in root[1:]:
        if not isinstance(row, list):
            continue
        if _kind(row) == "footprint" and (
            _children(row, "zone")
            or any(
                _one(g, "layer") == "Edge.Cuts"
                for g in row[1:]
                if isinstance(g, list) and _kind(g).startswith("fp_")
            )
        ):
            raise ValueError("暂不支持封装内部板框或禁布区")
        if _one(row, "layer") != "Edge.Cuts":
            continue
        kind = _kind(row)
        if kind == "gr_poly":
            shapes.append(_polygon(row))
            continue
        end = _point(_fields(row, "end"))
        if kind == "gr_circle":
            center = _point(_fields(row, "center"))
            shapes.append(Point(center).buffer(math.dist(center, end), resolution=64))
            continue
        start = _point(_fields(row, "start"))
        if kind == "gr_rect":
            shapes.append(box(*start, *end))
        elif kind == "gr_line":
            lines.append(LineString([start, end]))
        elif kind == "gr_arc":
            lines.append(LineString(_arc(start, _point(_fields(row, "mid")), end)))
        else:
            raise ValueError("不支持此 Edge.Cuts 图元")
    if lines:
        # KiCad exports may differ by tens of nanometres at a line/arc join.
        # Bridge only unambiguous endpoint pairs in the search model, never on disk.
        ends = Counter(pt for line in lines for pt in (line.coords[0], line.coords[-1]))
        loose = sorted(pt for pt, count in ends.items() if count == 1)
        if len(loose) > 128 or any(n > 2 for n in ends.values()):
            raise ValueError("板框未闭合或存在分叉")
        for pt in loose:
            nearby = [q for q in loose if q != pt and math.dist(q, pt) <= 0.00005]
            if len(nearby) != 1:
                raise ValueError("板框未闭合")
            if pt < nearby[0]:
                lines.append(LineString([pt, nearby[0]]))
        merged = linemerge(lines)
        for ring in getattr(merged, "geoms", [merged]):
            if not ring.is_ring:
                raise ValueError("板框未闭合")
            shapes.append(Polygon(ring))
    if not shapes or not all(p.is_valid and p.area for p in shapes):
        raise ValueError("需要有效的闭合 Edge.Cuts 板框")
    shapes.sort(key=lambda p: p.area, reverse=True)
    area = shapes[0]
    for hole in shapes[1:]:
        if not area.contains(hole):
            raise ValueError("板框存在多个区域或相交轮廓")
        area = area.difference(hole)
    return area


class Geometry:
    def __init__(self, board):
        self.order = board.order
        self.pads = {}
        self.blocks = []
        root = _atoms(board.project.read_text(encoding="utf-8-sig"))
        self.area = _outline(root)
        self.net_ids = {}
        for net in _children(root, "net"):
            values = [a.value for a in net[1:] if isinstance(a, Atom)]
            if len(values) == 2 and values[0].isdecimal():
                self.net_ids[values[1]] = values[0]
        for zone in _children(root, "zone"):
            if _children(zone, "keepout"):
                layers = _fields(zone, "layers") or _fields(zone, "layer")
                if not layers or any(layer not in self.order for layer in layers):
                    layers = self.order
                for poly in _children(zone, "polygon"):
                    self.blocks.append((layers, None, _polygon(poly)))
        for kind, layers, net, obj in features(board, Counter()):
            if kind != "pad":
                continue
            (x, y), w, h, angle, _, ident = obj
            shape = rotate(box(x - w / 2, y - h / 2, x + w / 2, y + h / 2), angle)
            self.blocks.append((layers or self.order, net, shape))
            if ident and len(board.by_id[ident]) == 1 and layers and net:
                self.pads[ident] = (net, x, y, layers, min(w, h) / 2)
        for r in board.records:
            if r["kind"] == "trace":
                points = [_point(r["start_mm"]), _point(r["end_mm"])]
                if r["subtype"] == "arc":
                    points = _arc(points[0], _point(r["mid_mm"]), points[1])
                self.blocks.append(
                    (
                        r["copper_layers"],
                        r["net"],
                        LineString(points).buffer(float(r["width_mm"]) / 2),
                    )
                )
            elif r["kind"] == "via":
                self.blocks.append(
                    (
                        r["span_layers"] or self.order,
                        None,
                        Point(_point(r["center_mm"])).buffer(
                            float(r["diameter_mm"]) / 2
                        ),
                    )
                )

    def token(self, net):
        if self.net_ids:
            return self.net_ids[net]
        return json.dumps(net, ensure_ascii=False)


def _mask(shape, xs, ys, target):
    if shape.is_empty:
        return
    x0, y0, x1, y1 = shape.bounds
    i, j = np.searchsorted(xs, x0), np.searchsorted(xs, x1, side="right")
    k, m = np.searchsorted(ys, y0), np.searchsorted(ys, y1, side="right")
    if i < j and k < m:
        target[k:m, i:j] |= intersects_xy(shape, xs[None, i:j], ys[k:m, None])


def _search(blocked, via_blocked, starts, goals, grid, limit):
    """Octile A* with turn and through-via costs and bounded expansion."""
    layers, rows, cols = blocked.shape
    queue, best, prev = [], {}, {}
    serial = count()
    gx, gy, _ = next(iter(goals))

    def offer(node, cost, parent):
        if cost >= best.get(node, math.inf):
            return
        x, y, _ = node
        dx, dy = abs(x - gx), abs(y - gy)
        h = max(dx, dy) * 10 + min(dx, dy) * 4
        best[node], prev[node] = cost, parent
        heappush(queue, (cost + h, h, next(serial), cost, node))

    for start in starts:
        offer(start, 0, None)
    while queue and limit:
        _, _, _, cost, node = heappop(queue)
        if cost != best[node]:
            continue
        limit -= 1
        if node in goals:
            path = []
            while node is not None:
                path.append(node)
                node = prev[node]
            return path[::-1]
        x, y, z = node
        parent = prev[node]
        for dx, dy in STEPS:
            a, b = x + dx, y + dy
            if not (0 <= a < cols and 0 <= b < rows) or blocked[z, b, a]:
                continue
            turn = (
                parent and parent[2] == z and (x - parent[0], y - parent[1]) != (dx, dy)
            )
            offer(
                (a, b, z), cost + (14 if dx and dy else 10) + (6 if turn else 0), node
            )
        if via_blocked is not None and not via_blocked[y, x]:
            for new in range(layers):
                if new != z and not blocked[new, y, x]:
                    offer((x, y, new), cost + round(50 / grid), node)
    return []


def pathfind(geo, pair, layers, width, gap, grid, vias, limit=80000):
    net = pair[0][0]
    points = [(round(p[1] / grid), round(p[2] / grid)) for p in pair]
    for p, (x, y) in zip(pair, points):
        if math.dist((x * grid, y * grid), p[1:3]) >= p[4]:
            return []
    # Search a local corridor. Limit memory independently of board dimensions.
    margin = math.ceil(12 / grid)
    (a, b), (c, d) = points
    x0, y0 = min(a, c) - margin, min(b, d) - margin
    nx, ny = abs(a - c) + 2 * margin + 1, abs(b - d) + 2 * margin + 1
    if nx * ny * len(layers) > 4000000:
        return []
    xs, ys = (np.arange(nx) + x0) * grid, (np.arange(ny) + y0) * grid
    # Half a diagonal keeps the continuous path clear between sampled nodes.
    safety = grid / math.sqrt(2) + 0.015
    interior = geo.area.buffer(-max(0.5, gap) - width / 2 - safety)
    prepare(interior)
    blocked = np.repeat(
        (~intersects_xy(interior, xs[None, :], ys[:, None]))[None], len(layers), axis=0
    )
    via_blocked = None
    if vias and len(layers) > 1:
        via_blocked = ~intersects_xy(
            geo.area.buffer(-max(0.5, gap) - VIA / 2), xs[None, :], ys[:, None]
        )
    region = box(xs[0], ys[0], xs[-1], ys[-1]).buffer(gap + max(VIA, width) + safety)
    prepare(region)
    for span, other, shape in geo.blocks:
        if not region.intersects(shape):
            continue
        if via_blocked is not None:
            _mask(shape.buffer(gap + VIA / 2 + 0.06), xs, ys, via_blocked)
        if other != net:
            expanded = shape.buffer(gap + width / 2 + safety)
            for z, layer in enumerate(layers):
                if layer in span:
                    _mask(expanded, xs, ys, blocked[z])
    ends = []
    for p, (x, y) in zip(pair, points):
        ends.append(
            [
                (x - x0, y - y0, z)
                for z, l in enumerate(layers)
                if l in p[3] and not blocked[z, y - y0, x - x0]
            ]
        )
    if not all(ends):
        return []
    path = _search(blocked, via_blocked, ends[0], set(ends[1]), grid, limit)
    result = []
    last = None
    prev = None
    for x, y, z in path:
        node = (round(float(xs[x]), 6), round(float(ys[y]), 6), layers[z])
        if prev is not None:
            direction = (x - prev[0], y - prev[1], z - prev[2])
            if direction == last:
                result.pop()
            last = direction
        result.append(node)
        prev = (x, y, z)
    return result


def _append(raw, path, width, token):
    at = raw.rfind(b")")
    if at < 0 or raw[at + 1 :].strip():
        raise ValueError("无法定位 PCB 结束位置")
    records = []
    for (x, y, layer), (a, b, other) in pairwise(path):
        tail = f'(net {token}) (uuid "{uuid4()}"))'
        if layer != other:
            records.append(
                f'(via (at {x} {y}) (size {VIA}) (drill {DRILL}) (layers "F.Cu" "B.Cu") {tail}'
            )
        else:
            records.append(
                f'(segment (start {x} {y}) (end {a} {b}) (width {width}) (layer "{layer}") {tail}'
            )
    return raw[:at] + ("\n" + "\n".join(records) + "\n").encode() + raw[at:]


def _check(board, output, engine):
    switches = [
        "pcb",
        "drc",
        "--format",
        "json",
        "--units",
        "mm",
        "--severity-all",
        "--all-track-errors",
        "--refill-zones",
        "--exit-code-violations",
    ]
    if board.with_suffix(".kicad_sch").is_file():
        switches.append("--schematic-parity")
    kicad._run(
        engine, [*switches, "-o", str(output), board.name], board.parent, 120, (0, 5)
    )
    report = json.loads(output.read_text(encoding="utf-8-sig"))
    if (
        not report["kicad_version"].startswith("10.")
        or report["source"] != board.name
        or report["coordinate_units"] != "mm"
        or "error" not in report["included_severities"]
        or not all(
            isinstance(report[k], list)
            for k in ("violations", "schematic_parity", "unconnected_items")
        )
    ):
        raise ValueError("原生 DRC 证据不完整")
    required = {
        "clearance",
        "shorting_items",
        "track_width",
        "tracks_crossing",
        "copper_edge_clearance",
        "unconnected_items",
        "items_not_allowed",
    }
    if any(r["key"] in required for r in report["ignored_checks"]):
        raise ValueError("工程已关闭必要的 DRC 检查，停止自动布线")
    return report


def _bag(records):
    return Counter(json.dumps(r, sort_keys=True) for r in records)


def _improved(before, after, target):
    for key in (
        "source",
        "kicad_version",
        "coordinate_units",
        "included_severities",
        "ignored_checks",
    ):
        if before[key] != after[key]:
            return False
    for key in ("violations", "schematic_parity", "unconnected_items"):
        if _bag(after[key]) - _bag(before[key]):
            return False
    return (
        len(after["unconnected_items"]) < len(before["unconnected_items"])
        and target not in after["unconnected_items"]
    )


def _tasks(report, geo, selected, tried):
    tasks = []
    for row in report["unconnected_items"]:
        ids = tuple(sorted(i.get("uuid", "") for i in row["items"]))
        if (
            row["severity"] == "exclusion"
            or len(ids) != 2
            or ids in tried
            or any(i not in geo.pads for i in ids)
        ):
            continue
        pair = [geo.pads[i] for i in ids]
        net = pair[0][0]
        if net != pair[1][0] or (selected and net not in selected):
            continue
        tasks.append((math.dist(pair[0][1:3], pair[1][1:3]), ids, pair, row))
    return sorted(tasks, key=lambda t: t[:2])


def _route(
    board,
    out,
    engine,
    layers,
    width,
    gap,
    grid,
    vias,
    budget,
    selected,
    widths,
    priority=(),
):
    geo = Geometry(Physical("kicad", board))
    if (
        not layers
        or len(set(layers)) != len(layers)
        or not set(layers) <= set(geo.order)
    ):
        raise ValueError("布线层必须是工程中存在且不重复的铜层")
    unknown = (set(selected) | set(widths)) - {p[0] for p in geo.pads.values()}
    if unknown:
        raise ValueError("未找到指定网络的可识别焊盘：" + ", ".join(sorted(unknown)))
    tried, attempts = set(), []
    raw = board.read_bytes()
    expected = kicad._manifest(board)

    def verify():
        if kicad._manifest(board) != expected:
            raise ValueError("复检期间工程副本发生额外变化，已拒绝候选")

    report = _check(board, out / "before.json", engine)
    verify()
    initial = len(report["unconnected_items"])
    # Routing one edge can make KiCad re-anchor the next airwire on a new
    # segment. Commit a net's pad pairs together so this cannot hide a regression.
    while len(attempts) < budget:
        tasks = _tasks(report, geo, selected, tried)
        if priority:
            ranks = {net: i for i, net in enumerate(priority)}
            tasks.sort(key=lambda t: ranks.get(t[2][0][0], len(priority)))
        if not tasks:
            break
        net = tasks[0][2][0][0]
        size = widths.get(net, width)
        group = []
        candidate = raw
        block_count = len(geo.blocks)
        for _, ids, pair, row in tasks:
            if len(attempts) >= budget:
                break
            if pair[0][0] != net:
                continue
            tried.add(ids)
            attempt = {"net": net, "pads": ids, "width_mm": size, "status": "no_path"}
            attempts.append(attempt)
            for step in (grid, grid / 2):
                path = pathfind(geo, pair, layers, size, gap, step, vias)
                if len(path) >= 2:
                    break
            if len(path) < 2:
                continue
            candidate = _append(candidate, path, size, geo.token(net))
            holes = [a for a, b in pairwise(path) if a[2] != b[2]]
            for x, y, _ in holes:
                geo.blocks.append((geo.order, None, Point(x, y).buffer(VIA / 2)))
            attempt.update(path=path, vias=len(holes))
            group.append((attempt, row))
        if not group:
            continue
        index = len(attempts)
        board.write_bytes(candidate)
        expected[board.name] = hashlib.sha256(candidate).hexdigest()
        after = _check(board, out / f"trial-{index}.json", engine)
        verify()
        accepted = _improved(report, after, group[0][1]) and all(
            row not in after["unconnected_items"] for _, row in group
        )
        for attempt, _ in group:
            attempt.update(
                status="accepted" if accepted else "rolled_back",
                evidence=f"trial-{index}.json",
            )
        if accepted:
            raw, report = candidate, after
            # Existing geometry is immutable. Only index newly committed tracks.
            for attempt, _ in group:
                path = attempt["path"]
                for start, end in pairwise(path):
                    if start[2] == end[2]:
                        copper = LineString([start[:2], end[:2]]).buffer(size / 2)
                        geo.blocks.append(([start[2]], net, copper))
        else:
            board.write_bytes(raw)
            expected[board.name] = hashlib.sha256(raw).hexdigest()
            restored = _check(board, out / f"rollback-{index}.json", engine)
            verify()
            if any(restored[k] != report[k] for k in report if k != "date"):
                raise ValueError("回滚后原生检查与基线不符，拒绝候选")
            del geo.blocks[block_count:]
    final = _check(board, out / "final.json", engine)
    verify()
    if any(final[k] != report[k] for k in report if k != "date"):
        raise ValueError("重新打开后 DRC 结果变化，拒绝候选")
    return {
        "layers": layers,
        "grid_mm": grid,
        "gap_mm": gap,
        "allow_vias": vias,
        "engine_version": final["kicad_version"],
        "before": initial,
        "remaining": len(final["unconnected_items"]),
        "accepted": sum(a["status"] == "accepted" for a in attempts),
        "rolled_back": sum(a["status"] == "rolled_back" for a in attempts),
        "attempts": attempts,
        "violations": len(final["violations"]),
        "parity_issues": len(final["schematic_parity"]),
        "board_sha256": expected[board.name],
    }


def route(
    board,
    out,
    engine=None,
    *,
    layers=None,
    plan_only=False,
    width=0.2,
    gap=0.2,
    grid=0.2,
    vias=True,
    budget=16,
    selected=(),
    widths=None,
    compare_orders=False,
    _priority=(),
):
    board, out = Path(board).resolve(strict=True), Path(out).resolve()
    if board.suffix not in (".kicad_pcb", ".eprj3") or out.is_relative_to(board.parent):
        raise ValueError("请选择 KiCad PCB 或嘉立创工程，输出须在工程目录外")
    widths = widths or {}
    if (
        type(budget) is not int
        or not 1 <= budget <= 64
        or not 0.1 <= grid <= 0.5
        or not 0.05 <= gap <= 2
        or any(not 0.05 <= w <= 2 for w in [width, *widths.values()])
    ):
        raise ValueError("尝试次数 1–64，网格 0.1–0.5 mm，线宽和间距 0.05–2 mm")
    if compare_orders:
        if board.suffix != ".kicad_pcb" or plan_only or len(selected) == 1:
            raise ValueError("顺序重排限 KiCad 多网络布线")
        return _compare_orders(
            board,
            out,
            engine,
            layers=layers,
            width=width,
            gap=gap,
            grid=grid,
            vias=vias,
            budget=budget,
            selected=selected,
            widths=widths,
        )
    if board.suffix == ".eprj3":
        from .eda_router import route_eda

        if len(selected) != 1 or set(widths) - set(selected):
            raise ValueError("嘉立创仅支持单个 --net")
        net = selected[0]
        return route_eda(
            board,
            out,
            engine,
            net,
            widths.get(net, width),
            gap,
            grid,
            plan_only,
            layers,
            vias,
        )
    if plan_only:
        raise ValueError("--plan-only 仅用于嘉立创工程")
    engine = engine or "kicad-cli"
    if layers is None:
        layers = ("F.Cu", "B.Cu")
    if Path(engine).is_file():
        engine = str(Path(engine).resolve())
    original = kicad._manifest(board)
    if board.name not in original:
        raise ValueError("工程清单缺少选中的 PCB")
    out.mkdir(parents=True, exist_ok=False)
    work = out / "working"
    try:
        draft = _copy_project(board, work, original)
        if kicad._manifest(draft) != original:
            raise ValueError("副本与原板不一致")
        summary = _route(
            draft,
            out,
            engine,
            layers,
            width,
            gap,
            grid,
            vias,
            budget,
            selected,
            widths,
            _priority,
        )
        if kicad._manifest(board) != original:
            raise ValueError("布线期间原工程变化，请重新打开")
        summary.update(original_sha256=original[board.name], candidate=None)
        if summary["accepted"]:
            summary["candidate"] = "candidate/" + board.name
        kicad.write_json_new(out / "routing.json", summary)
        if summary["candidate"]:
            work.rename(out / "candidate")
        return summary
    finally:
        if work.is_dir():
            shutil.rmtree(work)


def _compare_orders(board, out, engine, **settings):
    """Retry once on a clean copy, giving blocked nets first access to space."""
    original = kicad._manifest(board)
    out.mkdir(parents=True, exist_ok=False)
    first = route(board, out / "shortest", engine, **settings)
    reports = {"shortest": first}
    priority = list(
        dict.fromkeys(r["net"] for r in first["attempts"] if r["status"] != "accepted")
    )
    if (
        priority
        and first["accepted"]
        and len({r["net"] for r in first["attempts"]}) > 1
    ):
        if kicad._manifest(board) != original:
            raise ValueError("重排前原工程已发生变化")
        reports["blocked_first"] = route(
            board, out / "blocked_first", engine, _priority=priority, **settings
        )

        def baseline(name):
            raw = json.loads(
                (out / name / "before.json").read_text(encoding="utf-8-sig")
            )
            raw.pop("date", None)
            return raw

        if baseline("shortest") != baseline("blocked_first"):
            raise ValueError("多网络候选的原生基线不同，不作推荐")
    metrics = {}
    for name, row in reports.items():
        paths = [a for a in row["attempts"] if a["status"] == "accepted"]
        length = sum(
            math.dist(a[:2], b[:2]) for path in paths for a, b in pairwise(path["path"])
        )
        metrics[name] = dict(
            remaining=row["remaining"],
            violations=row["violations"],
            parity=row["parity_issues"],
            vias=sum(a["vias"] for a in paths),
            length_mm=round(length, 5),
            rollbacks=row["rolled_back"],
        )
        if row["candidate"]:
            candidate = out / name / row["candidate"]
            if kicad._manifest(candidate) != {
                **original,
                board.name: row["board_sha256"],
            }:
                raise ValueError("重排期间候选文件变化")
    if kicad._manifest(board) != original:
        raise ValueError("重排期间原工程发生变化")

    def score(name):
        return tuple(
            metrics[name][k]
            for k in (
                "remaining",
                "violations",
                "parity",
                "vias",
                "length_mm",
                "rollbacks",
            )
        )

    winner = min(metrics, key=score)
    result = dict(reports[winner])
    if result["candidate"]:
        result["candidate"] = winner + "/" + result["candidate"]
    result["ordering"] = dict(chosen=winner, priority=priority, metrics=metrics)
    kicad.write_json_new(out / "routing.json", result)
    return result
