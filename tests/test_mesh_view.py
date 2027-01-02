import hashlib,json,struct

import pytest

from boardphase.mesh_view import triangles


def glb(tmp_path,mutate=lambda model:None):
    bin_data=struct.pack("<9f3H2x",0,0,0,1,0,0,0,0,1,0,1,2)
    model={"asset":{"version":"2.0"},"scenes":[{"nodes":[0]}],"nodes":[
        {"translation":[2,0,0],"children":[1]},{"mesh":0,"translation":[0,3,0]}],
        "meshes":[{"primitives":[{"attributes":{"POSITION":0},"indices":1,"material":0}]}],
        "materials":[{"pbrMetallicRoughness":{"baseColorFactor":[1,0,0,1]}}],
        "buffers":[{"byteLength":len(bin_data)}],
        "bufferViews":[{"buffer":0,"byteOffset":0,"byteLength":36},{"buffer":0,"byteOffset":36,"byteLength":6}],
        "accessors":[{"bufferView":0,"componentType":5126,"count":3,"type":"VEC3"},
                     {"bufferView":1,"componentType":5123,"count":3,"type":"SCALAR"}]}
    mutate(model)
    j=json.dumps(model,separators=(",",":")).encode(); j+=b" "*(-len(j)%4)
    data=struct.pack("<4sII",b"glTF",2,28+len(j)+len(bin_data))+struct.pack("<I4s",len(j),b"JSON")+j+struct.pack("<I4s",len(bin_data),b"BIN\0")+bin_data
    path=tmp_path/"mesh.glb";path.write_bytes(data)
    return path,hashlib.sha256(data).hexdigest()


def test_mesh_preserves_scene_transforms(tmp_path):
    p,sha=glb(tmp_path)
    assert triangles(p,sha)==[(((2.,3.,0.),(3.,3.,0.),(2.,3.,1.)),(255,0,0,255))]
    with pytest.raises(ValueError,match="变化"):
        triangles(p,"0"*64)


@pytest.mark.parametrize("mutate",[
    lambda m:m["buffers"][0].update(uri="https://example.com/fake.bin"),
    lambda m:m["nodes"][1].update(children=[0]),
    lambda m:m["accessors"][1].update(count=999999),
    lambda m:m["bufferViews"][1].update(byteLength=2),
    lambda m:m["meshes"][0]["primitives"][0].update(mode=1),
    lambda m:m.update(extensionsRequired=["unsupported"]),
])
def test_unsupported_or_invalid_mesh_fails_closed(tmp_path,mutate):
    p,sha=glb(tmp_path,mutate)
    with pytest.raises(ValueError):
        triangles(p,sha)


def test_depth_buffer_not_painter_order():
    pytest.importorskip("PySide6")
    import numpy as np
    from boardphase.mesh_panel import rasterize
    faces=np.array([[[-1,-1,0],[1,-1,0],[0,1,0]],
                    [[-.5,-.5,1],[.5,-.5,1],[0,.5,1]]],dtype=float)
    colors=np.array([[0,255,0,255],[255,0,0,255]],dtype=np.uint8)
    a=rasterize(faces,colors,100,100,0,0,1)
    b=rasterize(faces[::-1],colors[::-1],100,100,0,0,1)
    assert np.array_equal(a,b)
    assert a[50,50,0]>0 and a[50,50,1]==0


