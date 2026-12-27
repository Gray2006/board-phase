"""模型探测只读配置，不联网。GGUF 模型仅在显式选择后加载。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from agh.providers_multi import PRESETS

from .llm import LlmError


def models() -> list[dict]:
    rows = []
    for provider, spec in sorted(PRESETS.items()):
        key = spec.get("api_key_env")
        rows.append(dict(provider=provider, model=spec.get("model") or "",
                         variable=key or "", configured=not key or bool(os.getenv(key))))
    path = os.getenv("BOARDPHASE_GGUF")
    rows.append(dict(provider="gguf", model=Path(path).name if path else "",
                     variable="BOARDPHASE_GGUF", configured=bool(path and Path(path).is_file())))
    return rows


def load_local(model: str | None):
    path = Path(model or os.getenv("BOARDPHASE_GGUF") or "").expanduser()
    if not path.is_file():
        raise LlmError("请通过 --llm-model 或 BOARDPHASE_GGUF 指定本地 GGUF 文件")
    try:
        from llama_cpp import Llama
    except ImportError as exc:
        raise LlmError('请安装本地推理依赖：python -m pip install -e ".[local]"') from exc
    try:
        threads = int(os.getenv("BOARDPHASE_THREADS", "2"))
        if not 1 <= threads <= 64:
            raise ValueError
    except ValueError:
        raise LlmError("BOARDPHASE_THREADS 须为 1 至 64 的整数") from None
    try:
        engine = Llama(model_path=str(path), n_ctx=4096, n_threads=threads,
                       n_threads_batch=threads, verbose=False)
    except Exception as exc:
        raise LlmError(f"GGUF 加载失败：{path.name}，请确认模型格式和内存") from exc

    return engine, path


def local_completion(model: str | None):
    engine, path = load_local(model)
    properties = {
        name: {"type": "array", "items": {"type": "string"}, "maxItems": limit}
        for name, limit in (("figure", 6), ("ground", 4), ("gaps", 4), ("features", 5))
    }
    properties.update(closure={"enum": [i / 10 for i in range(11)]},
                      summary={"type": "string", "maxLength": 55})
    schema = {"type": "object", "properties": properties, "required": list(properties),
              "additionalProperties": False}

    def complete(prompt: str) -> str:
        from .workers import parse

        # 只允许选取本次材料中的真实对象，避免小模型照抄提示词示例。
        material = prompt.partition("材料：")[2].partition("## 项名规范")[0]
        parsed = parse(material)
        ids = sorted(set(parsed.devices + parsed.nets) |
                     {rule for _, rule, _, _ in parsed.findings} |
                     {f"{ref}.{pin}" for ref, pin, _ in parsed.edges})
        if not ids:
            raise LlmError("没有模型可引用的器件或网络")
        for key in ("figure", "ground", "gaps", "features"):
            properties[key]["items"] = {"enum": ids}
        properties["figure"]["minItems"] = 1
        from .llm import _frame_from_prompt

        print(f"本地推理 · {path.name} · {_frame_from_prompt(prompt)}", file=sys.stderr, flush=True)
        result = engine.create_chat_completion(
            messages=[{"role": "user", "content": prompt}], temperature=0,
            max_tokens=512, response_format={"type": "json_object", "schema": schema},
        )
        choice = result["choices"][0]
        if choice["finish_reason"] == "length":
            raise LlmError("本地模型输出超出长度限制")
        return choice["message"]["content"]

    return complete, path.name


def checked(complete):
    """只检查实时接口，保持历史证据的回放规则不变。"""
    def call(prompt: str):
        try:
            raw = complete(prompt)
        except LlmError:
            raise
        except Exception as exc:
            # 供应商错误有时包含完整请求地址或凭据，不写入证据。
            raise LlmError(f"模型请求失败：{type(exc).__name__}，检查连接、上下文长度和配额") from None
        try:
            text = raw.strip()
            if text.startswith("```") and text.endswith("```"):
                text = text[3:-3].removeprefix("json").strip()
            data = json.loads(text)
        except (ValueError, AttributeError, TypeError):
            raise LlmError("模型返回的内容不是有效 JSON") from None
        if not isinstance(data, dict):
            raise LlmError("模型读数须为 JSON 对象")
        for field in ("figure", "ground", "gaps"):
            items = data.get(field)
            if not isinstance(items, list) or not all(isinstance(x, str) and x.strip() for x in items):
                raise LlmError(f"模型字段 {field} 须为字符串数组")
        if not any(data[k] for k in ("figure", "ground", "gaps")):
            raise LlmError("模型未给出有效项")
        value = data.get("closure")
        if type(value) not in (float, int) or not 0 <= value <= 1:
            raise LlmError("closure 须在 0 和 1 之间")
        return raw

    return call
