"""Bounded, offline GLB triangle reader for BoardPhase's own native exports.

Only self-contained, indexed triangle meshes with simple material colors are supported. Unsupported
features are rejected rather than dropping geometry; the native PNG/external
GLB export remains available. This is a visual preview, not a measurement tool.
"""
from __future__ import annotations
from pathlib import Path
import hashlib
import json
import math
import struct
import sys

MAX_BYTES=32*1024*1024
MAX_TRIANGLES=40000
MAX_VERTICES=180000
IDENTITY=(1.,0.,0.,0.,0.,1.,0.,0.,0.,0.,1.,0.,0.,0.,0.,1.)


def _matrix(a,b):
    return tuple(sum(a[k*4+r]*b[c*4+k] for k in range(4)) for c in range(4) for r in range(4))


def _point(m,p):
    return tuple(sum(m[k*4+r]*p[k] for k in range(3))+m[12+r] for r in range(3))


def _vec(value,n):
    if len(value)!=n or any(type(v) not in (int,float) or not math.isfinite(v) for v in value):
        raise ValueError("无效三维坐标")
    return tuple(float(v) for v in value)


def _transform(node):
    if "matrix" in node:
        if any(k in node for k in ("translation","rotation","scale")):
            raise ValueError("重复节点变换")
        m=_vec(node["matrix"],16)
        if (m[3],m[7],m[11],m[15])!=(0.,0.,0.,1.):
            raise ValueError("不支持非仿射节点")
        return m
    x,y,z,w=_vec(node.get("rotation",[0,0,0,1]),4)
    if abs(x*x+y*y+z*z+w*w-1)>1e-5:
        raise ValueError("无效旋转")
    sx,sy,sz=_vec(node.get("scale",[1,1,1]),3)
    tx,ty,tz=_vec(node.get("translation",[0,0,0]),3)
    return (sx*(1-2*(y*y+z*z)),sx*2*(x*y+z*w),sx*2*(x*z-y*w),0.,
            sy*2*(x*y-z*w),sy*(1-2*(x*x+z*z)),sy*2*(y*z+x*w),0.,
            sz*2*(x*z+y*w),sz*2*(y*z-x*w),sz*(1-2*(x*x+y*y)),0.,
            tx,ty,tz,1.)


