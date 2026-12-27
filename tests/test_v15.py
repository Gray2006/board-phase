from pathlib import Path
from types import SimpleNamespace
import pytest

from boardphase import copper, design, trials
from boardphase.physical import Physical
from boardphase.cli import main
from boardphase.board_view import arc_path
from test_physical import eda_project,kc_project


def test_eda_design(tmp_path):
    board=eda_project(tmp_path)
    html=tmp_path/"easy.html"
    assert main(["design","--board",str(board),"--out",str(html)])==0
    text=html.read_text(encoding="utf8")
    assert "Inner2" in text and "无可用参考 1" in text
    assert 'transform="scale(1 -1)"' in text
    assert main(["design","--board",str(board),"--native-svg","--out",str(tmp_path/"no.html")])!=0


def test_manual_toc_exclusion():
    hits=design.passages(["4.1   I2C interface . . . . . . . . 19","SDA needs an external pull-up"],"I2C")
    assert [h["page"] for h in hits]==[2]


def test_catalog_is_pinned():
    from urllib.parse import urlsplit
    assert len({urlsplit(url).hostname for url,_ in design.CATALOG.values()})>=5
    assert all(url.startswith("https://") and len(bytes.fromhex(digest))==32 for url,digest in design.CATALOG.values())


def test_st_manual(monkeypatch):
    monkeypatch.setattr(design,"document",lambda *args:dict(pinned=True,pages=["LSM6DS3TR-C"]))
    board=SimpleNamespace(records=[dict(kind="component",component_ref="U5",value="LSM6DS3TR-C"),
                                  dict(kind="pad",component_ref="U5",pin="12",net="IMU_CS")])
    checks=design.review(board,"I2C")["chips"][0]["checks"]
    assert "IMU_CS" in checks[1] and "p.39" in checks[2]


@pytest.mark.parametrize("label",["VCC","3V3","+3.3V","/VBUS","5V"])
def test_rails(label):
    assert copper.power(label)
    assert not copper.power("VCC_SENSE")


def test_arc_and_malformed():
    pts=copper.outline([0,0,"ARC",180,2,0,"L",3,4])
    assert pts[-2:]==[(2,0),(3,4)]
    assert min(p[1] for p in pts)==pytest.approx(-1)
    assert "A1." in arc_path({"mid_mm":["1","1"]},(0,0),(2,0))
    with pytest.raises(ValueError):
        copper.outline([0,0,"bad",2,3])


@pytest.mark.parametrize("width,expected",[(5,"covered"),(1,"projection_review")])
def test_return_projection(width,expected):
    board=SimpleNamespace(engine="kicad",order=["F.Cu","B.Cu"],filled=[
        ("B.Cu","GND",[(0,0),(width,0),(width,4),(0,4)])],records=[
            dict(kind="trace",subtype="segment",net="CLK",start_mm=[0,1],end_mm=[2,1],copper_layers=["F.Cu"],id="a")])
    assert copper.analyze(board)["stats"][expected]==1
    board.filled=[]
    assert copper.analyze(board)["stats"]["reference_unknown"]==1


def test_non_adjacent_reference():
    board=SimpleNamespace(engine="kicad",order=["L1","L2","L3"],filled=[
        ("L3","GND",[(0,0),(4,0),(4,4),(0,4)])],records=[
            dict(kind="trace",subtype="segment",net="CLK",start_mm=[0,1],end_mm=[2,1],copper_layers=["L1"],id="a")])
    assert copper.analyze(board)["stats"]["reference_unknown"]==1


def test_eda_pad_and_rotation(tmp_path):
    b=Physical("easyeda",eda_project(tmp_path))
    snap,rows,_=b.eda_geometry
    rows.extend([("ATTR","a",dict(key="Footprint",value="fp",parentId="c")),
                 ("COMPONENT","c",dict(x=1900,y=-1330,angle=-90,layerId=1)),
                 ("PAD_NET","PAD_NET:c:21:e124",dict(padNet="CLK"))])
    snap[("pcb/board.epcb2","fp","FOOTPRINT","PAD","e124")]=dict(num="21",centerX=167.32,centerY=49.21,
        defaultPad=dict(padType="RECT",width=12,height=20),layerId=1)
    pad=next(obj for kind,layers,net,obj in copper.eda_features(b,copper.Counter()) if kind=="pad")
    assert pad[0]==pytest.approx((1949.21*.0254,-1497.32*.0254))


def test_trials_rank_and_protect(tmp_path):
    r=dict(accepted=1,baseline=10,remaining=9,rollbacks=0,strategy="forward")
    assert trials.choose([r,dict(r,strategy="reverse")])==["forward","reverse"]
    assert not trials.choose([dict(r,accepted=0),dict(r,remaining=10)])
    board=kc_project(tmp_path)
    with pytest.raises(ValueError):
        trials.run(board,board.parent/"bad")
    with pytest.raises(ValueError):
        trials.run(board,tmp_path/"bad",budget=9)


def test_native_images_only(tmp_path,monkeypatch):
    b=Physical("kicad",kc_project(tmp_path))
    import subprocess
    def export(cmd,**kwargs):
        assert Path(cmd[-1])!=b.project
        Path(cmd[cmd.index("-o")+1]).write_text("<svg><script>bad()</script></svg>")
    monkeypatch.setattr(subprocess,"run",export)
    output=copper.native_views(b)
    assert output.count("data:image/svg+xml;base64")==6 and "<script>" not in output
