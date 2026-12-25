"""输出层：把「报错」从「陈述事实」变成「告诉人怎么修」。

为什么单独一层
--------------
CLI 里 42 处 `print(...)` 分布在各命令里，逐个改成输出对象既不改行为也不降复杂度。
真正缺的不是统一出口，是**报错缺下一步**：

    DRC 结果文件不存在：drc.json

这句话说清了事实，但没告诉人该跑什么去生成它。而这个项目里「怎么取 DRC」
是有一整套约定的（开编辑器、激活 PCB 画布、跑采集脚本）。报错时把这一步说出来，
比事后翻 README 有用得多。

所以这里只做一件事：给已知的失败场景配一句「接下来做什么」。
未知错误照原样透出——编不出建议就别编。
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# 退出码。跟 CLI 里的常量保持一致，这里再定义一份是因为 diagnose/verify 也要用，
# 互相导入会成环。
EXIT_OK = 0
EXIT_TAMPERED = 2
EXIT_ENV = 3
EXIT_USAGE = 4
EXIT_INCOMPLETE = 5


@dataclass(frozen=True)
class Hint:
    """一条「错误 + 下一步」。"""

    message: str
    next_step: str = ""
    exit_code: int = EXIT_ENV

    def render(self) -> str:
        if not self.next_step:
            return self.message
        return f"{self.message}\n  下一步：{self.next_step}"


# 已知场景的下一步。键是判据片段，值是建议。
#
# 用「片段匹配」而不是错误类型：采集脚本、编辑器接口、文件系统三处的错误
# 都只是字符串，没有类型可用。匹配不上就不给建议，这比给错建议好。
_HINTS: tuple[tuple[str, str], ...] = (
    (
        "DRC 结果文件不存在",
        "用 scripts/collect_drc.js 从编辑器取，或在 --drc 里换成已有文件",
    ),
    (
        "网表文件不存在",
        "用 scripts/collect_netlist.js 从编辑器取（脚本会自己切到原理图页）",
    ),
    (
        "证据包不存在",
        "先用 bs diagnose --project <工程> 生成，默认落在 evidence/<工程名>.bs.json",
    ),
    (
        "路径不存在",
        "确认路径；.eprj3 工程的三种给法：清单文件、工程目录、含唯一工程的父目录",
    ),
    (
        "不是 .eprj3 工程",
        "这个目录里没有 *.eprj3 清单。传工程目录时，清单要与目录同名或唯一存在",
    ),
    (
        "环境变量",
        "模型密钥只从环境变量读，板相不管理密钥。没配时可用 --llm-replay 回放落盘记录",
    ),
    (
        "未知模型供应商",
        "用 bs diagnose --llm <供应商> 里列出的名字；本地无密钥时走规则格子（不给 --llm）",
    ),
    (
        "题库清单不存在",
        "题库清单是 corpus/corpus.json，由 bs corpus 创建；初次使用需要先写一份",
    ),
    (
        "回放错位",
        "材料或视角定义变了，旧回答不能再用。重跑一次生成新记录，或把证据包与旧材料对齐",
    ),
    (
        "回放用完了",
        "落盘的调用次数少于本次所需。这份记录对应的是另一个材料或轮数配置，不能复用",
    ),
    (
        "认不出这份 DRC 结果的来源",
        "PCB 侧结果带 state 字段，原理图侧带 sheets 字段。用 scripts/ 下的采集脚本重新取",
    ),
    (
        "结果不完整",
        "引擎这次没查完。重跑一次 DRC；仍然不完整说明有规则检查失败，需人工看编辑器里的 DRC 面板",
    ),
)


def diagnose_error(message: str, exit_code: int = EXIT_ENV) -> Hint:
    """给一条错误配上下一步。匹配不上就不给建议。"""
    text = (message or "").strip()
    for needle, advice in _HINTS:
        if needle in text:
            return Hint(message=text, next_step=advice, exit_code=exit_code)
    return Hint(message=text, exit_code=exit_code)


def fail(message: str, exit_code: int = EXIT_ENV, *, stream=None) -> int:
    """打印错误与下一步，返回退出码。CLI 里 `return fail(...)` 即可。"""
    hint = diagnose_error(message, exit_code)
    print(f"错误：{hint.render()}", file=stream or sys.stderr)
    return hint.exit_code


def warn(message: str, *, stream=None) -> None:
    print(f"提示：{message}", file=stream or sys.stderr)


def read_json(path: str | Path) -> Any:
    """读一个 JSON 文件，容忍 BOM。

    为什么单独一个函数
    ------------------
    Windows 上的编辑器（记事本、PowerShell 的 `Set-Content`、部分 IDE）会往
    UTF-8 文件头写 BOM。Python 的 `json.loads` 遇到 BOM 直接抛
    `Unexpected UTF-8 BOM`，报错信息还是英文的——用户看到会以为是文件坏了，
    其实是编码标记。

    证据包、DRC 结果、网表、题库清单都可能被人用这些工具碰过，所以统一走这里。
    用 `utf-8-sig` 读：有 BOM 就去掉，没有也照读。
    """
    target = Path(path)
    text = target.read_text(encoding="utf-8-sig")
    return json.loads(text)
