"""Run after cargo install --path native/raster --root "$VIRTUAL_ENV" --locked."""

import subprocess
import time
from unittest.mock import patch

import numpy as np
import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication
from boardphase import mesh_panel, rust_view


def data(n):
    rng = np.random.default_rng(42)
    xyz = rng.uniform(-0.6, 0.6, (n, 1, 3)) + rng.uniform(-0.02, 0.02, (n, 3, 3))
    colors = rng.integers(0, 256, (n, 4), dtype=np.uint8)
    colors[::2, 3] = 255
    return xyz, colors, 320, 240, 20.0, 55.0, 1.0


@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError(),
        subprocess.TimeoutExpired("bp-raster", 3),
        RuntimeError("bad frame"),
    ],
)
def test_failed_worker_is_local_to_one_panel(error):
    args = data(1706)
    expected = mesh_panel.rasterize(*args)
    render = rust_view.optional(mesh_panel.rasterize)
    with patch.object(rust_view, "native", side_effect=error) as call:
        for _ in range(2):
            np.testing.assert_array_equal(render(*args), expected)
        assert call.call_count == 1
        rust_view.optional(mesh_panel.rasterize)(*args)
        assert call.call_count == 2


def test_small_and_unsupported_do_not_disable_worker():
    render = rust_view.optional(mesh_panel.rasterize)
    small = data(4)
    large = data(1706)
    unsupported = (large[0].astype("f4"), *large[1:])
    marker = object()
    with patch.object(rust_view, "native", side_effect=[ValueError(), marker]) as call:
        for args in (small, unsupported):
            np.testing.assert_array_equal(render(*args), mesh_panel.rasterize(*args))
        assert render(*large) is marker
        assert call.call_count == 2


@pytest.mark.skipif(
    not rust_view.BINARY.is_file(), reason="install optional worker first"
)
def test_installed_window(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    from boardphase.desktop import Window

    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("BOARDPHASE_DISABLE_NATIVE", "1")
    plain = mesh_panel.MeshPanel()
    assert plain._renderer is None
    monkeypatch.delenv("BOARDPHASE_DISABLE_NATIVE")
    window = Window(tmp_path)
    assert window.mesh_panel._renderer is not None
    assert not window._rust_geometry
    panel = window.mesh_panel
    window.show()
    try:
        faces, colors, *_ = data(1706)
        with patch.object(rust_view, "native", wraps=rust_view.native) as call:
            panel.set_faces(list(zip(faces, colors, strict=True)))
            for angle in (20.0, 75.0, 119.0):
                panel.yaw = angle
                panel._request_frame()
                deadline = time.monotonic() + 12
                while panel._display_generation != panel._generation:
                    app.processEvents()
                    time.sleep(0.002)
                    assert time.monotonic() < deadline and panel._error is None
                frame = panel._frame
                expected = mesh_panel.rasterize(
                    panel.geometry,
                    panel.colors,
                    frame.width(),
                    frame.height(),
                    angle,
                    panel.pitch,
                    panel.zoom,
                )
                assert bytes(frame.bits()) == expected.tobytes()
            assert call.call_count >= 3 and "Python fallback" not in caplog.text
    finally:
        panel.shutdown()
        window.close()
        plain.close()
        app.processEvents()
