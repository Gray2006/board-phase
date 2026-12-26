"""LLM 格子：让真模型按五个视角读材料，并把每次调用落盘以便离线回放。

为什么非要模型
--------------
规则格子是纯函数：reframe 给它换视角，它照样按同一套字面判据算，产出完全一样。
所以在真实工程上，规则格子第 1 轮就 `gaps_closed` 终止——它没有「换个角度重看」
这个动作。AGH 的 3 轮收敛机制本来就是给模型设计的：模型看到「上一轮打架的是
这些项」，才会真的调整优先级。

规则格子不是废的：它是离线核验的基准（纯函数才能逐位重放），也用来把「链路有
问题」和「模型没读懂」分开测。两条路径并存，各管一段。

落盘与回放
----------
模型输出不确定，重跑一次必然不同。所以：

- **调用**：每次 `(材料哈希, 视角, 提示词, 原始回答)` 全部写进 `evidence/*.bs.json`
- **回放**：从落盘文件按顺序取回答，**不调模型**
- **核验**：比对的是「落盘的回答能不能重放出同一份读数」，不是「重新问模型会不会一样」

这是唯一能让 LLM 结果可核验的做法。声称「重跑模型得到同样结论」是骗人的。

密钥不进代码
------------
API key 从环境变量读，本文件不含任何密钥。`boardphase` 不管理密钥，只消费
`Completion` 这个 `str -> str` 的可调用对象。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from agh.hive import Frame, GestaltReading
from agh.hive_llm import LlmHiveWorker

from . import __version__
from .frames import BOARD_FRAMES
from .report import read_json

# `Completion` 是 AGH 的协议：给一段提示词，回一段文本。
Completion = Callable[[str], str]


class LlmError(RuntimeError):
    """模型调用或回放失败。"""


@dataclass(frozen=True)
class LlmCall:
    """一次落盘的模型调用。回放时的唯一依据。"""

    frame: str
    material_sha256: str
    prompt_sha256: str
    prompt: str
    response: str
    model: str = ""
    round_index: int = -1
    """第几轮。-1 表示还没归轮（采集时不知道）。"""
    failed: bool = False
    """这次调用最终失败了（重试耗尽）。

    失败**也要落盘**。否则回放时队列比原运行短，`_next_replay` 会把后面的回答
    错位吃掉——原运行第 3 次调用失败、第 4 次成功，回放会把第 4 次的回答当成
    第 3 次的，整份证据就悄悄错位了。落盘失败记录，回放在同一位置同样失败，
    两次运行的读数序列才对得齐。
    """
    error: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "frame": self.frame,
            "material_sha256": self.material_sha256,
            "prompt_sha256": self.prompt_sha256,
            "prompt": self.prompt,
            "response": self.response,
            "model": self.model,
            "round_index": self.round_index,
            "failed": self.failed,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "LlmCall":
        return cls(
            frame=str(raw.get("frame", "")),
            material_sha256=str(raw.get("material_sha256", "")),
            prompt_sha256=str(raw.get("prompt_sha256", "")),
            prompt=str(raw.get("prompt", "")),
            response=str(raw.get("response", "")),
            model=str(raw.get("model", "")),
            round_index=int(raw.get("round_index", -1) or -1),
            failed=bool(raw.get("failed", False)),
            error=str(raw.get("error", "") or ""),
        )


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class LlmRecorder:
    """把每次模型调用记下来，同时能回放。

    `complete` 是真实调用；`replaying=True` 时完全不碰模型，只按顺序吐已存回答。
    """

    def __init__(
        self,
        complete: Completion | None = None,
        *,
        model: str = "",
        replay: Sequence[LlmCall] | None = None,
        retries: int = 2,
        retry_wait: float = 0.0,
    ) -> None:
        self._complete = complete
        self._model = model
        self._retries = max(0, retries)
        self._retry_wait = max(0.0, retry_wait)
        self.calls: list[LlmCall] = []
        self.attempts: list[int] = []
        """每次成功调用用了几次尝试。>1 说明这一格重试过，记下来便于观察网络质量。"""
        self.failures: list[str] = []
        """重试耗尽后放弃的调用。不抛异常——一格失败不该带走整轮。"""
        self._replay_queue: list[LlmCall] = list(replay or [])
        self._replay_index = 0
        self._material_hash = ""

    @property
    def replaying(self) -> bool:
        return bool(self._replay_queue)

    def set_material(self, material: str) -> None:
        self._material_hash = _sha256(material)

    def complete(self, prompt: str) -> str:
        """喂给 `LlmHiveWorker` 的 `Completion`。

        真实调用带重试：网络抖一次不该让这一格永久丢失。重试耗尽后抛异常——
        AGH 的 `run_hive_chain` 会捕获它、记进 `failures`、继续跑剩下的格子，
        所以这里抛比吞掉更好：吞掉会产出一个空读数，那会被当成「这格什么都没看见」，
        与「这格没跑成」混在一起。
        """
        frame = _frame_from_prompt(prompt)
        prompt_hash = _sha256(prompt)

        if self.replaying:
            call = self._next_replay(prompt, prompt_hash, frame)
            self.calls.append(call)
            if call.failed:
                # 回放时也要重现失败：原运行这格失败了，回放同样失败，
                # 两次运行的读数序列才一致
                raise LlmError(f"回放的这次调用原本就失败：{call.error or '未记原因'}")
            return call.response

        if self._complete is None:
            raise LlmError("没有配置模型调用，也没有可回放的回答")

        response, attempts, error = self._call_with_retry(prompt)

        call = LlmCall(
            frame=frame,
            material_sha256=self._material_hash,
            prompt_sha256=prompt_hash,
            prompt=prompt,
            response=response or "",
            model=self._model,
            failed=response is None,
            error=error,
        )
        self.calls.append(call)
        self.attempts.append(attempts)

        if response is None:
            self.failures.append(f"{frame}: {error}")
            raise LlmError(f"模型调用失败（已试 {attempts} 次）：{error}")

        return response

    def _call_with_retry(self, prompt: str) -> tuple[str | None, int, str]:
        """调用模型，失败重试。返回 `(回答或 None, 尝试次数, 最后错误)`。"""
        import time

        last_error = ""
        total = self._retries + 1
        for attempt in range(1, total + 1):
            try:
                response = self._complete(prompt)  # type: ignore[misc]
            except Exception as exc:  # noqa: BLE001 - 供应商的异常类型不由我们控制
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < total and self._retry_wait:
                    time.sleep(self._retry_wait * attempt)
                continue

            if not isinstance(response, str):
                last_error = f"模型返回不是字符串：{type(response).__name__}"
                if attempt < total and self._retry_wait:
                    time.sleep(self._retry_wait * attempt)
                continue

            # 空回答当成失败：模型偶尔返回空串，那不是「什么都没看见」，
            # 是这次没答上来。放过去会被解析成空读数，污染合并。
            if not response.strip():
                last_error = "模型返回空回答"
                if attempt < total and self._retry_wait:
                    time.sleep(self._retry_wait * attempt)
                continue

            return response, attempt, ""

        return None, total, last_error

    def _next_replay(self, prompt: str, prompt_hash: str, frame: str) -> LlmCall:
        """取下一份落盘回答，并核对提示词是否一致。

        提示词不一致说明「材料或视角定义变了」，那时旧回答不再对应当前问题，
        直接报错比悄悄用旧回答更安全——后者会产出一份看起来正常、实际错位的证据。
        """
        if self._replay_index >= len(self._replay_queue):
            raise LlmError(
                f"回放用完了：需要第 {self._replay_index + 1} 次回答，"
                f"只存了 {len(self._replay_queue)} 次"
            )
        call = self._replay_queue[self._replay_index]
        self._replay_index += 1

        if call.prompt_sha256 and call.prompt_sha256 != prompt_hash:
            raise LlmError(
                f"回放错位：视角 {frame} 的提示词与落盘记录不一致。"
                f"材料或视角定义已经变了，旧回答不能再用"
            )
        return call

    def exhausted(self) -> bool:
        return self.replaying and self._replay_index < len(self._replay_queue)

    def as_dict(self) -> dict[str, Any]:
        return {
            "model": self._model,
            "replaying": self.replaying,
            "retries": self._retries,
            "failures": self.failures,
            "calls": [call.as_dict() for call in self.calls],
        }

    def write(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(self.as_dict(), ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        return target


def _frame_from_prompt(prompt: str) -> str:
    """从提示词里认出是哪个视角。

    `build_reading_prompt` 会写 `视角：<principle>（<name>）`，取括号里的 name。

    ⚠️ 第二轮起 name 会变成 `<name>#r1`——`Frame.reframed` 给视角加了轮次后缀。
    这里要剥掉后缀拿到基础视角名，否则落盘记录按视角索引时会分成
    `proximity` 与 `proximity#r1` 两拨，回放时按视角找不到对应回答。

    这条依赖提示词文本，很脆；认不出就返回空串，让调用方看得见「没认出来」，
    而不是静默归错类。
    """
    import re

    match = re.search(r"视角：.*?（([a-z\-]+(?:#r\d+)?)）", prompt)
    if match:
        return match.group(1).split("#", 1)[0]
    return ""


def load_calls(path: str | Path) -> list[LlmCall]:
    """读一份落盘记录。"""
    target = Path(path)
    if not target.is_file():
        raise LlmError(f"LLM 记录不存在：{target}")
    try:
        payload = read_json(target)
    except json.JSONDecodeError as exc:
        raise LlmError(f"LLM 记录不是合法 JSON：{exc}") from exc
    if not isinstance(payload, dict):
        raise LlmError("LLM 记录顶层不是对象")
    calls = payload.get("calls", payload.get("llm_calls"))
    if not isinstance(calls, list):
        raise LlmError("LLM 记录里没有 calls 数组")
    if any(not isinstance(c, dict) for c in calls):
        raise LlmError("调用记录包含无效条目")
    try:
        return [LlmCall.from_dict(c) for c in calls]
    except (ValueError, TypeError) as exc:
        raise LlmError("模型调用记录格式错误") from exc


# ---- 板级提示词的补充说明 ----
#
# AGH 的 `build_reading_prompt` 是通用写法。用在电路板上要交代清楚「项名长什么样」，
# 否则模型会把「去耦电容」这种描述性短语当成项名，合并时一个都对不上。
BOARD_NAMING_NOTE = """
本材料的项名只有四种形状，引用时必须原样照抄：
- 器件位号：`U1` `C5` `R12`（字母 + 数字，不带空格）
- 网络名：`VBAT` `GND` `3V3` `NET_LED_A`
- 规则名：`MFG_SILKSCREEN_OVERLAP`（全大写，可能带双下划线，如 `COMMON__NO_CONNECTION`）
- 连接点：`C5.1`（位号 + 点 + 引脚号）

