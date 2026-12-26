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
