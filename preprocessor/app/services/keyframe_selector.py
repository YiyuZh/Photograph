from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path
from typing import Any

from preprocessor.app.services.ffmpeg_runner import run_command
from preprocessor.app.services.planner import ProcessingPlan
from preprocessor.app.services.scene_detector import DetectedSegment


def _segment_midpoint(segment: DetectedSegment) -> float:
    return round(segment.start_sec + (segment.duration_sec / 2), 3)


def _build_sampling_parameters(segment: DetectedSegment) -> tuple[int, float]:
    candidate_frames = min(12, max(4, math.ceil(segment.duration_sec / 1.5)))
    sample_fps = max(0.5, candidate_frames / max(segment.duration_sec, 0.001))
    return candidate_frames, round(sample_fps, 4)


def _append_segment_diagnostics(
    diagnostics_sink: list[dict[str, Any]] | None,
    *,
    segment: DetectedSegment,
    strategy: str,
    candidate_frames: int,
    sample_fps: float,
    keyframe_path: str,
    keyframe_timestamp_sec: float,
) -> None:
    if diagnostics_sink is None:
        return
    diagnostics_sink.append(
        {
            "segment_index": segment.segment_index,
            "strategy": strategy,
            "candidate_frames": candidate_frames,
            "sample_fps": sample_fps,
            "keyframe_path": keyframe_path,
            "keyframe_timestamp_sec": keyframe_timestamp_sec,
        }
    )


def _extract_with_thumbnail_filter(
    *,
    video_path: str | Path,
    segment: DetectedSegment,
    output_path: Path,
    plan: ProcessingPlan,
    candidate_frames: int,
    sample_fps: float,
    ffmpeg_bin: str,
) -> None:
    command = [
        ffmpeg_bin,
        "-y",
        "-ss",
        f"{segment.start_sec:.3f}",
        "-t",
        f"{segment.duration_sec:.3f}",
        "-i",
        str(video_path),
        "-vf",
        (
            f"fps={sample_fps},"
            f"thumbnail={candidate_frames},"
            f"scale={plan.image_max_width}:-2:force_original_aspect_ratio=decrease"
        ),
        "-frames:v",
        "1",
        "-q:v",
        "3",
        str(output_path),
    ]
    run_command(
        command,
        missing_binary_message="FFMPEG_NOT_FOUND: 请先安装 ffmpeg 并确保命令可执行。",
        failure_prefix="SEGMENT_KEYFRAME_EXTRACTION_FAILED",
    )


def _extract_with_midpoint_fallback(
    *,
    video_path: str | Path,
    segment: DetectedSegment,
    output_path: Path,
    plan: ProcessingPlan,
    ffmpeg_bin: str,
) -> float:
    midpoint = _segment_midpoint(segment)
    command = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(video_path),
        "-ss",
        f"{midpoint:.3f}",
        "-frames:v",
        "1",
        "-vf",
        f"scale={plan.image_max_width}:-2:force_original_aspect_ratio=decrease",
        "-q:v",
        "3",
        str(output_path),
    ]
    run_command(
        command,
        missing_binary_message="FFMPEG_NOT_FOUND: 请先安装 ffmpeg 并确保命令可执行。",
        failure_prefix="SEGMENT_KEYFRAME_EXTRACTION_FAILED",
    )
    return midpoint


def extract_segment_keyframes(
    *,
    video_path: str | Path,
    output_dir: Path,
    segments: list[DetectedSegment],
    plan: ProcessingPlan,
    ffmpeg_bin: str = "ffmpeg",
    diagnostics_sink: list[dict[str, Any]] | None = None,
) -> list[DetectedSegment]:
    output_dir.mkdir(parents=True, exist_ok=True)
    updated_segments: list[DetectedSegment] = []

    for segment in segments:
        candidate_frames, sample_fps = _build_sampling_parameters(segment)
        file_name = f"seg_{segment.segment_index:03d}_01.jpg"
        output_path = output_dir / file_name
        strategy = "segment_thumbnail_filter"
        timestamp_sec = _segment_midpoint(segment)
        try:
            _extract_with_thumbnail_filter(
                video_path=video_path,
                segment=segment,
                output_path=output_path,
                plan=plan,
                candidate_frames=candidate_frames,
                sample_fps=sample_fps,
                ffmpeg_bin=ffmpeg_bin,
            )
            if not output_path.exists():
                raise RuntimeError("SEGMENT_KEYFRAME_THUMBNAIL_EMPTY")
        except RuntimeError as exc:
            if str(exc).startswith("FFMPEG_NOT_FOUND"):
                raise
            output_path.unlink(missing_ok=True)
            strategy = "midpoint_fallback"
            timestamp_sec = _extract_with_midpoint_fallback(
                video_path=video_path,
                segment=segment,
                output_path=output_path,
                plan=plan,
                ffmpeg_bin=ffmpeg_bin,
            )

        if not output_path.exists():
            raise RuntimeError(f"SEGMENT_KEYFRAME_MISSING: {output_path.name}")

        keyframe_path = f"segment_keyframes/{file_name}"
        summary_suffix = (
            f"Representative keyframe selected via {strategy} "
            f"(candidate_frames={candidate_frames}, sample_fps={sample_fps})."
        )
        updated_summary = (
            f"{segment.summary} {summary_suffix}".strip()
            if segment.summary
            else summary_suffix
        )
        _append_segment_diagnostics(
            diagnostics_sink,
            segment=segment,
            strategy=strategy,
            candidate_frames=candidate_frames,
            sample_fps=sample_fps,
            keyframe_path=keyframe_path,
            keyframe_timestamp_sec=timestamp_sec,
        )
        updated_segments.append(
            replace(
                segment,
                summary=updated_summary,
                keyframe_path=keyframe_path,
                keyframe_timestamp_sec=timestamp_sec,
            )
        )

    return updated_segments