def triangles(path:Path, expected_sha:str, *, references=None, rust_geometry=False):
    backend = None
    if rust_geometry:
        try:
            import bp_geometry
            if bp_geometry.API_VERSION == 1:
                backend = bp_geometry
        except (ImportError, AttributeError, OSError):
            pass
    path=Path(path)
    if path.is_symlink() or not path.is_file() or not 0<path.stat().st_size<=MAX_BYTES:
        raise ValueError("内置旋转预览仅支持较小的已校验 GLB")
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=expected_sha:
        raise ValueError("GLB 文件已变化，请重新生成")
    try:
        magic,version,total=struct.unpack_from("<4sII",data)
        size,kind=struct.unpack_from("<I4s",data,12)
        if magic!=b"glTF" or version!=2 or total!=len(data) or kind!=b"JSON" or size>8*1024*1024:
            raise ValueError("GLB 结构不支持")
        model=json.loads(data[20:20+size])
        n,kind=struct.unpack_from("<I4s",data,20+size)
        start=28+size
        if kind!=b"BIN\0" or start+n!=len(data):
            raise ValueError("GLB 二进制块无效")
        buffers=model["buffers"]
        if (model.get("asset",{}).get("version")!="2.0" or len(buffers)!=1
            or "uri" in buffers[0] or not 0<buffers[0]["byteLength"]<=n
            or model.get("extensionsUsed") or model.get("extensionsRequired")
            or any(model.get(k) for k in ("images","textures","animations","skins"))):
            raise ValueError("内置预览不支持扩展、外部资源或纹理")
        views=model["bufferViews"]; accessors=model["accessors"]
        def accessor(index,typ):
            if type(index) is not int or not 0<=index<len(accessors):
                raise ValueError("访问器无效")
            a=accessors[index]
            if a.get("type")!=typ or a.get("sparse") or a.get("normalized"):
                raise ValueError("访问器类型不支持")
            component=a["componentType"]
            fmt="<3f" if typ=="VEC3" and component==5126 else (
                {5121:"<B",5123:"<H",5125:"<I"}.get(component) if typ=="SCALAR" else None)
            if fmt is None:
                raise ValueError("访问器格式不支持")
            width=struct.calcsize(fmt); count=a["count"]
            if type(count) is not int or not 0<count<=MAX_VERTICES:
                raise ValueError("网格大小超限")
            view_id=a["bufferView"]
            if type(view_id) is not int or not 0<=view_id<len(views):
                raise ValueError("缓冲视图无效")
            v=views[view_id]; off=v.get("byteOffset",0); local=a.get("byteOffset",0); stride=v.get("byteStride",width)
            if (v["buffer"]!=0 or any(type(x) is not int for x in (off,local,stride,v["byteLength"]))
                or min(off,local)<0 or stride<width or off+v["byteLength"]>buffers[0]["byteLength"]
                or local+(count-1)*stride+width>v["byteLength"]):
                raise ValueError("缓冲边界无效")
            return start+off+local, stride, count, width

        def decode(layout, matrix=None):
            offset, stride, count, width = layout
            if backend is not None:
                try:
                    if matrix is not None:
                        return backend.vertices(data, offset, stride, count, matrix, sys.version_info >= (3,12))
                    return backend.indices(data, offset, stride, count, width)
                except (ValueError, TypeError, OverflowError, RuntimeError, AttributeError):
                    pass
            fmt = "<3f" if matrix is not None else {1:"<B", 2:"<H", 4:"<I"}[width]
            vals=[struct.unpack_from(fmt,data,offset+i*stride) for i in range(count)]
            return [_vec(_point(matrix,p),3) for p in vals] if matrix is not None else [x[0] for x in vals]

        nodes=model["nodes"];meshes=model["meshes"];materials=model.get("materials",[])
        scene_id=model.get("scene",0);scenes=model["scenes"]
        if type(scene_id) is not int or not 0<=scene_id<len(scenes) or len(nodes)>20000:
            raise ValueError("场景无效或过大")
        # A name is accepted only once in the actual GLB node list, and only
        # when explicitly nominated by the verified native receipt.
        names=set(references or ())
        counts={name:sum(node.get("name")==name for node in nodes) for name in names}
        unique={name for name,count in counts.items() if count==1}
        pending=[(i,IDENTITY,(),None) for i in scenes[scene_id]["nodes"]]
        out=[]; visited=set();vertex_count=0
        while pending:
            i,parent,ancestors,owner=pending.pop()
            if type(i) is not int or not 0<=i<len(nodes) or i in visited or i in ancestors or len(ancestors)>64:
                raise ValueError("重复、循环或无效节点")
            visited.add(i)
            node=nodes[i]
            local = _transform(node)
            if backend is None:
                matrix = _matrix(parent, local)
            else:
                try:
                    matrix = backend.compose(parent, local, sys.version_info >= (3, 12))
                    if len(matrix) != 16 or not all(map(math.isfinite, matrix)):
                        raise ValueError("invalid native transform")
                except (ValueError, TypeError, OverflowError, RuntimeError, AttributeError):
                    matrix = _matrix(parent, local)
            named=node.get("name")
            if named in unique:
                if owner is not None and owner!=named:
                    raise ValueError("具名组件层级冲突")
                owner=named
            pending.extend((child,matrix,(*ancestors,i),owner) for child in node.get("children",[]))
            if "mesh" not in node: continue
            m=node["mesh"]
            if type(m) is not int or not 0<=m<len(meshes) or node.get("skin") is not None:
                raise ValueError("网格节点无效")
            for primitive in meshes[m]["primitives"]:
                if (primitive.get("mode",4)!=4 or "indices" not in primitive or primitive.get("targets")
                    or primitive.get("extensions") or set(primitive["attributes"])-{"POSITION","NORMAL"}):
                    raise ValueError("仅支持普通索引三角网格")
                pos_layout = accessor(primitive["attributes"]["POSITION"], "VEC3")
                idx_layout = accessor(primitive["indices"], "SCALAR")
                vertex_count += pos_layout[2]
                count = idx_layout[2]
                if vertex_count > MAX_VERTICES or count % 3 or len(out) + count // 3 > MAX_TRIANGLES:
                    raise ValueError("网格超限或索引无效")
                faces = None
                if backend is not None:
                    try:
                        batch = backend.mesh_batch(data, pos_layout, idx_layout, matrix, sys.version_info >= (3,12))
                        if len(batch) == count // 3:
                            faces = batch
                    except (ValueError, TypeError, OverflowError, RuntimeError, AttributeError):
                        pass
                if faces is None:
                    positions = decode(pos_layout, matrix)
                    indices = decode(idx_layout)
                    if max(indices) >= len(positions):
                        raise ValueError("网格超限或索引无效")
                mat=primitive.get("material")
                if mat is not None and (type(mat) is not int or not 0<=mat<len(materials)):
                    raise ValueError("材质索引无效")
                material=materials[mat] if mat is not None else {}
                pbr=material.get("pbrMetallicRoughness",{})
                if any("texture" in key.lower() for key in (*pbr,*material)):
                    raise ValueError("内置预览不支持纹理")
                rgba=_vec(pbr.get("baseColorFactor",[.6,.7,.7,1]),4)
                mode=material.get("alphaMode","OPAQUE")
                if mode not in {"OPAQUE","BLEND"} or any(not 0<=x<=1 for x in rgba):
                    raise ValueError("透明或无效材质不支持")
                color=(*[round(255*c**(1/2.2)) for c in rgba[:3]],round(255*rgba[3]) if mode=="BLEND" else 255)
                if faces is None:
                    faces = (tuple(positions[u] for u in indices[k:k+3]) for k in range(0,len(indices),3))
                for face in faces:
                    out.append((face,color,owner) if references is not None else (face,color))
        if not out:
            raise ValueError("GLB 不含有效三角形")
        return out
    except (KeyError,IndexError,TypeError,OverflowError,struct.error,UnicodeError) as exc:
        raise ValueError("GLB 网格结构无效") from exc
