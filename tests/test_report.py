"""输出层：报错要带下一步。

这里测的不是字符串拼得对不对，而是三条约定：

1. 认得的错误必须给出可执行的建议
2. 认不得的错误**不许编**建议——编错建议比没建议更坏
3. 退出码要能区分「环境错」「用法错」「结果不完整」
"""

from __future__ import annotations

import io

import pytest

from boardphase.report import (
    EXIT_ENV,
    EXIT_INCOMPLETE,
    EXIT_TAMPERED,
    EXIT_USAGE,
    diagnose_error,
    fail,
    read_json,
    warn,
)


# ---------- 认得出来的错误 ----------

@pytest.mark.parametrize(
    "message",
    [
        "DRC 结果文件不存在：drc.json",
        "网表文件不存在：netlist.json",
        "证据包不存在 x.bs.json",
        "路径不存在：C:/nope",
        "不是 .eprj3 工程（没找到 *.eprj3 清单）",
        "环境变量 COMMAND_CODE_API_KEY 未设置",
        "未知模型供应商 'nope'",
        "题库清单不存在：corpus.json",
        "回放错位：视角 proximity 的提示词与落盘记录不一致",
        "回放用完了：需要第 4 次回答，只存了 3 次",
        "认不出这份 DRC 结果的来源",
        "结果不完整 —— 只能当线索",
    ],
)
def test_known_errors_get_a_next_step(message: str):
    hint = diagnose_error(message)
    assert hint.next_step, f"这种错误应该有建议：{message}"
    assert message in hint.render()


# ---------- 认不出来的错误 ----------

def test_unknown_error_gets_no_advice():
    """编不出建议就别编。给错建议比没建议更坏——人会照着做。"""
    hint = diagnose_error("某个我们从没见过的内部错误")
    assert hint.next_step == ""
    assert hint.render() == "某个我们从没见过的内部错误"


def test_empty_message_does_not_crash():
    hint = diagnose_error("")
    assert hint.next_step == ""


def test_unknown_error_keeps_exit_code():
    hint = diagnose_error("怪错误", EXIT_TAMPERED)
    assert hint.exit_code == EXIT_TAMPERED


# ---------- 输出与退出码 ----------

def test_fail_prints_message_and_step():
    buffer = io.StringIO()
    code = fail("DRC 结果文件不存在：x.json", stream=buffer)
    text = buffer.getvalue()
    assert code == EXIT_ENV
    assert "错误：" in text
    assert "下一步：" in text
    assert "collect_drc.js" in text


def test_fail_respects_exit_code():
    buffer = io.StringIO()
    code = fail("随便什么", EXIT_USAGE, stream=buffer)
    assert code == EXIT_USAGE


def test_fail_without_hint_prints_only_message():
    buffer = io.StringIO()
    code = fail("怪错误，没见过", stream=buffer)
    assert code == EXIT_ENV
    assert "下一步" not in buffer.getvalue()


def test_warn_prefix():
    buffer = io.StringIO()
    warn("材料里有 3 条警告", stream=buffer)
    assert buffer.getvalue().startswith("提示：")


def test_exit_codes_are_distinct():
    """退出码必须互不相同，否则 CI 分不清「板子坏了」和「没查完」。"""
    codes = [EXIT_ENV, EXIT_TAMPERED, EXIT_INCOMPLETE, EXIT_USAGE, 0]
    assert len(set(codes)) == len(codes)


def test_exit_codes_match_cli():
    """report 与 cli 各定义了一份常量（避免循环导入），值必须一致。"""
    from boardphase import cli

    assert cli.EXIT_OK == 0
    assert cli.EXIT_TAMPERED == EXIT_TAMPERED
    assert cli.EXIT_ENV == EXIT_ENV
    assert cli.EXIT_USAGE == EXIT_USAGE
    assert cli.EXIT_INCOMPLETE == EXIT_INCOMPLETE


# ---------- JSON 读取：BOM 兼容 ----------

def test_read_json_plain(tmp_path):
    path = tmp_path / "plain.json"
    path.write_text('{"a": 1}', encoding="utf-8")
    assert read_json(path) == {"a": 1}


def test_read_json_tolerates_bom(tmp_path):
    """Windows 编辑器会往 UTF-8 文件头写 BOM。

    `json.loads` 遇到 BOM 直接抛 `Unexpected UTF-8 BOM`，报错还是英文的——
    用户会以为文件坏了，其实只是编码标记。证据包/DRC/网表都可能被人用记事本
    或 `Set-Content` 碰过，所以统一容忍。
    """
    path = tmp_path / "bom.json"
    path.write_bytes(b"\xef\xbb\xbf" + '{"a": 2}'.encode("utf-8"))
    assert read_json(path) == {"a": 2}


def test_read_json_bom_with_chinese(tmp_path):
    path = tmp_path / "cn.json"
    path.write_bytes(b"\xef\xbb\xbf" + '{"名字": "板相"}'.encode("utf-8"))
    assert read_json(path) == {"名字": "板相"}
