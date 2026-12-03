from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from pathlib import Path
import re
from typing import Any

from preprocessor.app.config import ProcessingPreset
from preprocessor.app.services.ffmpeg_runner import run_command
from preprocessor.app.services.planner import ProcessingPlan
from preprocessor.app.services.video_probe import VideoProbeResult


SCENE_THRESHOLD = {
    "low": 0.48,
    "standard": 0.36,
    "high": 0.24,
}

PTS_TIME_PATTERN = re.compile(r"pts_time:(?P<time>\d+(?:\.\d+)?)")


@dataclass(frozen=True, slots=True)
class DetectedSegment:
    segment_index: int
    start_sec: float
    end_sec: float
    duration_sec: float
    title: str
    summary: str
    detection_source: str
    keyframe_path: str | None = None
    keyframe_timestamp_sec: float | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        if self.keyframe_path is None:
            payload.pop("keyframe_path")
        if self.keyframe_timestamp_sec is None:
            payload.pop("keyframe_timestamp_sec")
        return payload


def _fallback_segments(metadata: VideoProbeResult, plan: ProcessingPlan) -> list[DetectedSegment]:
    segment_count = max(1, plan.estimated_segments)
    step = metadata.duration_sec / segment_count
    segments: list[DetectedSegment] = []
    start = 0.0
    for index in range(segment_count):
        end = metadata.duration_sec if index == segment_count - 1 else min(metadata.duration_sec, round((index + 1) * step, 3))
        duration = max(0.001, round(end - start, 3))
        segments.append(
            DetectedSegment(
                segment_index=index,
                start_sec=round(start, 3),
                end_sec=round(end, 3),
                duration_sec=duration,
                title=f"Segment {index + 1:02d}",
                summary=f"Fallback segment generated from target duration ~{plan.min_segment_duration_sec:.1f}s+",
                detection_source="duration_fallback",
            )
        )
        start = end
    return segments


def _parse_scene_timestamps(stderr_text: str, *, duration_sec: float) -> list[float]:
    found = []
    for match in PTS_TIME_PATTERN.finditer(stderr_text):
        timestamp = float(match.group("time"))
        if 0 < timestamp < duration_sec:
            found.append(round(timestamp, 3))
    return sorted(set(found))


def _merge_short_segments(segments: list[DetectedSegment], *, merge_under_sec: float, min_duration_sec: float) -> list[DetectedSegment]:
    return [
        replace(item, segment_index=index, title=f"Segment {index + 1:02d}")
        for index, item in enumerate(segments)
    ]


def _combine_segments(left: DetectedSegment, right: DetectedSegment, *, reason: str) -> DetectedSegment:
    return DetectedSegment(
        segment_index=left.segment_index,
        start_sec=left.start_sec,
        end_sec=right.end_sec,
        duration_sec=round(right.end_sec - left.start_sec, 3),
        title=left.title,
        summary=f"Merged segments ({reason}) around {left.start_sec:.2f}s - {right.end_sec:.2f}s",
        detection_source=left.detection_source,
    )


def _choose_merge_side(segments: list[DetectedSegment], *, index: int, target_segment_seconds: float) -> str | None:
    candidates: list[tuple[float, int, str]] = []
    current = segments[index]
    if index > 0:
        merged_duration = segments[index - 1].duration_sec + current.duration_sec
        candidates.append((abs(merged_duration - target_segment_seconds), 0, "left"))
    if index < len(segments) - 1:
        merged_duration = current.duration_sec + segments[index + 1].duration_sec
        candidates.append((abs(merged_duration - target_segment_seconds), 1, "right"))
    if not candidates:
        return None
    candidates.sort()
    return candidates[0][2]


def _merge_segments_toward_target(
    segments: list[DetectedSegment],
    *,
    merge_under_sec: float,
    min_duration_sec: float,
    target_segment_seconds: float,
) -> tuple[list[DetectedSegment], dict[str, Any]]:
    merged = list(segments)
    diagnostics: dict[str, Any] = {
        "pre_merge_segment_count": len(segments),
        "merge_actions": [],
    }

    changed = True
    while changed and len(merged) > 1:
        changed = False
        for index, segment in enumerate(list(merged)):
            if segment.duration_sec >= merge_under_sec:
                continue
            side = _choose_merge_side(merged, index=index, target_segment_seconds=target_segment_seconds)
            if side == "left":
                combined = _combine_segments(merged[index - 1], merged[index], reason="merge_short_segments_under_sec")
                diagnostics["merge_actions"].append(
                    {
                        "type": "merge_short",
                        "segment_index": segment.segment_index,
                        "direction": "left",
                        "target_segment_seconds": target_segment_seconds,
                    }
                )
                merged[index - 1 : index + 1] = [combined]
                changed = True
                break
            if side == "right":
                combined = _combine_segments(merged[index], merged[index + 1], reason="merge_short_segments_under_sec")
                diagnostics["merge_actions"].append(
                    {
                        "type": "merge_short",
                        "segment_index": segment.segment_index,
                        "direction": "right",
                        "target_segment_seconds": target_segment_seconds,
                    }
                )
                merged[index : index + 2] = [combined]
                changed = True
                break

    while len(merged) > 1 and merged[0].duration_sec < min_duration_sec:
        merged[:2] = [_combine_segments(merged[0], merged[1], reason="head_below_min_segment_duration")]
        diagnostics["merge_actions"].append(
            {
                "type": "merge_edge",
                "segment_index": 0,
                "direction": "right",
                "target_segment_seconds": target_segment_seconds,
            }
        )

    while len(merged) > 1 and merged[-1].duration_sec < min_duration_sec:
        merged[-2:] = [_combine_segments(merged[-2], merged[-1], reason="tail_below_min_segment_duration")]
        diagnostics["merge_actions"].append(
            {
                "type": "merge_edge",
                "segment_index": len(merged) - 1,
                "direction": "left",
                "target_segment_seconds": target_segment_seconds,
            }
        )

    merged = _merge_short_segments(
        merged,
        merge_under_sec=merge_under_sec,
        min_duration_sec=min_duration_sec,
    )
    diagnostics["post_merge_segment_count"] = len(merged)
    return merged, diagnostics


