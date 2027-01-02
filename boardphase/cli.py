"""板相命令行。

子命令
------
    bs read      读一个 .eprj3，打印三层材料
    bs diagnose  跑五视角诊断，输出结论与证据包
    bs drc       搬运并检查一份引擎 DRC 结果
    bs verify    离线核验一个证据包
    bs tamper    演示篡改检测（改一个字节，看能不能抓到）
    bs frames    列出五个视角

退出码
------
    0  成功
    2  核验发现篡改
    3  环境或工程不可用（ENV_NOT_READY / BAD_PROJECT）
    4  参数错误
    5  检查、模型读数或评测数据不完整

退出码是给 CI 用的，任何情况下不允许「失败了还退 0」。
「这次没查完」与「板子有问题」必须是两个不同的退出码——混成一个，CI 会把
不完整的检查当成通过，也会把没查完当成板子坏了。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .drc import DrcError, load_any_result
from .eprj3 import ProjectError, open_project
from .report import fail, read_json
from .material import Finding
from .netlist import NetlistError, load_netlist

EXIT_OK = 0
EXIT_TAMPERED = 2
EXIT_ENV = 3
EXIT_USAGE = 4
EXIT_INCOMPLETE = 5


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bs",
        description="板相 · BoardPhase — 多视角板级诊断，回答这块板整体缺什么",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    bench = sub.add_parser("benchmark", help="离线故障注入、策略评测与回滚")
    bench.add_argument("--manifest", default="corpus/corpus.json")
    bench.add_argument("--limit", type=int, default=10)
    bench.add_argument("--out", default="evidence/benchmark")
    bench.add_argument("--before", help="基线 material.md")
    bench.add_argument("--after", help="待复核 material.md")
    bench.add_argument("--rollback", action="store_true")

    studio = sub.add_parser("design-studio", help="从明确教学原型需求生成工程、原生检查与 3D")
    studio.add_argument("--goal", required=True)
    studio.add_argument("--out", required=True)
    studio.add_argument("--engine", default="kicad-cli")

    preview = sub.add_parser("preview-3d", help="KiCad 原生 3D 外观图和可旋转 GLB，独立输出")
    preview.add_argument("--board", required=True)
    preview.add_argument("--out", required=True)
    preview.add_argument("--engine", default="kicad-cli")
    preview.add_argument("--view", choices=("top", "bottom", "isometric"), default="top")

    desktop = sub.add_parser("desktop",help="启动独立桌面客户端")
    desktop.add_argument("project",nargs="?")
    demo = sub.add_parser("demo", help="离线跑通示例，生成 HTML 并核验")
    demo.add_argument("--out", default="evidence/demo")
    models = sub.add_parser("models", help="列出供应商和配置状态，不联网")
    models.add_argument("--json", action="store_true")
    compare = sub.add_parser("compare", help="同一工程用规则和多个模型各读一轮")
    compare.add_argument("--project", required=True)
    compare.add_argument("--model", action="append", required=True, help="供应商[:模型]，可重复")
    compare.add_argument("--out", default="evidence/compare")

    read = sub.add_parser("read", help="读工程并打印四层材料")
    read.add_argument("--project", required=True, help=".eprj3 工程目录")
    read.add_argument(
        "--stackup",
        help="引擎叠层 JSON（scripts/collect_stackup.js 的输出），补上 L4 物理层",
    )
    read.add_argument("--json", action="store_true", help="以 JSON 输出")

    layout = sub.add_parser(
        "check-layout", help="检查工程布局（清单与 pcb/、sch/ 是否同层）"
    )
    layout.add_argument("--project", required=True, help=".eprj3 清单或工程目录")

    diag = sub.add_parser("diagnose", help="跑五视角诊断")
    diag.add_argument("--rust-preview", action="store_true", help="用可选 Rust 内核整理网表连接点")
    diag.add_argument("--project", required=True, help=".eprj3 工程目录")
    diag.add_argument("--rounds", type=int, default=3, help="最多几轮（默认 3）")
    diag.add_argument("--findings", help="引擎判词 JSON 文件（数组，手工整理）")
    diag.add_argument(
        "--drc",
        action="append",
        metavar="JSON",
        help="引擎 DRC 结果（PCB 或原理图，可重复指定）。自动并入 L2 层",
    )
    diag.add_argument(
        "--netlist",
        help="引擎网表 JSON（scripts/collect_netlist.js 的输出），用作权威连接关系",
    )
    diag.add_argument(
        "--stackup",
        help="引擎叠层 JSON（scripts/collect_stackup.js 的输出），补上 L4 物理层",
    )
    diag.add_argument(
        "--llm",
        metavar="PROVIDER",
        help="用模型格子读材料（如 command-code / deepseek / openai）。"
             "每次调用都会落盘，可用 --llm-replay 离线回放",
    )
    diag.add_argument("--llm-model", help="指定模型名，默认用供应商预设")
    diag.add_argument(
        "--llm-replay",
        metavar="JSON",
        help="从落盘记录回放模型格子，不调用模型",
    )
    diag.add_argument("--html", metavar="FILE", help="同时写入独立离线 HTML 报告")
    diag.add_argument("--out", help="证据包输出路径（默认 evidence/<工程名>.bs.json）")
    diag.add_argument("--json", action="store_true", help="以 JSON 输出诊断结果")

    drc = sub.add_parser("drc", help="搬运并检查一份引擎 DRC 结果")
    drc.add_argument("result", help="DRC 结果 JSON 文件")
    drc.add_argument(
        "--project",
        help=".eprj3 工程，用来把判词里的图元 id 折成位号（不给就保留图元 id）",
    )
    drc.add_argument("--json", action="store_true", help="以 JSON 输出")

    ver = sub.add_parser("verify", help="离线核验证据包")
    ver.add_argument("package", help="证据包路径")
    ver.add_argument("--json", action="store_true", help="以 JSON 输出")

    rev = sub.add_parser("review", help="从已核验的诊断证据输出问题位置及优化复核建议")
    rev.add_argument("package", help="诊断证据包路径")
    rev.add_argument("--json", action="store_true", help="输出结构化定位和复核建议")

    rr = sub.add_parser("recheck", help="对比修改前后两份完整 EasyEDA 证据的导入判词")
    rr.add_argument("--before", required=True)
    rr.add_argument("--after", required=True)
    rr.add_argument("--out", required=True, help="新 JSON 差异报告路径")

    kc = sub.add_parser("kicad-check", help="实际调用 KiCad 10 检查 PCB、ERC、原理图一致性与网表")
    kc.add_argument("--board", required=True, help="同名 .kicad_pcb/.kicad_sch/.kicad_pro")
    kc.add_argument("--engine", default="kicad-cli")
    kc.add_argument("--out", required=True, help="新 JSON 证据路径，不覆盖已有文件")
    kc.add_argument("--timeout", type=float, default=120)

    router = sub.add_parser("autoroute", help="KiCad 10 / 嘉立创实验版副本自动布线与原生 DRC 复检")
    router.add_argument("--board", type=Path, required=True)
    router.add_argument("--out", type=Path, required=True)
    router.add_argument("--engine")
    router.add_argument("--plan-only", action="store_true", help="嘉立创仅生成未验证路径")
    router.add_argument("--net", action="append", default=[], help="只处理指定网络，可重复")
    router.add_argument("--layer", action="append", help="允许的铜层，可重复。默认 F.Cu、B.Cu")
    router.add_argument("--width", type=float, default=0.2, help="默认线宽 mm")
    router.add_argument("--width-for", action="append", default=[], metavar="NET=MM")
    router.add_argument("--gap", type=float, default=0.2, help="搜索间距 mm")
    router.add_argument("--grid", type=float, default=0.2, help="初始网格 mm")
    router.add_argument("--no-vias", action="store_true", help="禁止新增过孔")
    router.add_argument("--budget", type=int, default=16, help="最多尝试的焊盘对数，1 到 64")

    trials = sub.add_parser("trials", help="独立副本比较三种原生试修顺序")
    trials.add_argument("--board", type=Path, required=True)
    trials.add_argument("--out", type=Path, required=True)
    trials.add_argument("--engine", help="原生 CLI 路径")
    trials.add_argument("--budget", type=int, default=1, help="每种顺序最多尝试 1 到 8 次")
    design = sub.add_parser("design", help="嘉立创 EDA / KiCad 设计意图、手册检索与 PCB 对照")
    design.add_argument("--board", required=True, type=Path)
    design.add_argument("--after", type=Path)
    design.add_argument("--evidence", type=Path)
    design.add_argument("--after-evidence", type=Path)
    design.add_argument("--native-dir", type=Path)
    design.add_argument("--capture-receipt", type=Path)
    design.add_argument("--native-svg", action="store_true", help="用 KiCad CLI 生成各铜层原生图")
    design.add_argument("--intent", default="复核供电和接口", help="预期用途、接口和约束")
    design.add_argument("--manuals", type=Path, help="本地手册目录，文件名为大写型号.pdf")
    design.add_argument("--fetch", action="store_true", help="允许查询登记手册和受支持的 TI、ST 系列厂商手册")
    design.add_argument("--gguf", type=Path, help="可选本地模型文件")
    design.add_argument("--out", required=True, type=Path, help="新建离线 HTML")
    ph=sub.add_parser("physical",help="只读多层 PCB 与对象精细定位报告")
    ph.add_argument("--engine",choices=["kicad","easyeda"],required=True)
    ph.add_argument("--project",required=True)
    ph.add_argument("--evidence",help="KiCad 原生检查证据")
    ph.add_argument("--native-dir",help="EasyEDA 原生报告目录")
    ph.add_argument("--capture-receipt",help="EasyEDA 本地采集回执")
    ph.add_argument("--section",default="overview")
    ph.add_argument("--target",default="")
    ph.add_argument("--offset",type=int,default=0)
    ph.add_argument("--limit",type=int,default=32)
    ph.add_argument("--json",action="store_true")

    rrpt = sub.add_parser("repair-report", help="从保存的试修证据生成或重算详细 Markdown/JSON 报告")
    rrpt.add_argument("repair_dir")
    rrpt.add_argument("--json", action="store_true")
    rrpt.add_argument("--write", action="store_true", help="新建两个报告文件（不覆盖已存在文件）")

    ag = sub.add_parser("agent", help="本地 AI 工具接口，严格 JSON 请求和响应")
    ag.add_argument("--describe", action="store_true", help="输出机器可读工具契约")
    ag.add_argument("--workspace", help="操作方批准的工作目录")
    ag.add_argument("--request", default="-", help="工作目录内请求 JSON 文件，或 - 从 stdin")
    ag.add_argument("--journal", help="工作目录内可选本地学习 SQLite 日志")
    ag.add_argument("--kicad-engine", default="kicad-cli", help="操作方可信引擎，不从 AI 请求读取")
    ag.add_argument("--eda-engine", help="操作方可信原生 EDA 引擎路径")
    ag.add_argument("--enable-cgk-local-learning", action="store_true", help="允许本地 CGK 记录一致性学习")

    ef = sub.add_parser("eda-repair", help="在嘉立创离线副本上执行受约束线宽试修并重开复检")
    ef.add_argument("--project", required=True)
    ef.add_argument("--out", required=True, help="工程目录外的新目录")
    ef.add_argument("--engine")
    ef.add_argument("--max-attempts", type=int, default=4)

    fix = sub.add_parser("kicad-repair", help="在独立副本上自动试修线宽及独立丝印文字违规，真实引擎复检失败则回滚")
    fix.add_argument("--board", required=True)
    fix.add_argument("--out", required=True, help="工程目录外的新目录")
    fix.add_argument("--engine", default="kicad-cli")
    fix.add_argument("--max-attempts", type=int, default=16)

    kr = sub.add_parser("kicad-recheck", help="对比两次实际 KiCad 检查证据")
    kr.add_argument("--before", required=True)
    kr.add_argument("--after", required=True)
    kr.add_argument("--out", required=True, help="新 JSON 差异报告路径")

    tam = sub.add_parser("tamper", help="演示篡改检测：改一处再验一次")
    tam.add_argument("package", help="证据包路径")
    tam.add_argument(
        "--field",
        default="contested",
        choices=["material", "readings", "contested", "gaps"],
        help="改哪个字段",
    )

    sub.add_parser("frames", help="列出五个视角")

    cor = sub.add_parser("corpus", help="题库：批量采集与体检")
    cor_sub = cor.add_subparsers(dest="corpus_action", required=True)
    cor_sub.add_parser("check", help="体检：够不够 30 块、许可与标注齐不齐")
    cor_check = cor_sub.choices["check"]
    cor_check.add_argument("--manifest", default="corpus/corpus.json", help="题库清单路径")

    cor_collect = cor_sub.add_parser("collect", help="批量采集材料（不开编辑器）")
    cor_collect.add_argument("--manifest", default="corpus/corpus.json", help="题库清单路径")
    cor_collect.add_argument("--only", help="只采这一块（按 id）")
    cor_collect.add_argument(
        "--engine-dir",
        help="引擎数据目录：里面有 <id>/pcb-drc.json、sch-drc.json、netlist.json、"
        "stackup.json 就把它们一并收进题库（可选，不给就只采材料）",
    )
    cor_collect.add_argument("--json", action="store_true", help="以 JSON 输出")

    evaluate = cor_sub.add_parser("evaluate", help="关键项或结构基准评测")
    evaluate.add_argument("--manifest", default="corpus/corpus.json")
    evaluate.add_argument("--task", choices=["human", "single-device", "review-list"], default="human")
    evaluate.add_argument("--llm")
    evaluate.add_argument("--llm-model")
    evaluate.add_argument("--json", action="store_true")

    cor_diag = cor_sub.add_parser("diagnose", help="对题库逐块跑五视角（不开编辑器）")
    cor_diag.add_argument("--manifest", default="corpus/corpus.json", help="题库清单路径")
    cor_diag.add_argument("--max-rounds", type=int, default=3, help="最多几轮")
    cor_diag.add_argument("--json", action="store_true", help="以 JSON 输出")

    coll = sub.add_parser("collect", help="从编辑器取 DRC / 网表 / 叠层（自己管理会话）")
    coll.add_argument("--project", required=True, help=".eprj3 工程")
    coll.add_argument("--out", default="evidence", help="输出目录（默认 evidence/）")
    coll.add_argument(
        "--what",
        action="append",
        choices=["drc", "sch_drc", "netlist", "stackup"],
        help="只取这几样（可重复）。默认四样都取",
    )
    coll.add_argument("--engine", help="lceda-pro 可执行文件路径")
    coll.add_argument(
        "--visible", action="store_true", help="打开可见窗口（默认 headless）"
    )
    coll.add_argument("--json", action="store_true", help="以 JSON 输出")

    return parser


def cmd_read(args: argparse.Namespace) -> int:
    try:
        project = open_project(args.project)
    except ProjectError as exc:
        return fail(str(exc))

    from .material import build_material

    mat = build_material(project)
    if args.stackup:
        from .material import parse_stackup

        try:
            raw_stackup = read_json(args.stackup)
        except FileNotFoundError:
            return fail(f"叠层文件不存在：{args.stackup}")
        except json.JSONDecodeError as exc:
            return fail(f"叠层文件不是合法 JSON：{exc}")
        parsed = parse_stackup(raw_stackup)
        if parsed is None:
            return fail(
                f"认不出这份叠层数据：{args.stackup}（应来自 collect_stackup.js）"
            )
        mat.stackup = parsed

    if args.json:
        print(json.dumps({"project": project.as_dict(), "material": mat.as_text()},
                         ensure_ascii=False, indent=2))
    else:
        print(mat.as_text())
    return EXIT_OK


def cmd_check_layout(args: argparse.Namespace) -> int:
    """检查工程布局：清单与 pcb/、sch/ 是否在同一层。

    单列一个命令是因为这个错**值得单独查**：编辑器会返回 ok，采集会超时，
    症状指向「工程很大」或「编辑器卡了」，而真因只是目录错位。
    """
    from .layout import check_layout

    try:
        check = check_layout(Path(args.project))
    except OSError as exc:
        return fail(f"读不了工程路径：{exc}")

    print(check.render())
    # 布局不对给 INCOMPLETE 而不是失败：工程本身是好的，只是摆错了位置
    return EXIT_OK if check.ok else EXIT_INCOMPLETE


def cmd_diagnose(args: argparse.Namespace) -> int:
    from .diagnose import diagnose

    try:
        project = open_project(args.project)
    except ProjectError as exc:
        return fail(str(exc))

    findings: list[Finding] = []
    if args.findings:
        path = Path(args.findings)
        if not path.is_file():
            return fail(f"判词文件不存在 {path}")
        try:
            raw = read_json(path)
        except json.JSONDecodeError as exc:
            return fail(f"判词文件不是合法 JSON：{exc}")
        if not isinstance(raw, list):
            print("错误：判词文件顶层应为数组", file=sys.stderr)
            return EXIT_ENV
        from .material import _normalize_findings

        findings = _normalize_findings(raw)

    drc_reports: list = []
    if args.drc:
        try:
            from .material import designator_map

            # 判词里的 obj1 是 eprj3 图元 id，要先建 id->位号 表才能折成材料项名。
            designators = designator_map(project)
            for path in args.drc:
                drc_reports.append(load_any_result(path, designators))
        except DrcError as exc:
            return fail(str(exc))

    netlist = None
    if args.netlist:
        try:
            netlist = load_netlist(args.netlist, rust_preview=getattr(args, "rust_preview", False))
        except NetlistError as exc:
            return fail(str(exc))

    stackup = None
    if args.stackup:
        from .material import parse_stackup

        try:
            raw_stackup = read_json(args.stackup)
        except FileNotFoundError:
            return fail(f"叠层文件不存在：{args.stackup}")
        except json.JSONDecodeError as exc:
            return fail(f"叠层文件不是合法 JSON：{exc}")
        stackup = parse_stackup(raw_stackup)
        if stackup is None:
            return fail(
                f"认不出这份叠层数据：{args.stackup}（应来自 collect_stackup.js）"
            )

    llm_complete = None
    llm_model = ""
    llm_replay = None
    if args.llm_replay and args.llm:
        return fail("实时模型和回放只能选择一种", EXIT_USAGE)
    if args.llm_model and not args.llm:
        return fail("--llm-model 需要同时指定 --llm", EXIT_USAGE)
    if args.llm_replay:
        from .llm import LlmError, load_calls

        try:
            llm_replay = load_calls(args.llm_replay)
            if not llm_replay:
                raise LlmError("回放没有调用记录")
            llm_model = llm_replay[0].model
        except LlmError as exc:
            return fail(str(exc))
    elif args.llm:
        from .llm import LlmError, build_completion

        try:
            llm_complete, llm_model = build_completion(args.llm, args.llm_model)
        except LlmError as exc:
            return fail(str(exc))

    diagnosis, evidence = diagnose(
        project,
        findings=findings,
        drcs=drc_reports,
            netlist=netlist,
            stackup=stackup,
        llm_complete=llm_complete,
        llm_model=llm_model,
        llm_replay=llm_replay,
        max_rounds=max(1, args.rounds),
    )

    if args.out:
        out_path = Path(args.out)
    else:
        out_path = Path("evidence") / f"{project.name}.bs.json"
    if args.llm_replay and Path(args.llm_replay).resolve() == out_path.resolve():
        return fail("不能覆盖回放文件，请通过 --out 指定新证据路径", EXIT_USAGE)
    html_path = Path(args.html) if args.html else None
    if html_path and (html_path.suffix.lower() not in (".html", ".htm")
                      or html_path.resolve() == out_path.resolve()):
        return fail("报告须使用 .html 或 .htm，且不能与证据包同名", EXIT_USAGE)
    try:
        written = evidence.write(out_path)
        if html_path:
            from .html_report import write_html

            write_html(evidence, html_path)
    except OSError as exc:
        return fail(f"无法写入诊断文件：{exc}")

    if args.json:
        print(json.dumps(diagnosis.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(diagnosis.render())
        print()
        print(f"证据包：{written}")
        print(f"核验：bs verify {written}")
        if html_path:
            print(f"报告：{html_path}")

    # 引擎 DRC 不完整时不能退 0：那会把「没查完」当成「诊断成功」。
    if diagnosis.worker == "llm" and (
        diagnosis.llm_failed or diagnosis.failures or not diagnosis.reads
        or (llm_replay and len(llm_replay) != diagnosis.llm_calls)
    ):
        print("模型读数不完整，请检查证据包和回放轮数", file=sys.stderr)
        return EXIT_INCOMPLETE
    return EXIT_INCOMPLETE if not diagnosis.drc_complete else EXIT_OK


def cmd_drc(args: argparse.Namespace) -> int:
    designators = None
    if args.project:
        try:
            from .material import designator_map

            designators = designator_map(open_project(args.project))
        except ProjectError as exc:
            return fail(str(exc))

    try:
        report = load_any_result(args.result, designators)
    except DrcError as exc:
        return fail(str(exc))

    if args.json:
        print(json.dumps(report.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(report.render())
        if report.findings:
            print()
            for finding in report.findings[:20]:
                target = f" {finding.target}" if finding.target else ""
                message = f" — {finding.message}" if finding.message else ""
                print(f"  [{finding.severity}] {finding.rule}{target}{message}")
            if len(report.findings) > 20:
                print(f"  …还有 {len(report.findings) - 20} 条")

    return EXIT_OK if report.complete else EXIT_INCOMPLETE


def cmd_verify(args: argparse.Namespace) -> int:
    from .verify import TAMPERED, UNSUPPORTED, verify_evidence

    package = Path(args.package)
    if not package.is_file():
        return fail(f"证据包不存在 {package}")

    # Native engine evidence has a separate integrity schema, without pretending
    # to re-execute KiCad or authenticate engine provenance.
    from .kicad import SCHEMA as KICAD_SCHEMA, KiCadError, verify as verify_kicad
    try:
        payload = read_json(package)
        if isinstance(payload, dict) and payload.get("schema") == KICAD_SCHEMA:
            verify_kicad(payload)
            msg = {"status": "VERIFIED", "notes": ["原始报告、解析结果和摘要一致；未重跑引擎或认证来源"]}
            print(json.dumps(msg, ensure_ascii=False) if args.json else "核验结论：VERIFIED（保存记录一致，未重跑引擎）")
            return EXIT_OK
    except KiCadError as exc:
        return fail(str(exc), EXIT_TAMPERED)
    except (OSError, ValueError, TypeError):
        pass  # existing verifier handles malformed historical evidence
    result = verify_evidence(package)
    if args.json:
        print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(result.render())

    if result.status == TAMPERED:
        return EXIT_TAMPERED
    if result.status == UNSUPPORTED:
        return EXIT_ENV
    return EXIT_OK


def cmd_review(args: argparse.Namespace) -> int:
    from .review import make_review, render_review
    from .verify import verify_evidence

    try:
        payload = read_json(Path(args.package))
        from .kicad import SCHEMA as KICAD_SCHEMA, verify as verify_kicad, render as render_kicad
        if isinstance(payload, dict) and payload.get("schema") == KICAD_SCHEMA:
            try:
                verify_kicad(payload)
            except ValueError as exc:
                return fail(str(exc), EXIT_TAMPERED)
            print(json.dumps(payload["result"], ensure_ascii=False, indent=2) if args.json else render_kicad(payload))
            return EXIT_OK
        verified = verify_evidence(payload)
        if not verified.ok:
            return fail("证据回放未通过，拒绝生成定位报告", EXIT_TAMPERED)
        result = make_review(payload)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        return fail(f"无法读取或复核证据：{exc}")
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render_review(result))
    # A generated review is not a circuit pass. Retain incomplete DRC exit status.
    return EXIT_INCOMPLETE if result["coverage"]["drc"] == "incomplete" else EXIT_OK


def cmd_tamper(args: argparse.Namespace) -> int:
    from .verify import TAMPERED, verify_evidence

    """故意改一处再验，用来证明核验不是摆设。

    改动不落回原文件：读进来、在内存里改、写临时文件、验临时文件。
    """
    import tempfile

    package = Path(args.package)
    if not package.is_file():
        return fail(f"证据包不存在 {package}")

    payload = read_json(package)

    def flip():
        if args.field == "material":
            payload["material"] = payload.get("material", "") + " " if not str(
                payload.get("material", "")
            ).endswith(" ") else payload.get("material", "")[:-1]
        elif args.field == "readings":
            readings = payload.get("readings") or []
            if readings:
                readings[0]["figure"] = list(readings[0].get("figure", [])) + ["TAMPERED_ITEM"]
        elif args.field == "contested":
            payload["diagnosis"]["contested"] = list(payload["diagnosis"].get("contested", [])) + [
                "TAMPERED_ITEM"
            ]
        elif args.field == "gaps":
            payload["diagnosis"]["open_gaps"] = list(payload["diagnosis"].get("open_gaps", [])) + [
                "TAMPERED_GAP"
            ]
        return payload

    tampered = flip()
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "tampered.bs.json"
        target.write_text(json.dumps(tampered, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"已篡改字段：{args.field}")
        print()
        result = verify_evidence(target)
        print(result.render())

    return EXIT_TAMPERED if result.status == TAMPERED else EXIT_OK


def cmd_frames(_: argparse.Namespace) -> int:
    from .frames import BOARD_FRAMES

    for frame in BOARD_FRAMES:
        print(f"{frame.name}（{frame.principle}）")
        print(f"  看什么：{frame.figure_hint}")
        print(f"  退后：  {frame.ground_hint}")
        print(f"  要回答：{frame.question}")
        print()
    return EXIT_OK


def cmd_collect(args: argparse.Namespace) -> int:
    """从编辑器取数据。自己开会话、自己切画布、自己回读校验。"""
    from .engine import EngineError, collect

    project = Path(args.project)
    if not project.exists():
        return fail(f"路径不存在：{project.resolve()}")

    try:
        results = collect(
            project,
            Path(args.out),
            what=args.what,
            engine=args.engine,
            headless=not args.visible,
        )
    except EngineError as exc:
        return fail(str(exc))

    failed = [r for r in results if not r.ok]

    if args.json:
        print(json.dumps([r.as_dict() for r in results], ensure_ascii=False, indent=2))
    else:
        for r in results:
            mark = "ok" if r.ok else "失败"
            print(f"  [{mark}] {r.kind:8s} {r.detail}")
            if r.ok and r.path:
                print(f"           -> {r.path}")
        print()
        if failed:
            print(f"采集 {len(results)} 项，失败 {len(failed)} 项")
        else:
            print(f"采集 {len(results)} 项，全部成功")
            print()
            print("接着跑诊断：")
            flag_of = {
                "drc": "--drc",
                "sch_drc": "--drc",
                "netlist": "--netlist",
                "stackup": "--stackup",
            }
            flags = " ".join(
                f'{flag_of.get(r.kind, "--drc")} "{r.path}"'
                for r in results if r.ok and r.path
            )
            print(f'  bs diagnose --project "{project}" {flags}')

    return EXIT_OK if not failed else EXIT_INCOMPLETE


def cmd_corpus(args: argparse.Namespace) -> int:
    """题库：体检与批量采集。"""
    from .corpus import CorpusError, check_corpus, collect_board, load_corpus

    try:
        corpus = load_corpus(args.manifest)
    except CorpusError as exc:
        return fail(str(exc))

    if args.corpus_action == "check":
        check = check_corpus(corpus)
        print(check.render())
        return EXIT_OK if check.ready else EXIT_INCOMPLETE

    if args.corpus_action == "evaluate":
        from .evaluation import evaluate
        from .llm import LlmError

        try:
            data = evaluate(corpus, args.task, args.llm, args.llm_model)
        except (OSError, ValueError, CorpusError, LlmError) as exc:
            return fail(str(exc))
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print(f"{args.task} · 有效 {data['evaluated']} 块，跳过 {len(data['skipped'])} 块")
            if data["evaluated"]:
                print(data["micro"])
            else:
                print("没有可评测的标签，请先填写 labeled_by 与 key_items")
        return EXIT_OK if data["evaluated"] else EXIT_INCOMPLETE

    if args.corpus_action == "diagnose":
        from .corpus import diagnose_corpus

        diagnosis = diagnose_corpus(corpus, max_rounds=args.max_rounds)
        if args.json:
            print(
                json.dumps(
                    [b.as_dict() for b in diagnosis.boards],
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print(diagnosis.render())
        return EXIT_OK if not diagnosis.failed else EXIT_INCOMPLETE

    # collect
    targets = [e for e in corpus.entries if e.project]
    if args.only:
        targets = [e for e in corpus.entries if e.id == args.only]
        if not targets:
            return fail(f"题库里没有 id 为 {args.only} 的板", EXIT_USAGE)

    engine_root = Path(args.engine_dir) if args.engine_dir else None

    results = []
    for entry in targets:
        drc_files: list[Path] = []
        netlist_file = None
        stackup_file = None
        if engine_root:
            # 约定：<engine-dir>/<id>/ 下放 `bs collect` 的输出。
            #
            # 两套名字都认：`bs collect` 自己的命名是 pcb-drc.json / sch-drc.json，
            # 而题库内部搬进来之后叫 drc-0.json / drc-1.json。只认一套的话，
            # 「已经收进题库的板再采一次」会把判词丢掉——踩过。
            board_engine = engine_root / entry.id
            for name in ("pcb-drc.json", "sch-drc.json", "drc-0.json", "drc-1.json"):
                candidate = board_engine / name
                if candidate.is_file() and candidate not in drc_files:
                    drc_files.append(candidate)
            candidate = board_engine / "netlist.json"
            if candidate.is_file():
                netlist_file = candidate
            candidate = board_engine / "stackup.json"
            if candidate.is_file():
                stackup_file = candidate

        results.append(
            collect_board(
                corpus,
                entry,
                drc_files=drc_files or None,
                netlist_file=netlist_file,
                stackup_file=stackup_file,
            )
        )
    failed = [r for r in results if not r.ok]

    if args.json:
        print(json.dumps([r.as_dict() for r in results], ensure_ascii=False, indent=2))
    else:
        for r in results:
            mark = "ok" if r.ok else "失败"
            extra = f"{r.components} 器件 / {r.nets} 网络 / {r.material_chars} 字符"
            print(f"  [{mark}] {r.id}  {extra if r.ok else '；'.join(r.errors)}")
        print()
        print(f"采集 {len(results)} 块，成功 {len(results) - len(failed)}，失败 {len(failed)}")

    # 一块坏板不算整体失败，但要让退出码能反映「有没有全成」
    return EXIT_OK if not failed else EXIT_INCOMPLETE


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "design-studio":
        from .design_studio import create_teaching_project
        try:
            result = create_teaching_project(args.goal, Path(args.out), args.engine)
            print(json.dumps(result, ensure_ascii=False))
            return EXIT_OK if result["status"] == "teaching_preview" else EXIT_INCOMPLETE
        except (OSError, ValueError, TypeError, RuntimeError, KeyError) as exc:
            return fail(str(exc), EXIT_INCOMPLETE)

    if args.command == "preview-3d":
        from .preview3d import export_preview
        try:
            result = export_preview(Path(args.board), Path(args.out), args.engine, view=args.view)
            print(json.dumps(result, ensure_ascii=False))
            return EXIT_OK if result["status"] == "native_geometry_exported" else EXIT_INCOMPLETE
        except (OSError, ValueError, TypeError, RuntimeError, KeyError) as exc:
            return fail(str(exc), EXIT_INCOMPLETE)

    if args.command == "desktop":
        try:
            from .desktop import main as launch
        except ImportError:
            return fail('请安装桌面依赖：python -m pip install -e ".[desktop]"', EXIT_INCOMPLETE)
        return launch([args.project] if args.project else [])

    if args.command == "recheck":
        from .kicad import write_json_new
        from .recheck import compare_imported

        try:
            result = compare_imported(read_json(args.before), read_json(args.after))
            write_json_new(Path(args.out), result)
            print(f"导入判词不再出现 {len(result['no_longer_reported'])} 条，"
                  f"新增 {len(result['newly_reported'])} 条；不认证修复生效")
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            return fail(str(exc), EXIT_INCOMPLETE)
        return EXIT_OK

    if args.command == "agent":
        from .agent import Agent, AgentError, RESPONSE, describe
        import sqlite3

        request_id = None
        try:
            if args.describe:
                print(json.dumps(describe(), ensure_ascii=False))
                return EXIT_OK
            if not args.workspace:
                raise AgentError("需要操作方提供 --workspace")
            runner = Agent(Path(args.workspace), journal=args.journal, kicad_engine=args.kicad_engine,
                           eda_engine=args.eda_engine, allow_cgk_learning=args.enable_cgk_local_learning)
            if args.request == "-":
                raw = sys.stdin.read(65537)
            else:
                path = runner.path(args.request)
                if path.stat().st_size > 65536:
                    raise AgentError("请求超过 64 KiB")
                raw = path.read_text(encoding="utf-8-sig")
            if len(raw.encode("utf-8")) > 65536:
                raise AgentError("请求超过 64 KiB")
            def no_duplicates(pairs):
                result = {}
                for k, v in pairs:
                    if k in result:
                        raise AgentError("重复的 JSON 请求字段")
                    result[k] = v
                return result
            request = json.loads(raw, object_pairs_hook=no_duplicates)
            if isinstance(request, dict) and isinstance(request.get("id"), str):
                request_id = request["id"][:100]
            result = runner.execute(request)
            print(json.dumps(result, ensure_ascii=False, allow_nan=False))
            return EXIT_OK
        except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError, sqlite3.Error) as exc:
            result = {"schema": RESPONSE, "id": request_id, "status": "error", "message": str(exc),
                      "limits": "不将失败、缺失数据或未完成候选视为通过"}
            print(json.dumps(result, ensure_ascii=False))
            return EXIT_INCOMPLETE

    if args.command == "autoroute":
        from .router import route
        try:
            widths = {}
            for spec in args.width_for:
                name, sep, value = spec.rpartition("=")
                if not sep or not name or name in widths:
                    raise ValueError("请按 --width-for 网络名=毫米 指定唯一线宽")
                widths[name] = float(value)
            result = route(args.board, args.out, args.engine, layers=args.layer, plan_only=args.plan_only,
                           selected=args.net, widths=widths, width=args.width, gap=args.gap,
                           grid=args.grid, vias=not args.no_vias, budget=args.budget)
            print(json.dumps(result, ensure_ascii=False))
            return EXIT_INCOMPLETE if result.get("remaining") else EXIT_OK
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            return fail(str(exc), EXIT_INCOMPLETE)

    if args.command == "trials":
        from .trials import run
        try:
            print(json.dumps(run(args.board,args.out,args.engine,args.budget),ensure_ascii=False))
        except (OSError,RuntimeError,ValueError,KeyError,TypeError) as exc:
            return fail(str(exc),EXIT_INCOMPLETE)
        return EXIT_OK

    if args.command == "design":
        from .design import run_design
        try:
            run_design(args)
        except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
            return fail(str(exc), EXIT_INCOMPLETE)
        print(args.out)
        return EXIT_OK

    if args.command == "physical":
        from .physical import Physical,render_markdown
        try:
            phys=Physical(args.engine,Path(args.project),
                          evidence=Path(args.evidence) if args.evidence else None,
                          native=Path(args.native_dir) if args.native_dir else None,
                          receipt=Path(args.capture_receipt) if args.capture_receipt else None)
            result=phys.report() if args.section=="overview" and not args.target and args.offset==0 and 1<=args.limit<=100 else phys.query(args.section,args.target,args.offset,args.limit)
            print(json.dumps(result,ensure_ascii=False,allow_nan=False) if args.json else render_markdown(result))
        except (OSError,ValueError,RuntimeError,TypeError,KeyError,AttributeError) as exc:
            return fail(str(exc),EXIT_INCOMPLETE)
        return EXIT_OK

    if args.command == "repair-report":
        from .repair_report import build_report, render_markdown, write_report
        try:
            root=Path(args.repair_dir)
            result = write_report(root) if args.write else build_report(root,_human=not args.json)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print((root/"repair-report.md").read_text(encoding="utf-8") if args.write else render_markdown(result))
        except (OSError, ValueError, TypeError, KeyError) as exc:
            return fail(str(exc), EXIT_INCOMPLETE)
        return EXIT_OK

    if args.command == "eda-repair":
        from .eda_repair import easyeda_repair
        from .repair_report import write_report

        try:
            result = easyeda_repair(Path(args.project), Path(args.out), args.engine, args.max_attempts)
            write_report(Path(args.out))
            print(f"修复报告：{Path(args.out) / 'repair-report.md'}（另含 JSON）")
            print(f"离线试修副本：{result['candidate']}；候选接受 {result['accepted_count']}，"
                  f"回滚 {result['rolled_back_count']}，保存重开复检通过。原工程未修改。")
        except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
            return fail(str(exc), EXIT_INCOMPLETE)
        return EXIT_OK

    if args.command == "kicad-repair":
        from .repair import repair
        from .repair_report import write_report

        try:
            result = repair(Path(args.board), Path(args.out), args.engine, args.max_attempts)
            write_report(Path(args.out))
            print(f"修复报告：{Path(args.out) / 'repair-report.md'}（另含 JSON）")
            print(f"试修副本：{result['candidate']}；候选接受 {result['accepted_count']}，"
                  f"回滚 {result['rolled_back_count']}，剩余观察 {result['remaining_engine_observations']} 条")
            print("原工程未修改。请人工确认副本与设计意图。")
        except (OSError, ValueError, TypeError, KeyError) as exc:
            return fail(str(exc), EXIT_INCOMPLETE)
        return EXIT_OK

    if args.command in ("kicad-check", "kicad-recheck"):
        from .kicad import KiCadError, collect, recheck, render, write_json_new

        try:
            if args.command == "kicad-check":
                result = collect(Path(args.board), args.engine, args.timeout)
                print(render(result))
            else:
                result = recheck(read_json(args.before), read_json(args.after))
                print(f"观察项消失 {len(result['cleared_observations'])} 条，"
                      f"新增 {len(result['new_observations'])} 条，"
                      f"仍存在 {len(result['persisted_observations'])} 条")
                changes = result["route_record_changes"]
                print(f"源文件路径记录：网络变化 {len(changes['changed_assignments'])}，"
                      f"增 {len(changes['added'])}，删 {len(changes['removed'])}；不等于实际铜连接错误")
                print("未跟踪观察项：", len(result["untracked"]["before"]), "→", len(result["untracked"]["after"]))
            write_json_new(Path(args.out), result)
        except (KiCadError, OSError, ValueError, TypeError, KeyError) as exc:
            return fail(str(exc), EXIT_INCOMPLETE)
        return EXIT_OK

    if args.command == "benchmark":
        from .benchmark import command
        return command(args)

    if args.command in ("demo", "models", "compare"):
        from .quickstart import cmd_compare, cmd_models

        return cmd_models(args) if args.command == "models" else cmd_compare(args)

    handlers = {
        "read": cmd_read,
        "check-layout": cmd_check_layout,
        "diagnose": cmd_diagnose,
        "drc": cmd_drc,
        "verify": cmd_verify,
        "review": cmd_review,
        "tamper": cmd_tamper,
        "frames": cmd_frames,
        "collect": cmd_collect,
        "corpus": cmd_corpus,
    }
    handler = handlers.get(args.command)
    if handler is None:
        parser.print_help()
        return EXIT_USAGE
    return handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