def test_background_frame_coalesces_and_drops_obsolete_scene(monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    from PySide6.QtWidgets import QApplication
    from boardphase import mesh_panel as mp
    import time,numpy as np
    app=QApplication.instance() or QApplication([])
    calls=[]
    def fake(geometry,colors,width,height,yaw,pitch,zoom):
        calls.append((yaw,width,height))
        time.sleep(.08)
        rgba=np.zeros((height,width,4),np.uint8)
        rgba[:,:,3]=255
        return rgba
    monkeypatch.setattr(mp,"rasterize",fake)
    m=mp.MeshPanel()
    m.resize(600,400);m.show()
    faces=[(((0,0,0),(1,0,0),(0,0,1)),(255,0,0,255))]
    def wait(pred):
        end=time.monotonic()+4
        while not pred() and time.monotonic()<end:
            app.processEvents();time.sleep(.005)
        assert pred()
    try:
        m.set_faces(faces);wait(lambda:bool(calls))
        for yaw in range(40):
            m.yaw=yaw;m._request_frame()
        wait(lambda:m._display_generation==m._generation)
        assert len(calls)==2 and calls[-1][0]==39
        m.yaw=100;m._request_frame();wait(lambda:len(calls)==3)
        m.clear();wait(lambda:m._active is None)
        assert m._frame is None and m._display_generation==-1
    finally:
        m.shutdown();m.close();app.processEvents()


def test_only_unique_receipt_nominated_glb_nodes_are_tagged(tmp_path):
    p,sha=glb(tmp_path,lambda m:m["nodes"][0].update(name="R1"))
    assert triangles(p,sha,references=["R1"])[0][2]=="R1"
    assert triangles(p,sha,references=["R2"])[0][2] is None
    p,sha=glb(tmp_path,lambda m:(m["nodes"][0].update(name="R1"),m["nodes"][1].update(name="R1")))
    assert triangles(p,sha,references=["R1"])[0][2] is None


def test_native_mesh_transform_and_identity(tmp_path, monkeypatch):
    native = pytest.importorskip("bp_geometry")
    p, sha = glb(tmp_path, lambda m:m["nodes"][0].update(name="R1"))
    expected = triangles(p,sha,references=["R1"])
    assert triangles(p,sha,references=["R1"],rust_geometry=True) == expected
    with pytest.raises(ValueError):
        native.indices(b"123",0,4,1,4)
    monkeypatch.setattr(native,"vertices",lambda *args: (_ for _ in ()).throw(RuntimeError()))
    assert triangles(p,sha,references=["R1"],rust_geometry=True) == expected


def test_native_faces_preserve_winding_and_reject_bad_inputs():
    backend = pytest.importorskip("bp_geometry")
    points = [(1., 0., 0.), (0., 1., 0.), (0., 0., 1.)]
    assert backend.faces(points, [0, 2, 1]) == [(points[0], points[2], points[1])]
    for indices in ([], [0, 1], [1, 2, 3]):
        with pytest.raises(ValueError):
            backend.faces(points, indices)


def test_repeated_indices_share_immutable_vertex():
    native = pytest.importorskip("bp_geometry")
    points = [(1., 2., 3.), (0., 0., 0.)]
    first, second = native.faces(points, [0, 1, 0, 1, 0, 1])
    assert first[0] is first[2] is second[1]
    assert type(first[0]) is tuple
    with pytest.raises(ValueError):
        native.faces(points + [(float("nan"), 0., 0.)], [0, 1, 0])


def test_fused_primitive_and_fallback(tmp_path, monkeypatch):
    from unittest.mock import Mock
    native = pytest.importorskip("bp_geometry")
    p, sha = glb(tmp_path)
    expected = triangles(p, sha)
    batch = Mock(wraps=native.mesh_batch)
    monkeypatch.setattr(native, "mesh_batch", batch)
    assert triangles(p, sha, rust_geometry=True) == expected
    batch.assert_called_once()
    batch.side_effect = RuntimeError()
    assert triangles(p, sha, rust_geometry=True) == expected
    data = bytearray(p.read_bytes())
    data[-4:-2] = struct.pack("<H", 3)
    p.write_bytes(data)
    batch.side_effect = None
    with pytest.raises(ValueError):
        triangles(p, hashlib.sha256(data).hexdigest(), rust_geometry=True)


def test_native_node_transform_and_fallback(tmp_path, monkeypatch):
    import sys
    from boardphase.mesh_view import _matrix
    backend = pytest.importorskip("bp_geometry")
    parent = [1e16, 0., 0., 0., 1., 1., 0., 0., -1e16, 0., 1., 0., 1., 0., 0., 1.]
    child = [1., 1., 1., 0., 0., 1., 0., 0., 0., 0., 1., 0., 2., 3., 4., 1.]
    assert tuple(backend.compose(parent, child, sys.version_info >= (3, 12))) == _matrix(parent, child)
    p, sha = glb(tmp_path)
    monkeypatch.setattr(backend, "compose", lambda *_: [float("nan")] * 16)
    assert triangles(p, sha, rust_geometry=True) == triangles(p, sha)
