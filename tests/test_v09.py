import json
from pathlib import Path

import pytest

from boardphase.cli import main
from boardphase.corpus import BoardEntry, Corpus, load_corpus
from boardphase.evaluation import evaluate, metrics, single_device_nets
from boardphase.llm import LlmError, build_completion, load_calls
from boardphase.models import checked

ROOT = Path(__file__).resolve().parents[1]
PROJECT = str(ROOT / "tests/fixtures/eprj3-example")
GOOD = json.dumps(dict(figure=["C1"], ground=["R2"], gaps=[], closure=0.7,
                       features=[], summary="read"))


def test_demo(tmp_path):
    assert main(["demo", "--out", str(tmp_path)]) == 0
    assert json.loads((tmp_path / "summary.json").read_text())[0]["verified"]
    assert (tmp_path / "0.html").is_file()


def test_models_no_secret(monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_API_KEY", "test-private-value")
    assert main(["models", "--json"]) == 0
    raw = capsys.readouterr().out
    assert "test-private-value" not in raw
    assert "gguf" in {x["provider"] for x in json.loads(raw)}


@pytest.mark.parametrize("value", ["", "{}", "[]", "bad", GOOD.replace("0.7", "1.2"),
                                   GOOD.replace("0.7", "NaN"), GOOD.replace('["C1"]', 'true')])
def test_checked_rejects_invalid(value):
    with pytest.raises(LlmError):
        checked(lambda _: value)("test")


def test_gguf_missing_file(tmp_path):
    with pytest.raises(LlmError):
        build_completion("gguf", str(tmp_path / "missing"))


def test_api_failure_no_key_in_error():
    def bad(prompt):
        raise ValueError("test-private-value")
    with pytest.raises(LlmError) as caught:
        checked(bad)("test")
    assert "test-private-value" not in str(caught.value)


def test_compare_and_replay(tmp_path, monkeypatch):
    def backend(provider, model):
        if provider == "broken":
            raise LlmError("missing")
        return lambda prompt: GOOD, model
    monkeypatch.setattr("boardphase.quickstart.build_completion", backend)
    assert main(["compare", "--project", PROJECT, "--out", str(tmp_path),
                 "--model", "a:first", "--model", "broken", "--model", "b:second"]) == 5
    rows = json.loads((tmp_path / "summary.json").read_text())
    assert "3.html" in (tmp_path / "index.html").read_text(encoding="utf-8")
    assert [r["ok"] for r in rows] == [True, True, False, True]
    source = tmp_path / "3.bs.json"
    assert len(load_calls(source)) == 5
    assert main(["diagnose", "--project", PROJECT, "--rounds", "1",
                 "--llm-replay", str(source), "--out", str(tmp_path / "copy.json")]) == 0
    assert main(["diagnose", "--project", PROJECT, "--llm-replay", str(source),
                 "--out", str(source)]) == 4


def test_human_no_labels():
    corpus = load_corpus(ROOT / "corpus/corpus.json")
    result = evaluate(corpus)
    assert not result["evaluated"]
    assert result["micro"]["f1"] is None


def test_human_micro(tmp_path, monkeypatch):
    corpus = Corpus(entries=[BoardEntry("x", "x", "", labeled_by="reviewer",
                                       key_items=["C1", "C2", "C1"])], root=tmp_path)
    (tmp_path / "x").mkdir()
    (tmp_path / "x/material.md").write_text("- C1\n- C2\n- R2\n")
    monkeypatch.setattr("boardphase.llm.build_completion", lambda *a: (lambda p: GOOD, "fake"))
    result = evaluate(corpus, provider="fake")
    assert result["micro"] == metrics(1, 0, 1)
    assert result["boards"][0]["missed"] == ["C2"]


def test_topology():
    corpus = load_corpus(ROOT / "corpus/corpus.json")
    assert corpus.size >= 30
    assert evaluate(corpus, "review-list")["micro"] == metrics(21, 0, 0)
    assert evaluate(corpus, "single-device")["evaluated"] == 27
    assert single_device_nets("- A.1 -> VIN\n- A.2 -> VIN\n- B.1 -> X\n- A.3 -> X") == ["VIN"]


def test_incomplete_model_fails(tmp_path, monkeypatch):
    monkeypatch.setattr("boardphase.llm.build_completion", lambda *a: (lambda p: "bad", "fake"))
    assert main(["diagnose", "--project", PROJECT, "--llm", "test", "--rounds", "1",
                 "--out", str(tmp_path / "bad.json")]) == 5


@pytest.mark.parametrize("provider", ["openai", "deepseek", "ollama", "vllm"])
def test_provider_contract(monkeypatch, provider):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-only")
    sent = []

    def transport(url, headers, payload):
        sent.append(payload)
        return {"choices": [{"message": {"content": GOOD}}]}

    monkeypatch.setattr("boardphase.llm._ua_transport", lambda: transport)
    complete, name = build_completion(provider, "model-for-test")
    assert complete("board") == GOOD
    assert sent[0]["model"] == name == "model-for-test"


def test_gguf_identifier_constraints(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    class Engine:
        def __init__(self, **kwargs):
            pass

        def create_chat_completion(self, **kwargs):
            schema = kwargs["response_format"]["schema"]
            ids = schema["properties"]["figure"]["items"]["enum"]
            assert set(ids) == {"C1", "R2", "C1.1", "GND"}
            return {"choices": [{"finish_reason": "stop", "message": {"content": GOOD}}]}

    monkeypatch.setitem(sys.modules, "llama_cpp", SimpleNamespace(Llama=Engine))
    path = tmp_path / "test.gguf"
    path.touch()
    complete, _ = build_completion("gguf", str(path))
    assert complete("材料：\n- C1\n- R2\n- C1.1 -> GND\n## 项名规范\n- U1") == GOOD


def test_invalid_thread_setting(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace
    monkeypatch.setitem(sys.modules, "llama_cpp", SimpleNamespace(Llama=None))
    path = tmp_path / "test.gguf"
    path.touch()
    monkeypatch.setenv("BOARDPHASE_THREADS", "0")
    with pytest.raises(LlmError, match="BOARDPHASE_THREADS"):
        build_completion("gguf", str(path))
