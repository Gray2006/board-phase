"""引擎通道：由板相自己开编辑器、切画布、取数据。

为什么要有这一层
----------------
之前取 DRC 与网表的流程是「人手工拼三条命令」：

    lceda-pro open --path x.eprj3 --headless true   → 抄下 sessionId
    lceda-pro invoke --session <id> --code-file scripts/collect_drc.js > drc.json
    lceda-pro invoke --session <id> --code-file scripts/collect_netlist.js > netlist.json

三步里有三个手工环节会出错：抄错 session id、路径给成目录、PowerShell 抓不到
stdout 导致存成空文件（这个真踩过，存进去的不是 IPCB_DrcResult 本体，而是空串，
`bs drc` 读出来是「未检查、零违规」——看起来像没问题）。

这一层把这些收进代码：自己开会话、自己找会话、自己把返回原样落盘。

两个硬约束（实测）
------------------
1. **PowerShell 拿不到 stdout**。官方帮助原话：「Do not use `$x = & lceda-pro ...`
   → empty」。所以一律用 `Start-Process -RedirectStandardOutput` 或经 `cmd /c`，
   拿到的才是真数据。
2. **`invoke --code-file` 的内容是函数体**，不是完整脚本。写 `function run(){}`
   会返回 null。脚本里直接写语句 + `return`。

会话复用
--------
每次采集都重开编辑器要十几秒。这里先 `session list` 找同一个工程的活会话，
找到就复用；找不到才 `open`。用完不关——关掉会让人正在看的窗口消失。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .report import read_json


class EngineError(RuntimeError):
    """编辑器调用失败。"""


# 编辑器可执行文件的常见位置。只在 PATH 里找不到时才用，不硬依赖。
_CANDIDATES = (
    r"G:\嘉立创\lceda-pro\lceda-pro.exe",
    r"C:\Program Files\JLCEDA\lceda-pro\lceda-pro.exe",
    r"C:\Program Files (x86)\JLCEDA\lceda-pro\lceda-pro.exe",
)


def find_engine(explicit: str | None = None) -> str:
    """找编辑器可执行文件。

    显式给了就用它（不存在直接报错，不悄悄换一个）；否则依次看 PATH、
    `LCEDA_PRO` 环境变量、常见安装位置。
    """
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise EngineError(f"指定的编辑器不存在：{path}")
        return str(path)

    if os.environ.get("LCEDA_PRO"):
        candidate = Path(os.environ["LCEDA_PRO"])
        if candidate.is_file():
            return str(candidate)

    found = shutil.which("lceda-pro") or shutil.which("lceda-pro.exe")
    if found:
        return found

    for raw in _CANDIDATES:
        if Path(raw).is_file():
            return raw

    raise EngineError(
        "找不到 lceda-pro 可执行文件。用 --engine 指定路径，或设置 LCEDA_PRO 环境变量"
    )


_READY_PROBE = """\
const out = { ready: false };
try { out.ready = await eda.dmt_Project.waitForReady(); } catch (e) { out.error = String((e && e.message) || e); }
return out;
"""


def _write_probe(directory: Path) -> Path:
    """写一个探针脚本，用来等工程加载完。

    单独一个文件而不是塞进采集脚本里，是因为就绪检查要在**采集之前**做：
    画布没加载完时，`getAllSchematicPagesInfo` 返回 null，采集脚本会报
    `NO_SCH`——看起来像「这个工程没有原理图」，其实是还没加载完。
    """
    path = directory / "_probe_ready.js"
    path.write_text(_READY_PROBE, encoding="utf-8")
    return path


@dataclass
class Engine:
    """一个编辑器 CLI 的调用入口。"""

    exe: str

    @classmethod
    def connect(cls, explicit: str | None = None) -> "Engine":
        return cls(exe=find_engine(explicit))

    # ---- 底层调用 ----

    def run(self, *args: str, timeout: float = 120.0) -> dict[str, Any]:
        """跑一条 CLI 命令，解析它的 JSON 输出。

        **直接列表调用，不经 shell。** 官方帮助说 PowerShell 拿不到 stdout，
        那是 PowerShell 的重定向行为，不是这个程序的限制——实测 Python 的
        `subprocess.run([exe, ...], capture_output=True)` 能正常拿到。

        绕 shell 有三个好处：
        - 中文路径不会被 cmd 的代码页搞坏（实测经 cmd 会把「嘉立创」变成乱码）
        - 不用拼引号，参数里的空格与引号不用转义
        - 子进程退出码能直接看到

        返回的必须是一个 JSON 对象。不是 JSON 就报错并把原样输出带上——那说明
        命令本身没跑对，编不出结果。
        """
        command = [self.exe, *args]

        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                timeout=timeout,
                text=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise EngineError(
                f"编辑器 {timeout:.0f} 秒没返回（命令：{' '.join(args[:3])}）"
            ) from exc

        raw = completed.stdout or completed.stderr or b""
        text = raw.decode("utf-8", errors="replace").strip()

        if not text:
            raise EngineError(f"编辑器没有输出（命令：{' '.join(args[:3])}）")

        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            head = text[:300].replace("\n", " ")
            raise EngineError(f"编辑器输出不是 JSON：{exc}；开头是 {head!r}") from exc

        if not isinstance(payload, dict):
            raise EngineError(f"编辑器输出顶层不是对象：{type(payload).__name__}")

        return payload

    # ---- 会话 ----

    def sessions(self) -> list[dict[str, Any]]:
        payload = self.run("session", "list", timeout=30)
        value = payload.get("value")
        return value if isinstance(value, list) else []

    def session_for(self, project: Path) -> str | None:
        """找某个工程的活会话。同一个工程已有窗口就复用，不再开一个。"""
        wanted = str(project.resolve()).lower()
        for item in self.sessions():
            path = str(item.get("path", "") or "").lower()
            if path and path == wanted and item.get("status") == "alive":
                return str(item.get("sessionId") or "") or None
        return None

    def open_project(self, project: Path, *, headless: bool = True) -> str:
        """打开工程，返回会话 id。已有会话就复用。"""
        project = Path(project).resolve()
        existing = self.session_for(project)
        if existing:
            return existing

        payload = self.run(
            "open", "--path", str(project), "--headless", "true" if headless else "false",
            timeout=180,
        )
        if not payload.get("ok"):
            detail = payload.get("error") or payload.get("logs") or "未知原因"
            raise EngineError(f"打开工程失败：{detail}")

        value = payload.get("value") or {}
        session_id = str(value.get("sessionId") or "")
        if not session_id:
            raise EngineError(f"打开工程后没拿到会话 id：{payload}")
        return session_id

    # ---- 执行 ----

    def invoke_script(self, session_id: str, script: Path, timeout: float = 180.0) -> dict[str, Any]:
        """在编辑器命令空间里跑一个脚本文件。

        脚本内容必须是**函数体**（直接写语句 + return），不是完整脚本。
        `invoke` 返回 `{"ok":..., "value":...}`；`ok:true` 只表示代码跑完了，
        不代表业务成功——业务失败要看 `value.ok`，那由脚本自己写。
        """
        if not script.is_file():
            raise EngineError(f"采集脚本不存在：{script}")

        payload = self.run(
            "invoke", "--session", session_id, "--code-file", str(script),
            timeout=timeout,
        )
        if not payload.get("ok"):
            detail = payload.get("error") or payload.get("logs") or "未知原因"
            raise EngineError(f"脚本执行失败：{detail}")
        return payload

    def wait_ready(self, session_id: str, *, timeout: float = 60.0) -> bool:
        """等工程加载完。

        实测：`open` 返回的会话可以立刻 `invoke`，但那时工程还没加载，
        所有 `dmt_*` 查询都返回 null。约 1 秒后才就绪。

        之前手工操作时没踩到这个坑——人敲命令的间隔刚好跨过了加载期。
        自动化之后它变成必踩的坑，而且症状极难查：采集脚本报 `NO_SCH`，
        看起来像「这个工程没有原理图」。
        """
        import time

        probe_dir = Path(tempfile.mkdtemp(prefix="boardphase-probe-"))
        probe = _write_probe(probe_dir)
        deadline = time.monotonic() + timeout

        try:
            while time.monotonic() < deadline:
                try:
                    payload = self.invoke_script(session_id, probe, timeout=30)
                except EngineError:
                    # 会话刚建时可能还没接上命令空间，重试比立刻失败好
                    time.sleep(0.3)
                    continue

                value = payload.get("value")
                if isinstance(value, dict) and value.get("ready") is True:
                    return True
                time.sleep(0.3)
        finally:
            shutil.rmtree(probe_dir, ignore_errors=True)

        raise EngineError(
            f"工程 {timeout:.0f} 秒内没加载完。可能工程很大，或编辑器界面卡住了"
        )


# ---- 采集编排 ----


@dataclass
class CollectResult:
    """一次采集的结果。"""

    kind: str
    """drc / sch_drc / netlist。"""
    ok: bool
    path: str = ""
    detail: str = ""
    session_id: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "ok": self.ok,
            "path": self.path,
            "detail": self.detail,
            "session_id": self.session_id,
        }


# 采集脚本与目标文件名的对应。键是 `bs collect --what` 接受的值。
SCRIPTS: dict[str, str] = {
    "drc": "collect_drc.js",
    "sch_drc": "collect_sch_drc.js",
    "netlist": "collect_netlist.js",
    "stackup": "collect_stackup.js",
}

OUTPUT_NAMES: dict[str, str] = {
    "drc": "pcb-drc.json",
    "sch_drc": "sch-drc.json",
    "netlist": "netlist.json",
    "stackup": "stackup.json",
}


def script_dir() -> Path:
    """采集脚本目录。装在包里时脚本在仓库根的 scripts/，开发时也是。"""
    here = Path(__file__).resolve().parent
    for candidate in (here.parent / "scripts", here / "scripts"):
        if candidate.is_dir():
            return candidate
    raise EngineError("找不到 scripts/ 目录（采集脚本应该在仓库根的 scripts/ 下）")


def collect(
    project: Path,
    out_dir: Path,
    *,
    what: list[str] | None = None,
    engine: str | None = None,
    headless: bool = True,
) -> list[CollectResult]:
    """把工程的数据取到 `out_dir`。

    **原样落盘**是这一层的核心约定：编辑器返回什么就存什么，一个字段都不改。
    上一版手工用 PowerShell 存盘时存进了空串，`bs drc` 把空串当成「未检查、
    零违规」——那份错误的结论差点被当成真的。这里落盘后立刻回读校验，
    读不出来就报失败，不留下一个看起来正常的空文件。
    """
    cli = Engine.connect(engine)
    project = _manifest_of(project)
    out_dir.mkdir(parents=True, exist_ok=True)

    wanted = what or list(SCRIPTS)
    unknown = [w for w in wanted if w not in SCRIPTS]
    if unknown:
        raise EngineError(f"不认识的采集类型：{unknown}；可选 {sorted(SCRIPTS)}")

    session_id = cli.open_project(project, headless=headless)
    # 必须等工程加载完再采集：画布没就绪时 `getAllSchematicPagesInfo` 返回 null，
    # 采集脚本会报 NO_SCH，看起来像「这个工程没有原理图」
    cli.wait_ready(session_id)
    results: list[CollectResult] = []

    for kind in wanted:
        script = script_dir() / SCRIPTS[kind]
        target = out_dir / OUTPUT_NAMES[kind]
        try:
            payload = cli.invoke_script(session_id, script)
        except EngineError as exc:
            results.append(
                CollectResult(kind=kind, ok=False, detail=str(exc), session_id=session_id)
            )
            continue

        # 原样落盘
        target.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )

        # 立刻回读：文件写了但读不出数据，等于没采到
        ok, detail = _verify_saved(target, kind, payload)
        results.append(
            CollectResult(
                kind=kind,
                ok=ok,
                path=str(target),
                detail=detail,
                session_id=session_id,
            )
        )

    return results


def _manifest_of(project: Path) -> Path:
    """把工程路径解析成 `.eprj3` 清单文件。

    `lceda-pro open --path` 只认清单文件，传目录会报
    `INVALID_ARGS: unsupported file type`。板相内部的 `open_project` 接受三种
    给法（清单文件 / 工程目录 / 含唯一工程的父目录），采集层要对齐这个习惯，
    否则同一条路径在 `bs read` 能用、在 `bs collect` 报错，很莫名其妙。
    """
    resolved = project.resolve()
    if resolved.is_file():
        if resolved.suffix.lower() != ".eprj3":
            raise EngineError(f"不是 .eprj3 清单文件：{resolved}")
        return resolved

    if not resolved.is_dir():
        raise EngineError(f"路径不存在：{resolved}")

    # 目录里直接有清单：优先同名的那个
    direct = sorted(resolved.glob("*.eprj3"))
    if len(direct) == 1:
        return direct[0]
    named = resolved / f"{resolved.name}.eprj3"
    if named.is_file():
        return named
    if direct:
        listed = "、".join(p.name for p in direct[:4])
        raise EngineError(
            f"目录里有多个 .eprj3（{listed}），请直接指定清单文件"
        )

    # 往下一层找唯一工程
    nested = sorted(resolved.glob("*/*.eprj3"))
    if len(nested) == 1:
        return nested[0]
    if nested:
        raise EngineError(
            f"目录下有多处工程，请直接指定清单文件；找到 {len(nested)} 个"
        )

    raise EngineError(f"这个目录里没有 .eprj3 清单：{resolved}")


def _verify_saved(path: Path, kind: str, payload: dict[str, Any]) -> tuple[bool, str]:
    """回读落盘文件，确认里面真有数据。

    这一条是上一版踩坑的直接产物：存进去的不是结果本体，`bs drc` 读出来是
    「未检查、零违规」——看起来完全正常。写盘成功不等于数据对。
    """
    try:
        saved = read_json(path)
    except Exception as exc:  # noqa: BLE001 - 读不出来就是失败，不管什么原因
        return False, f"落盘后读不回来：{exc}"

    if not isinstance(saved, dict):
        return False, "落盘内容不是对象"

    if not saved.get("ok"):
        return False, "编辑器返回 ok:false"

    value = saved.get("value")
    if not isinstance(value, dict):
        return False, "返回里没有 value 对象"

    if value.get("ok") is False:
        return False, f"采集脚本自己报失败：{value.get('reason') or value.get('detail')}"

    # 三种数据的「有东西」判据不同，逐一确认
    if kind == "netlist":
        netlist = value.get("netlist")
        if not isinstance(netlist, dict) or not netlist:
            return False, "网表是空的"
        return True, "网表已落盘"

    if kind == "sch_drc":
        sheets = value.get("sheets")
        if not isinstance(sheets, list) or not sheets:
            return False, "原理图 DRC 没有 sheets 数据"
        return True, f"原理图 DRC 已落盘（{len(sheets)} 页）"

    if kind == "stackup":
        # 叠层比另外三样多一层：invoke 的 value 是脚本返回值，
        # 脚本自己又包了一层 {ok, value:{stackup, layers}}。
        # 逐层剥到看见 stackup 或 layers 为止。
        node: object = value
        for _ in range(3):
            if isinstance(node, dict) and (
                "stackup" in node or "layers" in node or "copperLayerCount" in node
            ):
                break
            node = node.get("value") if isinstance(node, dict) else None

        if not isinstance(node, dict):
            return False, "叠层返回里没有 stackup 对象"

        report = node.get("stackup")
        if not isinstance(report, dict):
            report = node

        if not isinstance(report, dict):
            return False, "叠层返回里没有 stackup 对象"
        copper = report.get("copperLayerCount")
        thickness = report.get("totalThickness")
        if not copper:
            return False, "叠层里一个铜层都没有，数据不完整"
        # 单位认不出时厚度是 null，不算失败但要说清楚
        if thickness is None:
            return True, f"叠层已落盘（{copper} 铜层，厚度单位无法识别）"
        return True, f"叠层已落盘（{copper} 铜层，板厚 {thickness} mm）"

    # PCB DRC：必须有 state 字段，否则不是 IPCB_DrcResult
    inner = value.get("value")
    if not isinstance(inner, dict) or "state" not in inner:
        return False, "PCB DRC 返回里没有 IPCB_DrcResult（缺 state 字段）"
    return True, f"PCB DRC 已落盘（{inner.get('state')}，{inner.get('totalCount', 0)} 条）"
