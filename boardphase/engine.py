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


def _is_transient(message: str) -> bool:
    """这个错误等一会儿会不会变好。

    判据来自实测，不猜：

    会变好的：
    - 会话刚建、命令空间还没挂上（脚本跑不了，几秒后就行）
    - 工程还在加载（dmt_* 返回 null，那是另一条分支，不走这里）

    不会变好的：
    - `ENOENT` / `cannot read` —— 文件不在，等到天亮也不在
    - `INVALID_ARGS` —— 参数错，重试是同一个错
    - `session` + `不存在` —— 会话 id 错了

    早先不分青红皂白全部重试，结果一个被清理的探针目录能让每次采集白等
    60 秒，最后还报「可能工程很大」——完全误导。
    """
    text = message.lower()
    for fatal in ("enoent", "cannot read", "invalid_args", "invalid args"):
        if fatal in text:
            return False
    if "会话" in message and ("不存在" in message or "not found" in text):
        return False
    return True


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

    def abort(self, session_id: str) -> bool:
        """关掉一个会话。关不掉不算错——采集结果已经拿到了。

        专供「临时副本采集」用：那份副本用完就要删，留着会话会拽住文件句柄，
        Windows 上目录删不掉。
        """
        if not session_id:
            return False
        try:
            payload = self.run("session", "abort", session_id, timeout=30)
        except EngineError:
            return False
        return bool(payload.get("ok"))

    def open_project(self, project: Path, *, headless: bool = True, mode: str | None = None) -> str:
        """打开工程，返回会话 id。已有会话就复用。"""
        project = Path(project).resolve()
        existing = self.session_for(project)
        if existing:
            return existing

        args = ["open", "--path", str(project), "--headless", "true" if headless else "false"]
        if mode is not None:
            args += ["--mode", mode]
        payload = self.run(*args, timeout=180)
        if not payload.get("ok"):
            detail = payload.get("error") or payload.get("logs") or "未知原因"
            raise EngineError(f"打开工程失败：{detail}")

        value = payload.get("value") or {}
        session_id = str(value.get("sessionId") or "")
        if not session_id:
            raise EngineError(f"打开工程后没拿到会话 id：{payload}")
        return session_id

    def shell_check(self, project: Path) -> str:
        """看编辑器是不是只开了个空壳。

        `open` 返回 ok 不代表工程真的加载了。判断依据是窗口标题：
        正常加载时标题形如 `eprj3-example | 嘉立创EDA(专业版)`，
        空壳只有 `嘉立创EDA(专业版)`，没有工程名。

        这是就绪探针失败时的辅助诊断，不是提前结束检查的依据。
        返回空串表示标题正常，返回非空串是一句给人看的说明。

        🔴 **不能刚 `open` 完就查**。新会话的标题一开始只是 `JLCEDA Pro`，
        要等一会儿才变成 `<工程名> | 嘉立创EDA`。太早查会把好工程误判成空壳——
        实测就这样误伤过一次，正常工程被拦下来了。

        标题仅作加载失败时的辅助线索；即便等待后标题未更新，也不能独立判空壳。
        """
        import time

        project = Path(project).resolve()
        wanted = project.stem

        deadline = time.monotonic() + 8.0
        last_title = ""
        while time.monotonic() < deadline:
            for item in self.sessions():
                if str(item.get("path", "") or "").lower() != str(project).lower():
                    continue
                title = str(item.get("title", "") or "")
                if not title:
                    break
                last_title = title
                if wanted.lower() in title.lower():
                    return ""
                break
            time.sleep(0.4)

        if not last_title:
            # 查不到会话标题就没法判断，交给 wait_ready 去超时——
            # 这里报「空壳」属于猜测，不如不报
            return ""
        return (
            f"疑似空壳：窗口标题里没有工程名 {wanted!r}，"
            f"实际是 {last_title!r}"
        )

    def wait_project_ready(self, session_id: str, project: Path) -> bool:
        """Prefer the actual API readiness probe to transient GUI titles.

        In the native Linux integration a valid headless session sometimes showed
        only the application title longer than the former eight-second gate.
        A title is a diagnostic hint, not evidence that loading failed.
        """
        try:
            ready = self.wait_ready(session_id)
            if not ready:
                raise EngineError("编辑器 API 未确认工程就绪")
        except EngineError as exc:
            try:
                hint = self.shell_check(project)
            except EngineError:
                hint = ""
            if hint:
                raise EngineError(f"{exc}\n  辅助线索：{hint}") from exc
            raise
        # The project path reported for this exact session, when available,
        # must match the requested manifest. Never use an unrelated ready session.
        for item in self.sessions():
            if str(item.get("sessionId") or "") != session_id:
                continue
            actual = item.get("path")
            if isinstance(actual, str) and actual and Path(actual).resolve() != project.resolve():
                raise EngineError("编辑器会话工程路径与请求不一致")
            break
        return ready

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

        🔴 重试是有条件的。早先这里把所有 `EngineError` 都当成「还没接上命令
        空间」无限重试，于是「探针文件读不到」「会话 id 不存在」这类**重试
        一万次也不会变好**的错，会被伪装成「工程加载慢」，白等满 60 秒再报
        一个误导性的原因。真踩过：探针目录被清理后，每次采集都卡满一分钟。

        现在只有「会话还没就绪」这类瞬时错误才重试，其余立刻抛。
        """
        import time

        probe_dir = Path(tempfile.mkdtemp(prefix="boardphase-probe-"))
        probe = _write_probe(probe_dir)
        deadline = time.monotonic() + timeout
        last_error = ""

        try:
            while time.monotonic() < deadline:
                try:
                    payload = self.invoke_script(session_id, probe, timeout=30)
                except EngineError as exc:
                    message = str(exc)
                    last_error = message
                    # 只有这几类是「等一会儿会变好」的：命令空间还没挂上、
                    # 会话刚建还没接上。其余（文件读不到、参数非法、会话不存在）
                    # 重试没有意义，立刻抛——把它说成「加载慢」是在骗人。
                    if not _is_transient(message):
                        raise
                    time.sleep(0.3)
                    continue

                value = payload.get("value")
                if isinstance(value, dict) and value.get("ready") is True:
                    return True
                time.sleep(0.3)
        finally:
            shutil.rmtree(probe_dir, ignore_errors=True)

        # 到这里说明「会话活着、探针跑得动、但工程一直没就绪」。
        #
        # 这几乎总是一个具体的原因，不是「加载慢」：清单文件与文档目录错位
        # （工程目录被移动过一层），编辑器会打开一个空壳，`waitForReady` 永远
        # 返回 false，而 `open` 照旧返回 ok。
        #
        # 实测：555 呼吸灯工程的清单在 `out/`，文档在 `out/源文件/pcb`，
        # 于是等了 82 秒还是没就绪。标题栏也看得出来——空壳工程的窗口标题
        # 里没有工程名。
        raise EngineError(
            f"工程 {timeout:.0f} 秒内没加载完，编辑器打开的是空壳。\n"
            "  常见原因：清单文件与文档目录不在同一层。工程的 .eprj3 清单要"
            "与 pcb/、sch/ 并列，隔着子目录（如 源文件/）时编辑器找不到文档，"
            "却仍然返回 ok"
            + (f"\n  最后一次错误：{last_error}" if last_error else "")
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
    """Prefer the installed assets; support source and frozen layouts too."""
    here = Path(__file__).resolve().parent
    required = (*SCRIPTS.values(), "repair_easyeda_width.js", "route_easyeda.js")
    packaged = here / "scripts"
    candidate = packaged if packaged.is_dir() else here.parent / "scripts"
    if all((candidate / name).is_file() for name in required):
        return candidate
    raise EngineError("运行资源不完整（scripts/）; 请重新安装完整的 BoardPhase 软件包")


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

    # 布局自检：清单与 pcb/、sch/ 不在同一层时，编辑器会开空壳却返回 ok。
    # 与其让用户自己发现目录错位，不如先查出来——布局问题是**可以在采集前
    # 就确定的事**，没必要等编辑器超时再反推。
    #
    # 检测到错位时在临时目录拼一份修好的副本再采，**原工程一个字节都不动**。
    # 工程目录是用户的东西，挪它可能破坏他的版本管理或引用。
    from .layout import check_layout, stage_fixed_copy

    layout = check_layout(project)
    staged: Path | None = None
    if not layout.ok:
        staged = Path(tempfile.mkdtemp(prefix="boardphase-layout-"))
        project = stage_fixed_copy(project, staged / "project")

    session_id = cli.open_project(project, headless=headless)
    # 必须等工程加载完再采集：画布没就绪时 `getAllSchematicPagesInfo` 返回 null，
    # 采集脚本会报 NO_SCH，看起来像「这个工程没有原理图」
    #
    # 真正的 API 就绪探针是主判据。窗口标题在 headless 运行时可能很久不更新。
    cli.wait_project_ready(session_id, project)
    results: list[CollectResult] = []

    try:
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
    finally:
        # 临时副本只在采集期间存在，采完就删
        if staged is not None:
            cli.abort(session_id)
            shutil.rmtree(staged, ignore_errors=True)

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
