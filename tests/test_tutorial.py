from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import pytest

from boardphase import tutorial as tour


def test_download_cache_and_integrity(tmp_path, monkeypatch):
    root = tmp_path / "reviews"
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr(tour.PREFIX + tour.PROJECT, b"board")
        archive.writestr(tour.PREFIX + "../../outside", b"no")
    monkeypatch.setattr(tour, "FILES", {tour.PROJECT: sha256(b"board").hexdigest()})
    calls = []

    def fetch(url, timeout):
        calls.append(url)
        return BytesIO(data.getvalue())

    monkeypatch.setattr(tour, "urlopen", fetch)
    path = tour.prepare(root)
    assert path.read_bytes() == b"board"
    assert not list(tmp_path.rglob("outside"))
    assert tour.prepare(root) == path
    path.write_bytes(b"edited")
    with pytest.raises(ValueError, match="缓存已变化"):
        tour.prepare(root)
    assert path.read_bytes() == b"edited"
    assert calls == [tour.ARCHIVE]


def test_reject_incomplete_download(tmp_path, monkeypatch):
    root = tmp_path / "reviews"
    monkeypatch.setattr(tour, "urlopen", lambda *a, **k: BytesIO(b"bad"))
    with pytest.raises(ValueError, match="无法获取"):
        tour.prepare(root)
    assert not tour.cached(root).parent.exists()
