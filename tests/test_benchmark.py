import json
from pathlib import Path

import pytest

from boardphase.benchmark import benchmark, compare_files, mutations, score, select
from boardphase.corpus import load_corpus
from boardphase.quickstart import cross_review, comparison_page

ROOT = Path(__file__).resolve().parents[1]


def test_reproducible_and_reversible():
    edges = [("C1","1","GND"), ("R1","2","VIN"), ("U1","2","SIG")]
    cases = list(mutations(edges, 10, "a"))
    assert cases == list(mutations(edges, 10, "a"))
    assert {c[0] for c in cases} >= {"ground","power","signal","swap","rewire","control"}
    for kind, changed, removed, added in cases:
        if kind == "control":
            assert sorted(changed) == sorted(edges)
        else:
            assert sorted(changed) != sorted(edges)


def test_validation_rejects_regression():
    old = dict(policy="old", f1=.6, fp=0)
    new = dict(policy="new", f1=.8, fp=0)
    groups = {"train":[old,new],"validation":[old,dict(new,fp=2)]}
    assert select(groups,"old") == ("new","old")
    groups["validation"] = [old,new]
    assert select(groups,"old") == ("new","new")


def test_confusion_matrix():
    rows = [dict(kind=k, flags={"a":p}) for k in ("control","swap") for p in (True,False)]
    result = score(rows,"a")
    assert result["fpr"] == result["f1"] == .5


def test_history_and_split(tmp_path):
    corpus = load_corpus(ROOT / "corpus/corpus.json")
    result = benchmark(corpus, 1, tmp_path)
    assert sum(r["files"] for r in result["drc"].values()) == 6
    assert {x["split"] for x in result["cases"]} == {"train","test","validation"}
    assert all(result["splits"][x["board"]] == x["split"] for x in result["cases"])
    assert all(row["flags"]["edge-identity"] == (row["kind"] != "control")
               for row in result["cases"])
    assert (tmp_path/"index.html").is_file()
    assert json.loads((tmp_path/"results.json").read_text())["dataset"] == result["dataset"]
    repeat = benchmark(corpus, 1, tmp_path)
    assert repeat["state"]["previous"] == result["state"]["active"]
    if result["state"]["action"] == "promote":
        assert benchmark(corpus,1,tmp_path,True)["state"]["active"] == "two-views"
    p = tmp_path / "before.md"
    p.write_text("- C1.1 -> GND\n- U1.2 -> VIN")
    assert not compare_files(p,p,tmp_path)["alert"]


def test_cross_review_ignores_duplicates_and_failures():
    vote = dict(provider="gguf",model="A",ok=True,shared=["GND"],added=["<x>"],
                missing=[],report="1.html",evidence="1.json")
    rows = [vote,vote,vote,dict(vote,model="B",added=[]),dict(vote,ok=False,model="C")]
    review = cross_review(rows)
    assert review["models"] == 2 and review["majority"] == ["GND"]
    assert review["disputed"] == ["<x>"]
    assert "<x>" not in comparison_page(rows)


def test_no_history(tmp_path):
    with pytest.raises(ValueError):
        compare_files(None,None,tmp_path)


def test_equal_degree_swap_and_pin_changes_are_not_equal_edges():
    from boardphase.benchmark import observe, signals

    devices = ["R1", "R2", "R3", "R4"]
    original = [("R1", "1", "A"), ("R2", "1", "B"),
                ("R3", "1", "A"), ("R4", "1", "B")]
    swapped = [("R1", "1", "B"), ("R2", "1", "A"), *original[2:]]
    before = observe(devices, original)
    _, swap = signals(before, observe(devices, swapped))
    assert not swap["degree"] and swap["edge-identity"]
    pin = [("R1", "2", "A"), *original[1:]]
    assert signals(before, observe(devices, pin))[1]["edge-identity"]
    assert not signals(before, observe(devices, original[::-1]))[1]["edge-identity"]


def test_edge_identity_preserves_connection_multiplicity():
    from boardphase.benchmark import observe, signals

    before = [("R1", "1", "A"), ("R1", "1", "A"), ("R2", "1", "B")]
    after = [("R1", "1", "A"), ("R2", "1", "B"), ("R2", "1", "B")]
    assert set(before) == set(after)
    assert signals(observe([], before), observe([], after))[1]["edge-identity"]


def test_compare_reports_exact_change_even_under_legacy_policy(tmp_path):
    import sqlite3

    with sqlite3.connect(tmp_path / "history.sqlite") as db:
        db.execute("CREATE TABLE runs(id INTEGER PRIMARY KEY, active TEXT)")
        db.execute("INSERT INTO runs(active) VALUES ('degree')")
    before, after = tmp_path / "before.md", tmp_path / "after.md"
    before.write_text("- R1.1 -> A\n- R2.1 -> B\n", encoding="utf-8")
    after.write_text("- R1.1 -> B\n- R2.1 -> A\n", encoding="utf-8")
    result = compare_files(before, after, tmp_path)
    assert result["policy"] == "degree" and not result["alert"]
    assert result["structural_change"] and len(result["removed"]) == len(result["added"]) == 2
    assert not compare_files(before, before, tmp_path)["structural_change"]
    with sqlite3.connect(tmp_path / "history.sqlite") as db:
        db.execute("INSERT INTO runs(active) VALUES ('edge-identity')")
    assert compare_files(before, after, tmp_path)["alert"]


def test_upgrade_history_retains_legacy_policy_and_rollback(tmp_path):
    import sqlite3

    from boardphase.benchmark import record

    fingerprint = "unchanged-dataset"
    old = dict(policy="views+degree", f1=.8, fp=0)
    old_groups = {"train": [old, dict(old, policy="two-views", f1=.5)],
                  "validation": [old, dict(old, policy="two-views", f1=.5)]}
    assert record(tmp_path, fingerprint, old_groups)["active"] == "views+degree"
    new = dict(policy="edge-identity", f1=1., fp=0)
    groups = {key: [*rows, new] for key, rows in old_groups.items()}
    result = record(tmp_path, fingerprint, groups)
    assert result == dict(previous="views+degree", candidate="edge-identity",
                          active="edge-identity", action="promote")
    assert record(tmp_path, fingerprint, groups, rollback=True)["active"] == "views+degree"
    with sqlite3.connect(tmp_path / "history.sqlite") as db:
        assert db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 3
