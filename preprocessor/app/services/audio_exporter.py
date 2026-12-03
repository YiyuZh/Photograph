from __future__ import annotations

from pathlib import Path

from preprocessor.app.services.ffmpeg_runner import run_command
from preprocessor.app.services.planner import ProcessingPlan


def export_optional_audio(
    *,
    video_path: str | Path,
    package_root: Path,
    plan: ProcessingPlan,
    ffmpeg_bin: str = "ffmpeg",
) -> Path | None:
    if not plan.include_audio:
        return None

    output_path = package_root / "audio.m4a"
    command = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-c:a",
        "aac",
        "-b:a",
        "64k",
        str(output_path),
    ]
    run_command(
        command,
        missing_binary_message="FFMPEG_NOT_FOUND: 请先安装 ffmpeg 并确保命令可执行。",
        failure_prefix="AUDIO_EXPORT_FAILED",
    )
    if not output_path.exists():
        raise RuntimeError("AUDIO_EXPORT_EMPTY: ffmpeg 已执行，但没有导出任何音频文件。")
    return output_path
