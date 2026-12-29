import io
import json
from urllib.error import HTTPError

import pytest

from boardphase import updates


def mock_release(monkeypatch, tag, **extra):
    payload = dict(draft=False, prerelease=False, tag_name=tag)
    payload.update(extra)

    def fetch(request, timeout):
        assert request.full_url == updates.API
        assert timeout == 8
        return io.BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(updates, "urlopen", fetch)
    monkeypatch.setattr(updates, "__version__", "2.9.0")


@pytest.mark.parametrize("tag,newer", [("v2.10.0", True), ("v2.9.0", False), ("v2.8.9", False)])
def test_stable(monkeypatch, tag, newer):
    mock_release(monkeypatch, tag)
    assert updates.check_update() == (tag, newer)


@pytest.mark.parametrize("tag,extra", [
    ("v3.0.0", {"draft": True}), ("v3.0.0", {"prerelease": True}),
    ("v3.0.0-rc1", {}), ("v3.0.0/../../", {}), (None, {}),
])
def test_untrusted_release(monkeypatch, tag, extra):
    mock_release(monkeypatch, tag, **extra)
    with pytest.raises(RuntimeError, match="无法确认"):
        updates.check_update()


@pytest.mark.parametrize("error,message", [
    (TimeoutError(), "检查网络"),
    (HTTPError(updates.API, 429, "", {}, None), "限制"),
])
def test_unavailable(monkeypatch, error, message):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(updates, "urlopen", fail)
    with pytest.raises(RuntimeError, match=message):
        updates.check_update()