def detect_segments(
    *,
    video_path: str | Path,
    metadata: VideoProbeResult,
    preset: ProcessingPreset,
    plan: ProcessingPlan,
    ffmpeg_bin: str = "ffmpeg",
    diagnostics_out: dict[str, Any] | None = None,
) -> tuple[list[DetectedSegment], list[str]]:
    threshold = SCENE_THRESHOLD[preset.scene_sensitivity]
    command = [
        ffmpeg_bin,
        "-hide_banner",
        "-i",
        str(video_path),
        "-filter:v",
        f"select='gt(scene,{threshold})',showinfo",
        "-f",
        "null",
        "-",
    ]

    warnings: list[str] = []
    if diagnostics_out is not None:
        diagnostics_out.clear()
        diagnostics_out.update(
            {
                "scene_threshold": threshold,
                "raw_cut_count": 0,
                "pre_merge_segment_count": 0,
                "post_merge_segment_count": 0,
                "duration_fallback_triggered": False,
                "duration_fallback_reason": None,
                "merge_actions": [],
            }
        )
    try:
        result = run_command(
            command,
            missing_binary_message="FFMPEG_NOT_FOUND: 请先安装 ffmpeg 并确保命令可执行。",
            failure_prefix="SCENE_DETECTION_FAILED",
        )
        timestamps = _parse_scene_timestamps(result.stderr, duration_sec=metadata.duration_sec)
    except RuntimeError:
        warnings.append("镜头切分失败，已回退到按目标时长生成片段。")
        if diagnostics_out is not None:
            diagnostics_out["duration_fallback_triggered"] = True
            diagnostics_out["duration_fallback_reason"] = "scene_detection_failed"
        return _fallback_segments(metadata, plan), warnings

    if diagnostics_out is not None:
        diagnostics_out["raw_cut_count"] = len(timestamps)

    if not timestamps:
        warnings.append("没有检测到明显镜头切点，已回退到按目标时长生成片段。")
        if diagnostics_out is not None:
            diagnostics_out["duration_fallback_triggered"] = True
            diagnostics_out["duration_fallback_reason"] = "no_scene_cut_detected"
        return _fallback_segments(metadata, plan), warnings

    boundaries = [0.0, *timestamps, round(metadata.duration_sec, 3)]
    raw_segments: list[DetectedSegment] = []
    for index in range(len(boundaries) - 1):
        start = round(boundaries[index], 3)
        end = round(boundaries[index + 1], 3)
        if end <= start:
            continue
        raw_segments.append(
            DetectedSegment(
                segment_index=index,
                start_sec=start,
                end_sec=end,
                duration_sec=round(end - start, 3),
                title=f"Segment {index + 1:02d}",
                summary=f"Scene-derived segment around {start:.2f}s - {end:.2f}s",
                detection_source="scene_detect",
            )
        )

    if not raw_segments:
        warnings.append("镜头切分结果为空，已回退到按目标时长生成片段。")
        if diagnostics_out is not None:
            diagnostics_out["duration_fallback_triggered"] = True
            diagnostics_out["duration_fallback_reason"] = "empty_scene_segments"
        return _fallback_segments(metadata, plan), warnings

    if len(raw_segments) > max(48, plan.estimated_segments * 3):
        warnings.append("镜头切分过碎，已回退到按目标时长生成片段。")
        if diagnostics_out is not None:
            diagnostics_out["duration_fallback_triggered"] = True
            diagnostics_out["duration_fallback_reason"] = "raw_segments_too_fragmented"
        return _fallback_segments(metadata, plan), warnings

    merged, merge_diagnostics = _merge_segments_toward_target(
        raw_segments,
        merge_under_sec=plan.merge_short_segments_under_sec,
        min_duration_sec=plan.min_segment_duration_sec,
        target_segment_seconds=preset.target_segment_seconds,
    )
    if diagnostics_out is not None:
        diagnostics_out["pre_merge_segment_count"] = merge_diagnostics["pre_merge_segment_count"]
        diagnostics_out["post_merge_segment_count"] = merge_diagnostics["post_merge_segment_count"]
        diagnostics_out["merge_actions"] = merge_diagnostics["merge_actions"]
    if len(merged) > max(36, plan.estimated_segments * 2):
        warnings.append("镜头切分在合并后仍然过碎，已回退到按目标时长生成片段。")
        if diagnostics_out is not None:
            diagnostics_out["duration_fallback_triggered"] = True
            diagnostics_out["duration_fallback_reason"] = "post_merge_segments_too_fragmented"
        return _fallback_segments(metadata, plan), warnings
    return merged, warnings
