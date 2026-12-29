"""Regression checks for the packaged and Windows branding assets."""
from pathlib import Path
import struct
import tomllib

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "assets" / "brand"
APP_ICON = ROOT / "boardphase" / "assets" / "project-icon.png"


def png_info(path):
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert data[12:16] == b"IHDR"
    return struct.unpack(">IIBB", data[16:26])


def test_transparent_icons_and_social_previews():
    assert png_info(BRAND / "project-icon.png") == (1254, 1254, 8, 6)
    assert png_info(APP_ICON) == (256, 256, 8, 6)
    for name in ("social-preview.png", "social-preview-zh.png"):
        width, height, *_ = png_info(BRAND / name)
        assert width >= 1200
        assert width == height * 2


def test_windows_icon_has_all_sizes():
    data = (BRAND / "project-icon.ico").read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind, count) == (0, 1, 7)
    sizes = set()
    for i in range(count):
        width, height, _, _, _, _, size, offset = struct.unpack_from(
            "<BBBBHHII", data, 6 + 16 * i
        )
        width, height = width or 256, height or 256
        assert width == height
        assert size > 0 and offset >= 6 + 16 * count
        assert offset + size <= len(data)
        sizes.add(width)
    assert sizes == {16, 24, 32, 48, 64, 128, 256}


def test_package_and_installer_use_brand_assets():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "assets/project-icon.png" in config["tool"]["setuptools"]["package-data"]["boardphase"]
    build = (ROOT / "packaging/windows/build.ps1").read_text(encoding="utf-8")
    assert '--icon "assets/brand/project-icon.ico"' in build
    assert '--add-data "boardphase/assets/project-icon.png:boardphase/assets"' in build
    installer = (ROOT / "packaging/windows/boardphase.iss").read_text(encoding="utf-8")
    assert r"SetupIconFile=..\..\assets\brand\project-icon.ico" in installer
    assert installer.count(r'IconFilename: "{app}\BoardPhase.exe"') == 2
