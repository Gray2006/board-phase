"""Conservative native SVG reference-label localization, after UUID path association."""
import math
import re
import xml.etree.ElementTree as ET

from .schematic_preview import sanitize_svg, SVG_NS


def reference_markers(svg_bytes,symbols):
    root=ET.fromstring(sanitize_svg(svg_bytes))
    try:
        box=list(map(float,root.attrib["viewBox"].split()))
        dims=[float(re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)mm",root.attrib[k]).group(1))
              for k in ("width","height")]
    except (KeyError,AttributeError,ValueError):
        return []
    # Only explicit millimeter viewports mapping native source mm 1:1.
    if box[:2]!=[0.,0.] or any(abs(a-b)>.001 for a,b in zip(dims,box[2:])):
        return []
    parents={child:node for node in root.iter() for child in node}
    tags=list(root.iter(SVG_NS+"text"))
    result=[]
    for sym in symbols:
        ref=sym.get("reference")
        pos=sym.get("reference_at_mm")
        if not ref or not pos:
            continue
        hits=[n for n in tags if not list(n) and (n.text or "").strip()==ref]
        if len(hits)!=1:
            continue
        n=hits[0]
        # KiCad exports non-visible native text as a companion to its plotted
        # vector strokes. We only use this verified label anchor, not pin geometry.
        if n.get("text-anchor")!="middle" or n.get("opacity")!="0" or n.get("stroke-opacity")!="0":
            continue
        cur=n
        safe=True
        while cur is not root:
            if any(k in cur.attrib for k in ("transform","rotate","dx","dy")):
                safe=False;break
            cur=parents.get(cur)
            if cur is None:
                safe=False;break
        if not safe:
            continue
        try:
            x,y,w,h=[float(n.attrib[k]) for k in ("x","y","textLength","font-size")]
        except (KeyError,ValueError):
            continue
        if not all(map(math.isfinite,(x,y,w,h))) or not 0<w<=100 or not .1<=h<=10:
            continue
        # Baseline is offset below the source property anchor. A reference
        # match with a different x or implausible baseline is not accepted.
        if abs(x-pos[0])>.02 or not -.02<=y-pos[1]<=h+.02:
            continue
        if not (0<=x<=box[2] and 0<=y<=box[3]):
            continue
        pad=max(.35,h*.26)
        result.append({"reference":ref,"symbol_uuid":sym["symbol_uuid"],
                       "box_mm":[x-w/2-pad,y-h-pad,w+2*pad,h+2*pad]})
    return result
