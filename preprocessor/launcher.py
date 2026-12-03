from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
import re
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from preprocessor.app.config import OUTPUT_ROOT
from preprocessor.app.pipeline import build_analysis_package, inspect_video_for_processing
from preprocessor.app.services.manifest import suggest_output_directory


def _slugify(value: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip())
    collapsed = re.sub(r"-{2,}", "-", normalized).strip("-._")
    return collapsed or "video"


def _prompt(message: str, *, default: str | None = None, allow_empty: bool = False) -> str:
    suffix = f" [{default}]" if default is not None else ""
    while True:
        value = input(f"{message}{suffix}: ").strip()
        if value:
            return value.strip('"')
        if default is not None:
            return default
        if allow_empty:
            return ""
        print("请输入有效内容。")


def _prompt_yes_no(message: str, *, default: bool) -> bool:
    default_text = "Y/n" if default else "y/N"
    while True:
        value = input(f"{message} [{default_text}]: ").strip().lower()
        if not value:
            return default
        if value in {"y", "yes", "1"}:
            return True
        if value in {"n", "no", "0"}:
            return False
        print("请输入 y 或 n。")


def _build_default_inspect_output(video_path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return (OUTPUT_ROOT / f"inspect-{stamp}-{_slugify(video_path.stem)}.json").resolve()


def _print_header() -> None:
    print("=" * 64)
    print("智摄本地预处理工具一键启动器")
    print("=" * 64)
    print("可执行操作：")
    print("1. inspect  读取视频信息并生成处理计划")
    print("2. build    直接生成标准分析包")
    print()


def _run_inspect(video_path: Path) -> int:
    task_type = _prompt("任务类型 reference / improve", default="reference")
    preset = _prompt("预设 default / reference / improve", default="reference")
    package_profile = _prompt(
        "上传档位 high_quality / standard_upload / minimal_upload",
        default="standard_upload",
    )
    tool_version = _prompt("工具版本", default="0.2.0")
    output_json = _prompt(
        "处理计划输出 JSON 路径",
        default=str(_build_default_inspect_output(video_path)),
    )

    summary = inspect_video_for_processing(
        input_path=video_path,
        task_type=task_type,
        preset_name=preset,
        package_profile_name=package_profile,
        tool_version=tool_version,
    )
    output_path = Path(output_json).expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(summary, ensure_ascii=False, indent=2)
    output_path.write_text(payload, encoding="utf-8")

    print()
    print("inspect 完成。")
    print(f"- 计划输出：{output_path}")
    print(f"- 预计片段数：{summary['plan']['estimated_segments']}")
    print(f"- 预计全局帧：{summary['plan']['estimated_global_frames']}")
    print(f"- 预计包体积：{summary['plan']['estimated_package_mb']} MB")
    if summary["plan"]["warnings"]:
        print("- 风险提示：")
        for item in summary["plan"]["warnings"]:
            print(f"  - {item}")
    print()
    return 0


def _run_build(video_path: Path) -> int:
    task_type = _prompt("任务类型 reference / improve", default="reference")
    preset = _prompt("预设 default / reference / improve", default="reference")
    package_profile = _prompt(
        "上传档位 high_quality / standard_upload / minimal_upload",
        default="standard_upload",
    )
    tool_version = _prompt("工具版本", default="0.2.0")
    default_output_dir = (OUTPUT_ROOT / suggest_output_directory(video_path)).resolve()
    output_dir = _prompt("分析包输出目录", default=str(default_output_dir))
    create_zip = _prompt_yes_no("是否额外生成 analysis_package.zip", default=True)
    transcript_file = _prompt("可选 transcript.txt 路径，直接回车跳过", allow_empty=True)

    summary = build_analysis_package(
        input_path=video_path,
        task_type=task_type,
        preset_name=preset,
        package_profile_name=package_profile,
        tool_version=tool_version,
        output_dir=output_dir,
        create_zip=create_zip,
        transcript_file=transcript_file or None,
    )

    print()
    print("build 完成。")
    print(f"- 分析包目录：{summary['output']['package_root']}")
    if summary["output"]["zip_path"]:
        print(f"- ZIP 文件：{summary['output']['zip_path']}")
    print(f"- 诊断日志：{summary['diagnostics_path']}")
    print(f"- Contact Sheet：{summary['contact_sheet_path']}")
    if summary["audio_path"]:
        print(f"- 音频导出：{summary['audio_path']}")
    if summary["transcript_path"]:
        print(f"- transcript：{summary['transcript_path']}")
    print(f"- 契约校验状态：{summary['contract_validation']['status']}")
    if summary["output"]["warnings"]:
        print("- 警告：")
        for item in summary["output"]["warnings"]:
            print(f"  - {item}")
    print()
    return 0


def main() -> int:
    _print_header()
    choice = _prompt("请选择操作 1 / 2", default="2")
    video_input = _prompt("请输入本地视频路径")
    video_path = Path(video_input).expanduser().resolve()
    if not video_path.exists():
        print(f"[launcher] error: 视频不存在 -> {video_path}")
        return 2

    try:
        if choice == "1":
            return _run_inspect(video_path)
        return _run_build(video_path)
    except Exception as exc:  # noqa: BLE001
        print(f"[launcher] error: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