不要写「去耦电容」「电源网络」这类描述性短语当项名——它们在材料里不是项，
写进 figure/ground/gaps 会在合并时被当成不存在的项丢掉。
"""


@dataclass
class BoardLlmWorker:
    """板级 LLM 格子。一个 worker，换五个 frame。

    这是 AGH 的 `hive_arm` 形态：`workers=[worker]` + 五个 frames。
    传五个 worker 会得到 25 个读数，那是五个人 × 五种看法的交叉积，与
    「变的是视角、不是人」的前提冲突，多视角的归因立刻失效。

    注意 `LlmHiveWorker` 用 `complete` 字段名，本类用 `recorder` 包一层，
    为的是把每次调用落盘。
    """

    recorder: LlmRecorder
    name: str = "llm"
    max_figure: int = 6
    max_gaps: int = 4

    def read(self, material: str, frame: Frame) -> GestaltReading:
        if not self.recorder.replaying:
            self.recorder.set_material(material)

        worker = LlmHiveWorker(
            name=self.name,
            complete=self.recorder.complete,
            max_figure=self.max_figure,
            max_gaps=self.max_gaps,
        )
        reading = worker.read(_with_naming_note(material), frame)

        # 模型可能把不在材料里的项写进来。这里**不过滤**——过滤会掩盖模型理解错误，
        # 也让「材料覆盖度」这个指标失去意义。留给合并层按字面比对自然淘汰。
        return reading


def _with_naming_note(material: str) -> str:
    """把项名规范追加进材料尾部。

    放在材料里而不是改 AGH 的提示词模板，是因为材料本身要在证据包里存全文：
    规范一旦进了材料，重放时的提示词就与当初一致，核验才成立。
    """
    return f"{material}\n\n## 项名规范\n{BOARD_NAMING_NOTE.strip()}\n"


def _ua_transport(default_ua: str = "boardphase/" + __version__):
    """造一个带 User-Agent 的 transport。

    🔴 为什么必须有它：实测 `api.commandcode.ai` 前面有 Cloudflare，**默认的
    `Python-urllib/3.13` UA 会被直接 403（error code 1010）**。同一个 key、
    同一个地址，只把 UA 换成 `curl/8.0` 就 200。

    这个失败最坑的地方是它的长相：403 + `error code 1010`，看起来像「key 无效」
    或「没权限」，让人去查错的地方。真实调用第一次跑就撞上了。

    所以 transport 一律带 UA，不依赖底层默认值。
    """
    import json as _json
    import urllib.request

    def transport(url: str, headers: dict[str, str], payload: dict) -> dict:
        merged = dict(headers or {})
        merged.setdefault("User-Agent", default_ua)
        body = _json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(url, data=body, headers=merged)
        with urllib.request.urlopen(request, timeout=120) as response:  # nosec B310
            return _json.loads(response.read().decode("utf-8"))

    return transport


def make_llm_arm(
    complete: Completion | None = None,
    *,
    model: str = "",
    replay: Sequence[LlmCall] | None = None,
    name: str = "llm",
    retries: int = 2,
    retry_wait: float = 0.0,
) -> tuple[list[BoardLlmWorker], LlmRecorder]:
    """造蜂巢臂：**一个** LLM worker + 它的记录器。"""
    recorder = LlmRecorder(
        complete, model=model, replay=replay, retries=retries, retry_wait=retry_wait
    )
    return [BoardLlmWorker(recorder=recorder, name=name)], recorder


# ---- 模型客户端 ----
#
# 只做「把密钥从环境变量读出来，交给 AGH 的 make_client」。密钥不进代码、不进
# 证据包、不进日志。


def build_completion(provider: str, model: str | None = None) -> tuple[Completion, str]:
    """按 AGH 的预设造一个 `Completion`。

    返回 `(complete, model_id)`。密钥只从环境变量读；读不到就报错，不猜也不提示
    去哪个文件找——那是用户自己的机器配置。
    """
    import os

    from agh.providers_multi import PRESETS, make_client

    from .models import checked, local_completion

    if provider == "gguf":
        complete, chosen = local_completion(model)
        return checked(complete), chosen
    preset = PRESETS.get(provider)
    if preset is None:
        known = "、".join(sorted(PRESETS))
        raise LlmError(f"未知模型供应商 {provider!r}，可用：{known}")

    key_env = preset.get("api_key_env", "")
    if key_env and not os.environ.get(key_env):
        raise LlmError(
            f"环境变量 {key_env} 未设置，无法调用 {provider}。"
            "板相不管理密钥，请自行配置"
        )

    chosen = model or preset.get("model", "")
    if provider in {"ollama", "vllm"}:
        # AGH 的通用客户端拒绝无密钥请求。本机预设直接使用兼容接口。
        transport = _ua_transport()
        url = preset["base_url"].rstrip("/") + "/chat/completions"

        def local(prompt: str) -> str:
            result = transport(url, {"Content-Type": "application/json"}, {
                "model": chosen, "stream": False, "temperature": 0,
                "messages": [{"role": "user", "content": prompt}],
            })
            return result["choices"][0]["message"]["content"]

        return checked(local), chosen

    client = make_client(provider, model=chosen, transport=_ua_transport())

    def complete(prompt: str) -> str:
        # `client.complete` 不存在——AGH 的客户端是 `__call__` / `chat(messages)`。
        # 早先写的 `client.complete(...)` 一次都没跑过真实调用，所以这个
        # AttributeError 一直没暴露（测试用的是假 Completion）。
        # 真实调用第一次跑就炸在这里。
        return client(prompt)

    return checked(complete), chosen
