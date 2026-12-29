"""Desktop feedback to the local CGK kernel. No model or network calls."""

import hashlib
import os
import sqlite3
from contextlib import closing

from .board_context import hash_json, read_artifact
from .cgk_bridge import learn_connection, CGKBridgeError
from .learning import LearningJournal
from .physical import Physical


def journal_path(root, snap):
    source = snap.source.resolve()
    folder = root.resolve() / "cgk"
    if folder.is_symlink() or folder.is_relative_to(source.parent):
        raise ValueError("CGK 记忆须在工程外")
    project = hashlib.sha256(os.fsencode(os.path.normcase(str(source)))).hexdigest()
    return folder / f"{project}-{hash_json(snap.manifest)}.sqlite3"


def recall(root, snap):
    snap.check()
    path = journal_path(root, snap)
    if not path.exists():
        return []
    return LearningJournal(path).cgk_receipts(100)


def forget(root, snap):
    snap.check()
    path = journal_path(root, snap)
    if path.exists():
        journal = LearningJournal(path)
        with closing(sqlite3.connect(journal.path)) as db, db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("DELETE FROM bp_cgk")


def feedback(root, snap, *, context=None):
    """Feed up to three new facts to a caller-owned offline kernel or a private batch."""
    from agh_cgk.loop import CGKContext

    if context is None:
        context = CGKContext()
    return _transfer(root, snap, context, False)


def restore_context(root, snap):
    """Build an isolated kernel from up to 100 previously observed connections."""
    from agh_cgk.loop import CGKContext

    ctx = CGKContext()
    _transfer(root, snap, ctx, True)
    return ctx


def _transfer(root, snap, context, restore):
    snap.check()
    if (
        snap.board.engine != "easyeda"
        or snap.facts.get("issues") is None
        or snap.candidate
    ):
        raise ValueError("请先在嘉立创原板上运行原生检查")
    check = snap.report.parent / "check"
    native = check / "native"
    receipt = check / "capture-receipt.json"
    netlist = native / "netlist.json"
    expected = read_artifact(receipt)[0]["engine_report_sha256"]["netlist.json"]
    board = Physical("easyeda", snap.source, native=native, receipt=receipt)
    if board.source_hash != snap.board.source_hash:
        raise ValueError("学习来源与原板不一致")
    path = journal_path(root, snap)
    path.parent.mkdir(parents=True, exist_ok=True)
    prior = recall(root, snap)
    candidates = {
        (r["component_ref"], r["pin"], r["net"])
        for r in board.records
        if r["kind"] == "pad" and r["component_ref"] and r["net"]
    }

    def rank(row):
        ref, pin, net = row
        return (
            not ref.startswith("U"),
            not net.upper().startswith(("SCL", "SDA", "SPI", "UART")),
            row,
        )

    pending = []
    rejected = []
    for ref, pin, net in sorted(candidates, key=rank):
        known = any(
            f"：{ref} 的引脚 {pin} " in r["claim"]
            and r["claim"].endswith("网络 " + net)
            for r in prior
        )
        if known != restore:
            continue
        if len(pending) + len(rejected) >= (100 if restore else 3) or (
            not restore and len(prior) + len(pending) >= 100
        ):
            break
        try:
            item = learn_connection(
                snap.source, netlist, ref, pin, net, context=context
            )
        except CGKBridgeError as exc:
            rejected.append(f"{ref}.{pin} · {exc}")
            continue
        if (
            item["source_hashes"][1] != expected
            or not item["cgk_memory_verified"]
            or item["model_calls"]
        ):
            raise ValueError("学习证据不匹配")
        pending.append(item)
    snap.check()
    if read_artifact(netlist)[1] != expected:
        raise ValueError("网表已变化，未保存学习结果")
    if restore:
        if rejected or len(pending) != len(prior):
            raise ValueError("已存连接未全部通过复核，放弃恢复")
        return
    journal = LearningJournal(path)
    added = sum(journal.remember_cgk(item) for item in pending)
    return f"CGK 本地学习 · 新增 {added} 条，拒绝 {len(rejected)} 条。\n" + "\n".join(
        rejected
    )
