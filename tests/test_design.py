from types import SimpleNamespace

import pytest

from boardphase import design
from boardphase.cli import main
from boardphase.physical import Physical, compare
from boardphase.repair import _route, KiCadError
from test_physical import SIX, kc_project, kc_ev


@pytest.mark.parametrize("n,m", [(1,2),(2,1),(2,2)])
def test_ambiguous_never_added_or_removed(tmp_path,n,m):
    p = kc_project(tmp_path)
    def read(count):
        p.write_text(SIX.replace('(uuid "via-blind")', '(uuid "via-through")') if count==2 else SIX)
        return Physical("kicad", p)
    diff = compare(read(n),read(m))
    assert diff["identity_conflicts"] == 1
    assert not any(x["id"]=="via-through" and x["change"]!="ambiguous" for x in diff["items"])


def test_missing_and_collision(tmp_path):
    p = kc_project(tmp_path)
    p.write_text(SIX.replace('(uuid "via-blind")',''))
    b = Physical("kicad",p)
    assert compare(b,b)["missing_id_before"] == 1
    target = "2ff86aa9-27c7-4889-95ea-a9e4ce14563d"
    with pytest.raises(KiCadError, match="唯一"):
        _route(SIX.replace("via-blind",target.upper()),target)


def test_cli_sync_and_escaping(tmp_path):
    p = kc_project(tmp_path)
    ev = kc_ev(p,tmp_path)
    other = tmp_path/"other.kicad_pcb"
    other.write_text(SIX.replace("0.0001","0.12"))
    out = tmp_path/"report.html"
    args = ["design","--board",str(p),"--after",str(other),"--evidence",str(ev),
            "--intent","</p><script>bad()</script>","--out",str(out)]
    assert main(args)==0
    s = out.read_text(encoding="utf-8")
    assert s.count("<svg ")==2 and "0.0001 → 0.12" in s
    assert 'class="issue"' in s and 'class="diff"' in s and '<script>bad()' not in s
    assert main(args)!=0


def test_manual_boundary(tmp_path,monkeypatch):
    monkeypatch.setattr(design.urllib.request,"build_opener",lambda *a:pytest.fail("network"))
    assert not design.document("../../invalid",tmp_path,True)
    assert not design.document("BME680",tmp_path,False)
    assert not design.document("UNSUPPORTED",tmp_path,True)
    (tmp_path/"BME680.pdf").write_bytes(b"%PDF-fake")
    with pytest.raises(ValueError,match="版本"):
        design.document("BME680",tmp_path,False)


def test_local_page_selection(tmp_path,monkeypatch):
    (tmp_path/"XYZ.pdf").write_bytes(b"%PDF-demo")
    monkeypatch.setattr(design.subprocess,"run",lambda *a,**kw:SimpleNamespace(stdout=b"XYZ\fI2C pull-up"))
    doc = design.document("XYZ",tmp_path,False)
    assert not doc["pinned"]
    assert design.passages(doc["pages"],"I2C")[0]["page"]==2


@pytest.mark.parametrize("net,expected",[("VIO","：同网"),("CS","未直接同网"),("","证据不足")])
def test_intent_needs_evidence(monkeypatch,net,expected):
    monkeypatch.setattr(design,"document",lambda *a:dict(pinned=True,pages=["interface"]))
    b = SimpleNamespace(records=[dict(kind="component",component_ref="U1",value="BME680")]+
        [dict(kind="pad",pin=p,component_ref="U1",net=n) for p,n in [("2",net),("6","VIO")]])
    r = design.review(b,"I²C")
    assert expected in r["chips"][0]["checks"][-1]
    assert "SPI" in design.review(b,"SPI")["chips"][0]["checks"][-1]


@pytest.mark.parametrize("finish,key,accepted",[("stop","0",True),("stop","99",False),("length","0",False)])
def test_model_constrained_to_evidence(monkeypatch,finish,key,accepted):
    from boardphase import models
    class Model:
        def create_chat_completion(self,**kwargs):
            return {"choices":[{"finish_reason":finish,"message":{"content":'{"priority":"'+key+'"}'}}]}
    monkeypatch.setattr(models,"load_local",lambda model:(Model(),SimpleNamespace(name="fake")))
    report = {"intent":"I2C","chips":[{"ref":"U1","part":"BME680","pins":{},"checks":["p.45 check"],"passages":[]}]}
    if accepted:
        design.advise(report,"fake")
        assert report["advice"]["text"]=="U1 · p.45 check"
    else:
        with pytest.raises(ValueError):
            design.advise(report,"fake")
        assert "advice" not in report


def test_layout_candidates(monkeypatch):
    monkeypatch.setattr(design,"document",lambda *a:dict(pinned=True,pages=["interface"]))
    rows = [dict(kind="component",component_ref=ref,value=value,anchor_mm=xy)
            for ref,value,xy in [("U1","BME680",[0,0]),("C1","100nF",[3,4]),("C2","10uF",[1,0])]]
    for ref,pin,net in [("U1","6","V"),("U1","1","G"),("C1","1","V"),("C1","2","G"),
                        ("C2","1","OTHER"),("C2","2","G")]:
        rows.append(dict(kind="pad",component_ref=ref,pin=pin,net=net))
    result=design.review(SimpleNamespace(records=rows),"I2C")["chips"][0]["checks"][-1]
    assert "5.00 mm" in result and "C2" not in result
