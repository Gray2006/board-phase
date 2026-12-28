from pathlib import Path

import pytest

from boardphase import llm, workbench as wb
from test_physical import eda_project,kc_project

DEMO=Path(wb.__file__).with_name("demo.kicad_pcb")


def test_sample_view_and_reference_lookup(tmp_path):
    snap=wb.inspect_board(DEMO,tmp_path)
    assert snap.facts["counts"]["pad"]==6
    assert "U1 6 · +3V3" in wb.offline(wb.evidence_for(snap,"请介绍 U1"))
    assert "0.2200" in wb.offline(wb.evidence_for(snap,"供电线宽"))
    assert "尚未" in wb.offline(wb.evidence_for(snap,"DRC"))
    assert 'data-name="U1"' in snap.report.read_text(encoding="utf8")
    assert "C1" in wb.offline(wb.evidence_for(snap,"去耦电容"))


def test_project_paths(tmp_path):
    p=kc_project(tmp_path)
    assert wb.resolve_project(p.parent)==p
    with pytest.raises(ValueError):
        wb.inspect_board(p,p.parent/"output")
    (p.parent/"other.kicad_pcb").touch()
    with pytest.raises(ValueError):
        wb.resolve_project(p.parent)
    with pytest.raises(ValueError):
        wb.resolve_project(p.with_suffix(".kicad_sch"))


def test_easyeda_and_stale_evidence(tmp_path):
    p=eda_project(tmp_path)
    s=wb.inspect_board(p,tmp_path/"out")
    assert s.board.engine=="easyeda"
    assert "地铜" in wb.offline(wb.evidence_for(s,"回流"))
    p.write_text("changed")
    with pytest.raises(ValueError,match="变化"):
        wb.try_copy(s,tmp_path/"out")
    with pytest.raises(ValueError,match="变化"):
        wb.evidence_for(s,"U1")


@pytest.mark.parametrize("provider",["openai","deepseek","qwen"])
def test_cloud_requires_consent(monkeypatch,provider):
    monkeypatch.setattr(llm,"_ua_transport",lambda:pytest.fail("unexpected network"))
    with pytest.raises(ValueError,match="确认"):
        wb.ask({},provider,"","fake-key")


@pytest.mark.parametrize("provider",["openai","deepseek","qwen","ollama"])
def test_chat_transport(monkeypatch,provider):
    calls=[]
    def complete(url,headers,payload):
        calls.append((url,headers,payload))
        return {"choices":[{"message":{"content":"review"}}]}
    monkeypatch.setattr(llm,"_ua_transport",lambda:complete)
    assert wb.ask({"question":"U1"},provider,"test","sentinel",True)=="review"
    url,headers,payload=calls[0]
    assert "sentinel" not in str(payload)
    assert payload["model"]=="test"
    if provider=="ollama":
        assert url.startswith("http://127.0.0.1:") and not headers
    else:
        assert url.startswith("https://") and headers["Authorization"]=="Bearer sentinel"


def test_secret_not_echoed(monkeypatch):
    def fail(*args):
        raise ValueError("secret-value")
    monkeypatch.setattr(llm,"_ua_transport",lambda:fail)
    with pytest.raises(ValueError) as e:
        wb.ask({},"openai","","secret-value",True)
    assert "secret-value" not in str(e.value)
