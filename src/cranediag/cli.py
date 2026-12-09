"""Local-only command entry point."""
import argparse
import json
import logging
from pathlib import Path

import cantools
from cantools.errors import Error as CantoolsError
import yaml

from . import capture, demo, dm1, profile, traffic, uds
from .editions import EDITIONS
from .replay import replay
from .reporting import export
from .storage import read_report
from .timing import inspect_timing


def parser():
    p = argparse.ArgumentParser(description="CraneDiag：离线 CAN 日志诊断（DEMO）")
    cmd = p.add_subparsers(dest="command", required=True)
    create = cmd.add_parser("demo", help="生成合成样例")
    gen = create.add_subparsers(dest="demo_command", required=True).add_parser("generate")
    gen.add_argument("--out", type=Path, required=True)
    gen.add_argument("--profile", type=Path, default=Path("profiles/demo"))
    diag = cmd.add_parser("diagnose", help="离线诊断并导出 HTML/JSON")
    diag.add_argument("--profile", type=Path, required=True)
    diag.add_argument("--log", type=Path, required=True)
    diag.add_argument("--out", type=Path, required=True)
    diag.add_argument("--software-version")
    diag.add_argument("--rule-set", help="配置 rules 目录中的规则集 YAML 文件名")
    inspect = cmd.add_parser("inspect-report", help="校验并读取版本化离线 JSON 报告")
    inspect.add_argument("--input", type=Path, required=True)
    traffic_args = cmd.add_parser("inspect-traffic", help="统计日志中的 CAN 帧与观测间隔")
    traffic_args.set_defaults(inspector=traffic.inspect_traffic, limit=None)
    traffic_args.add_argument("--log", type=Path, required=True)
    check = cmd.add_parser("inspect-timing", help="按配置核验日志中的报文间隔")
    check.set_defaults(inspector=inspect_timing, limit=None)
    check.add_argument("--log", type=Path, required=True)
    check.add_argument("--policy", type=Path, required=True)
    for name, reader in (("dm1", dm1.inspect_dm1), ("dm2", dm1.inspect_dm2), ("uds", uds.inspect_uds)):
        protocol = cmd.add_parser(f"inspect-{name}", help=f"离线读取 {name.upper()} 并输出 JSON")
        protocol.set_defaults(inspector=reader)
        protocol.add_argument("--log", type=Path, required=True)
        protocol.add_argument("--limit", type=int, help="事件预览上限")
        if name == "uds":
            protocol.add_argument("--request-id", type=lambda value: int(value, 0), required=True)
            protocol.add_argument("--response-id", type=lambda value: int(value, 0), required=True)
            protocol.add_argument("--extended", action="store_true", help="使用 29 位 CAN ID")
    acquisition = cmd.add_parser("capture", help="枚举并录制 DEMO 虚拟 CAN")
    source = acquisition.add_subparsers(dest="capture_command", required=True)
    source.add_parser("list", help="列出可用的采集来源")
    record = source.add_parser("demo", help="录制内置双通道虚拟样例")
    record.add_argument("--out", type=Path, required=True)
    record.add_argument("--case", choices=demo.CASES, default="abnormal")
    gui = cmd.add_parser("gui", help="打开桌面诊断工作台")
    gui.add_argument("--profile", type=Path, default=Path("profiles/demo"))
    gui.add_argument("--edition", choices=EDITIONS, default="engineering")
    return p


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    args = parser().parse_args(argv)
    if hasattr(args, "inspector"):
        options = {} if args.limit is None else {"limit": args.limit}
        if args.command == "inspect-uds":
            options.update(request_id=args.request_id, response_id=args.response_id, extended=args.extended)
        if args.command == "inspect-timing":
            options["policy"] = args.policy
        try:
            data = args.inspector(args.log, **options)
        except ValueError as exc:
            logging.error("日志或参数无效：%s", exc)
            return 2
        except Exception as exc:
            logging.error("日志读取失败 (%s)：%s", type(exc).__name__, exc)
            return 3
        print(json.dumps(data, indent=2, allow_nan=False))
        return 0
    if args.command == "capture":
        if args.capture_command == "list":
            print(json.dumps(capture.inputs()))
            return 0
        try:
            result = capture.record_demo(args.out, case=args.case)
        except ValueError as exc:
            logging.error("采集参数无效：%s", exc)
            return 2
        except Exception as exc:
            logging.error("录制失败 (%s)：%s", type(exc).__name__, exc)
            return 3
        print(json.dumps({**result.summary, "report": str(result.report),
                          "log": str(result.log) if result.log else None}))
        return 0 if result.summary["state"] == "COMPLETE" else 3
    if args.command == "inspect-report":
        try:
            data = read_report(args.input)
        except (OSError, ValueError, RecursionError) as exc:
            logging.error("报告读取失败：%s", exc)
            return 2
        print(json.dumps(data, ensure_ascii=True, indent=2, allow_nan=False))
        return 0
    if args.command == "gui":
        try:
            from .desktop import launch
        except ImportError as exc:
            logging.error('图形组件未安装：%s；请安装 ".[gui]"。', exc)
            return 2
        return launch(args.profile, edition=EDITIONS[args.edition])
    try:
        config = profile.load(args.profile, rule_set=getattr(args, "rule_set", None))
    except (OSError, ValueError, TypeError, AttributeError, yaml.YAMLError,
            cantools.database.UnsupportedDatabaseFormatError, CantoolsError) as exc:
        logging.error("输入或配置不正确：%s", exc)
        return 2
    try:
        if args.command == "demo":
            demo.generate(args.out, args.profile)
        else:
            export(args.out, replay(args.log, config, args.software_version))
        logging.info("输出目录：%s", args.out)
        return 0
    except ValueError as exc:
        logging.error("输入不正确：%s", exc)
        return 2
    except Exception as exc:
        logging.error("处理失败 (%s)：%s", type(exc).__name__, exc)
        return 3
