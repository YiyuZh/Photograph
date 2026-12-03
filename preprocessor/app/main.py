from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from preprocessor.app.pipeline import build_analysis_package, inspect_video_for_processing


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="photography-preprocessor", description="智摄本地预处理工具")
    subparsers = parser.add_subparsers(dest="command", required=True)

    inspect_parser = subparsers.add_parser("inspect", help="读取视频元信息并生成 dry-run 处理计划")
    inspect_parser.add_argument("--input", required=True, help="本地视频文件路径")
    inspect_parser.add_argument("--task-type", default="reference", choices=["reference", "improve"])
    inspect_parser.add_argument("--preset", default="default", choices=["default", "reference", "improve"])
    inspect_parser.add_argument(
        "--package-profile",
        default="standard_upload",
        choices=["high_quality", "standard_upload", "minimal_upload"],
    )
    inspect_parser.add_argument("--tool-version", default="0.2.0")
    inspect_parser.add_argument("--output-json", help="可选：把处理计划写入 JSON 文件")

    build_parser = subparsers.add_parser("build", help="执行本地预处理并输出标准分析包目录")
    build_parser.add_argument("--input", required=True, help="本地视频文件路径")
    build_parser.add_argument("--task-type", default="reference", choices=["reference", "improve"])
    build_parser.add_argument("--preset", default="default", choices=["default", "reference", "improve"])
    build_parser.add_argument(
        "--package-profile",
        default="standard_upload",
        choices=["high_quality", "standard_upload", "minimal_upload"],
    )
    build_parser.add_argument("--tool-version", default="0.2.0")
    build_parser.add_argument("--output-dir", help="可选：指定输出目录")
    build_parser.add_argument("--zip", action="store_true", help="是否额外生成 analysis_package.zip")
    build_parser.add_argument("--transcript-file", help="可选：导入外部 transcript.txt")
    return parser


def _run_inspect(args: argparse.Namespace) -> int:
    summary = inspect_video_for_processing(
        input_path=args.input,
        task_type=args.task_type,
        preset_name=args.preset,
        package_profile_name=args.package_profile,
        tool_version=args.tool_version,
    )

    payload = json.dumps(summary, ensure_ascii=False, indent=2)
    print(payload)

    if args.output_json:
        output_path = Path(args.output_json).expanduser().resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(payload, encoding="utf-8")
        print(f"\n[preprocessor] processing plan saved to {output_path}")
    return 0


def _run_build(args: argparse.Namespace) -> int:
    summary = build_analysis_package(
        input_path=args.input,
        task_type=args.task_type,
        preset_name=args.preset,
        package_profile_name=args.package_profile,
        tool_version=args.tool_version,
        output_dir=args.output_dir,
        create_zip=args.zip,
        transcript_file=args.transcript_file,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "inspect":
            return _run_inspect(args)
        if args.command == "build":
            return _run_build(args)
    except Exception as exc:  # noqa: BLE001
        print(f"[preprocessor] error: {exc}", file=sys.stderr)
        return 2
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
