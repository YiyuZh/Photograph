from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from preprocessor.app.services.ffmpeg_runner import run_command
from preprocessor.app.services.planner import ProcessingPlan
from preprocessor.app.services.video_probe import VideoProbeResult


@dataclass(frozen=True, slots=True)
class ExtractedFrame:
    index: int
    timestamp_sec: float
    file_name: str
    relative_path: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def extract_global_frames(
    *,
    video_path: str | Path,
    output_dir: Path,
    metadata: VideoProbeResult,
    plan: ProcessingPlan,
    ffmpeg_bin: str = "ffmpeg",
) -> list[ExtractedFrame]:
    output_dir.mkdir(parents=True, exist_ok=True)
    output_pattern = output_dir / "frame_%04d.jpg"
    filter_chain = (
        f"fps=1/{plan.global_frame_interval_sec},"
        f"scale={plan.image_max_width}:-2:force_original_aspect_ratio=decrease"
    )
    command = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(video_path),
        "-vf",
        filter_chain,
        "-frames:v",
        str(plan.estimated_global_frames),
        "-q:v",
        "3",
        str(output_pattern),
    ]
    run_command(
        command,
        missing_binary_message="FFMPEG_NOT_FOUND: 请先安装 ffmpeg 并确保命令可执行。",
        failure_prefix="FRAME_EXTRACTION_FAILED",
    )

    files = sorted(output_dir.glob("frame_*.jpg"))
    if not files:
        raise RuntimeError("FRAME_EXTRACTION_EMPTY: ffmpeg 已执行，但没有导出任何全局关键帧。")

    frames: list[ExtractedFrame] = []
    for index, file_path in enumerate(files, start=1):
        timestamp_sec = min(metadata.duration_sec, round((index - 1) * plan.global_frame_interval_sec, 3))
        frames.append(
            ExtractedFrame(
                index=index,
                timestamp_sec=timestamp_sec,
                file_name=file_path.name,
                relative_path=f"frames/{file_path.name}",
            )
        )
    return frames
