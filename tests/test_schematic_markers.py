import pytest

from boardphase.schematic_markers import reference_markers

TEXT=b'<text x="63.5" y="70.485" textLength="2.68" font-size="1.69" text-anchor="middle" opacity="0" stroke-opacity="0">R1</text>'
SVG=b'<svg xmlns="http://www.w3.org/2000/svg" width="297mm" height="210mm" viewBox="0 0 297 210"><g>'+TEXT+b'</g></svg>'
SYM={"reference":"R1","reference_at_mm":[63.5,69.85],"symbol_uuid":"abc"}


def test_native_label_anchor_after_identity():
    rows=reference_markers(SVG,[SYM])
    assert len(rows)==1 and rows[0]["symbol_uuid"]=="abc"
    x,y,w,h=rows[0]["box_mm"]
    assert x<63.5<x+w and y<69.85<y+h


@pytest.mark.parametrize("svg",[
    SVG.replace(b"63.5",b"73.5"),
    SVG.replace(b"70.485",b"78"),
    SVG.replace(TEXT,TEXT+TEXT),
    SVG.replace(b"<g>",b'<g transform="translate(0 1)">'),
    SVG.replace(b"297mm",b"297px"),
    SVG.replace(b'text-anchor="middle"',b'text-anchor="start"'),
])
def test_unknown_coordinate_does_not_mark(svg):
    assert reference_markers(svg,[SYM])==[]


def test_reference_identity_without_source_anchor_is_page_only():
    assert reference_markers(SVG,[{**SYM,"reference_at_mm":None}])==[]
