"""真实调用路径的两个 bug。

这两个都只在**真实调用**时才暴露——测试一直用假 Completion，所以从来没跑到。

1. `client.complete(...)` 不存在，AGH 的客户端是 `__call__` / `chat(messages)`
2. 默认 `Python-urllib` UA 会被 Cloudflare 403（error code 1010），
   看起来像「key 无效」，实际只是 UA 被拦

教训写在文件头，免得以后又用假对象把这两条盖住。
"""

from __future__ import annotations

import json
import urllib.request

import pytest

from boardphase.llm import _ua_transport


# ---------- UA transport ----------

def test_transport_sets_user_agent(monkeypatch):
    """transport 必须带 UA。

    实测 api.commandcode.ai 前面有 Cloudflare，默认 `Python-urllib/3.13` UA
    会被 403（error code 1010）。同一个 key、同一个地址，只把 UA 换成
    `curl/8.0` 就 200。
    """
    captured: dict = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'{"choices": [{"message": {"content": "ok"}}]}'

    def fake_urlopen(request, timeout=None):
        captured["headers"] = dict(request.headers)
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    transport = _ua_transport("boardphase/test")
    result = transport("https://example.com/x", {"Content-Type": "application/json"}, {"a": 1})

    # header 名在 urllib 里被规范化成 User-agent
    lowered = {k.lower(): v for k, v in captured["headers"].items()}
    assert lowered.get("user-agent") == "boardphase/test"
    assert result["choices"][0]["message"]["content"] == "ok"


def test_transport_keeps_caller_headers(monkeypatch):
    """调用方给的 UA 优先，不许被覆盖。"""
    captured: dict = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"{}"

    def fake_urlopen(request, timeout=None):
        captured["headers"] = dict(request.headers)
        return FakeResponse()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    _ua_transport("boardphase/test")(
        "https://example.com",
        {"User-Agent": "自定义/1.0", "Content-Type": "application/json"},
        {},
    )
    lowered = {k.lower(): v for k, v in captured["headers"].items()}
    assert lowered["user-agent"] == "自定义/1.0"


def test_transport_returns_parsed_dict(monkeypatch):
    """必须返回解析好的 dict，不是 response 对象。

    AGH 的 `OpenAIChat.chat` 直接拿返回值取 `data["choices"]`，
    返回 response 会 TypeError: 'HTTPResponse' object is not subscriptable。
    """
    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({"usage": {"total_tokens": 5}}).encode()

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: FakeResponse())
    result = _ua_transport()("https://example.com", {}, {})
    assert isinstance(result, dict)
    assert result["usage"]["total_tokens"] == 5


def test_transport_sends_json_body(monkeypatch):
    """请求体必须是 JSON 字节串，不是 dict。"""
    captured: dict = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"{}"

    def fake_urlopen(request, timeout=None):
        captured["data"] = request.data
        return FakeResponse()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    _ua_transport()("https://example.com", {}, {"model": "x", "messages": []})
    assert json.loads(captured["data"].decode())["model"] == "x"
