"""User-initiated checks for stable BoardPhase releases."""
import json
import re
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from . import __version__

RELEASES = "https://github.com/Gray2006/board-phase/releases"
API = "https://api.github.com/repos/Gray2006/board-phase/releases/latest"


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r"v?[0-9]{1,9}(?:\.[0-9]{1,9}){2}", value):
        raise ValueError("无法识别正式版版本号")
    return tuple(map(int, value.removeprefix("v").split(".")))


def check_update():
    request = Request(API, headers={"Accept": "application/vnd.github+json",
                                    "User-Agent": "BoardPhase-UpdateCheck"})
    try:
        with urlopen(request, timeout=8) as response:
            data = json.loads(response.read(1024 * 1024))
        if not isinstance(data, dict) or data.get("draft") is not False or data.get("prerelease") is not False:
            raise ValueError
        tag = data.get("tag_name")
        newer = version(tag) > version(__version__)
        return tag, newer
    except HTTPError as exc:
        if exc.code in (403, 429):
            raise RuntimeError("GitHub 限制了本次请求，请稍后重试。") from exc
        raise RuntimeError(f"GitHub 请求失败（HTTP {exc.code}），请稍后重试。") from exc
    except (OSError, HTTPException) as exc:
        raise RuntimeError("无法连接 GitHub，请检查网络后重试。") from exc
    except ValueError as exc:
        raise RuntimeError("无法确认最新正式版，请在发布页核对。") from exc
