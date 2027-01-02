import pytest

from boardphase.schematic_identity import page_bindings, probe_page_symbols
from test_cross_probe import ROOT,SHEET,NEXT,SYM, hierarchy_snapshot
from boardphase.cross_probe import sheet_inventory

PATH=f"/{ROOT}/{SHEET}/{NEXT}"
PLOTS={"test.svg","test-Divider.svg","test-Divider-Filter.svg"}


def native_xml():
    def entry(number,name,stamps,source):
        return f'<sheet number="{number}" name="{name}" tstamps="{stamps}"><title_block><source>{source}</source></title_block></sheet>'
    return ('<export><design>'+entry(1,"/","/","test.kicad_sch")+
            entry(2,"/Divider/",f"/{SHEET}/","child.kicad_sch")+
            entry(3,"/Divider/Filter/",f"/{SHEET}/{NEXT}/","nested.kicad_sch")+
            '</design><components><comp ref="R1">'+
            f'<sheetpath names="/Divider/Filter/" tstamps="/{SHEET}/{NEXT}/"/><tstamps>{SYM}</tstamps>'+
            '</comp></components></export>').encode()


def inventory(tmp_path):
    s=hierarchy_snapshot(tmp_path)
    return sheet_inventory(tmp_path,"test.kicad_sch",s.manifest)


def test_native_hierarchy_receipt(tmp_path):
    result=page_bindings(native_xml(),inventory(tmp_path),"test.kicad_sch",PLOTS)
    page=result["test-Divider-Filter.svg"]
    assert page["sheet_instance"]==PATH and page["page_number"]=="3"
    assert page["native_symbols"]==[{"reference":"R1","symbol_uuid":SYM}]


@pytest.mark.parametrize("mutation",["source","name","page","tstamp","plot_names","unsafe_xml"])
def test_reject_inconsistent_native_page(tmp_path,mutation):
    xml=native_xml(); plots=PLOTS
    if mutation=="source": xml=xml.replace(b"nested.kicad_sch",b"child.kicad_sch")
    elif mutation=="name": xml=xml.replace(b"/Divider/Filter/",b"/Another/Filter/")
    elif mutation=="page": xml=xml.replace(b'number="3"',b'number="2"')
    elif mutation=="tstamp": xml=xml.replace(f"/{SHEET}/{NEXT}/".encode(),f"/{SHEET}/".encode())
    elif mutation=="plot_names": plots={"test.svg","wrong.svg","test-Divider.svg"}
    else: xml=b'<!DOCTYPE x [<!ENTITY y SYSTEM "file:///etc/passwd">]>'+xml
    with pytest.raises(ValueError):
        page_bindings(xml,inventory(tmp_path),"test.kicad_sch",plots)


def test_probe_binds_only_confirmed_native_symbols(tmp_path):
    bindings=page_bindings(native_xml(),inventory(tmp_path),"test.kicad_sch",PLOTS)
    symbol={"reference":"R1","symbol_uuid":SYM,"sheet_instance":PATH,"source_schematic":"nested.kicad_sch"}
    receipt={"root_schematic":"test.kicad_sch","pcb_sha256":"abc","source_manifest":{"x":"sha"},
             "pages":[bindings["test.svg"],bindings["test-Divider-Filter.svg"]],
             "hierarchical_page_identity":True}
    probe={k:receipt[k] for k in ("root_schematic","pcb_sha256","source_manifest")}
    probe["symbols"]=[symbol]
    assert probe_page_symbols(receipt,probe)=={1:[symbol]}
    assert probe_page_symbols(receipt,{**probe,"source_manifest":{"x":"new"}})=={}
    assert probe_page_symbols(receipt,{**probe,"symbols":[{**symbol,"sheet_instance":"/"+ROOT}]})=={}
    assert probe_page_symbols({**receipt,"hierarchical_page_identity":False,"pages":[bindings["test.svg"]]},probe)=={}


def test_duplicate_native_reference_not_linked(tmp_path):
    xml=native_xml()
    comp=xml[xml.index(b"<comp ref="):xml.index(b"</comp>")+7]
    xml=xml.replace(b"</components>",comp+b"</components>")
    binding=page_bindings(xml,inventory(tmp_path),"test.kicad_sch",PLOTS)
    assert binding["test-Divider-Filter.svg"]["native_symbols"]==[]


def test_legacy_single_root_still_valid(tmp_path):
    symbol={"reference":"R1","symbol_uuid":SYM,"sheet_instance":"/"+ROOT,"source_schematic":"test.kicad_sch"}
    receipt={"root_schematic":"test.kicad_sch","pcb_sha256":"x","source_manifest":{"x":"sha"},
             "pages":[{"name":"test.svg"}]}
    probe={k:receipt[k] for k in ("root_schematic","pcb_sha256","source_manifest")}
    probe["symbols"]=[symbol]
    assert probe_page_symbols(receipt,probe)=={0:[symbol]}


def test_duplicate_or_unsafe_sheet_names_refuse_native_map(tmp_path):
    records=inventory(tmp_path)
    records[PATH]["names"]=("Divider-Filter",)
    with pytest.raises(ValueError,match="命名"):
        page_bindings(native_xml(),records,"test.kicad_sch",PLOTS)
