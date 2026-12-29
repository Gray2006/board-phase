import hashlib
import json
from types import SimpleNamespace as NS

import pytest

from boardphase import cgk_bridge, cgk_local
from boardphase.workbench import Snapshot, fingerprint


def snapshot(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    source = project / "board.eprj3"
    source.write_text("{}")
    report = tmp_path / "review" / "review.html"
    native = report.parent / "check" / "native"
    native.mkdir(parents=True)
    (native / "netlist.json").write_text("{}")
    digest = hashlib.sha256(b"{}").hexdigest()
    (native.parent / "capture-receipt.json").write_text(
        json.dumps({"engine_report_sha256": {"netlist.json": digest}})
    )
    board = NS(
        engine="easyeda",
        source_hash="source",
        records=[
            dict(kind="pad", component_ref="U1", pin=str(i), net=f"SCL{i}")
            for i in range(5)
        ],
    )
    return Snapshot(source, board, report, fingerprint(source), {"issues": []}), digest


def test_feedback_local_kernel(tmp_path, monkeypatch):
    ctx = pytest.importorskip("agh_cgk.loop").CGKContext()
    snap, digest = snapshot(tmp_path)
    root = tmp_path / "reviews"
    monkeypatch.setattr(cgk_local, "Physical", lambda *a, **kw: snap.board)

    def proof(src, netlist, ref, pin, net):
        return dict(
            claim=f"板级记录一致性：{ref} 的引脚 {pin} 在两份记录中均记录于网络 {net}",
            source_hashes=["a" * 64, digest],
            scope="test",
            source_record=dict(
                kind="persisted_pcb_pad_net_record", sha256="a" * 64, pin=pin
            ),
            engine_record=dict(
                kind="native_schematic_netlist_export", sha256=digest, pin=pin
            ),
        )

    monkeypatch.setattr(cgk_bridge, "connection_observation", proof)
    for count in (3, 5, 5):
        cgk_local.feedback(root, snap, context=ctx)
        rows = cgk_local.recall(root, snap)
        assert len(rows) == len(ctx.memory.all()) == count
        assert {
            ctx.memory.retrieve_verified(m.memory_id).content for m in ctx.memory.all()
        } == {r["claim"] for r in rows}
    restored = cgk_local.restore_context(root, snap)
    assert len(restored.memory.all()) == 5
    with pytest.raises(ValueError):
        (snap.report.parent / "check/native/netlist.json").write_text(
            '{"tampered":true}'
        )
        cgk_local.restore_context(root, snap)
    snap.source.write_text('{"changed":true}')
    with pytest.raises(ValueError):
        cgk_local.recall(root, snap)
    snap.manifest = fingerprint(snap.source)
    assert not cgk_local.recall(root, snap)
    snap.source.write_text("{}")
    snap.manifest = fingerprint(snap.source)
    cgk_local.forget(root, snap)
    assert not cgk_local.recall(root, snap)


def test_no_project_writes(tmp_path):
    snap, _ = snapshot(tmp_path)
    with pytest.raises(ValueError):
        cgk_local.journal_path(snap.source.parent, snap)
    assert not cgk_local.recall(tmp_path / "reviews", snap)
    assert not (tmp_path / "reviews").exists()
