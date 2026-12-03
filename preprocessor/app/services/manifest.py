from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
from typing import Any
from zoneinfo import ZoneInfo

from preprocessor.app.config import PackageProfile, ProcessingPreset
from preprocessor.app.services.planner import ProcessingPlan
from preprocessor.app.services.video_probe import VideoProbeResult


def _slugify_file_stem(value: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9._-]+", "-", value.strip())
    collapsed = re.sub(r"-{2,}", "-", normalized).strip("-._")
    return collapsed or "video"


def suggest_output_directory(video_path: str | Path, timezone: str = "Asia/Shanghai") -> str:
    path = Path(video_path)
    stamp = datetime.now(ZoneInfo(timezone)).strftime("%Y%m%d-%H%M%S")
    return f"task-{stamp}-{_slugify_file_stem(path.stem)[:36]}"


def build_task_manifest_preview(
    *,
    task_type: str,
    video: VideoProbeResult,
    preset: ProcessingPreset,
    package_profile: PackageProfile,
    plan: ProcessingPlan,
    tool_version: str,
    timezone: str = "Asia/Shanghai",
    locale: str = "zh-CN",
) -> dict[str, Any]:
    generated_at = datetime.now(ZoneInfo(timezone)).isoformat()
    output_dir = suggest_output_directory(video.path, timezone=timezone)
    return {
        "task_id": f"local-{datetime.now(ZoneInfo(timezone)).strftime('%Y%m%d%H%M%S')}",
        "task_type": task_type,
        "package_name": f"{output_dir}_package",
        "video_name": video.file_name,
        "tool_version": tool_version,
        "contract_version": "photography-local-package/v1",
        "package_format_version": "1.0",
        "timezone": timezone,
        "locale": locale,
        "generated_at": generated_at,
        "processing_profile": {
            "preset": preset.name,
            "package_profile": package_profile.name,
        },
        "processing_plan": {
            "global_frame_interval_sec": plan.global_frame_interval_sec,
            "estimated_global_frames": plan.estimated_global_frames,
            "estimated_segments": plan.estimated_segments,
            "estimated_segment_keyframes": plan.estimated_segment_keyframes,
            "image_max_width": plan.image_max_width,
            "jpeg_quality": plan.jpeg_quality,
            "contact_sheet_columns": plan.contact_sheet_columns,
            "contact_sheet_thumbnails": plan.contact_sheet_thumbnails,
            "include_audio": plan.include_audio,
            "include_transcript": plan.include_transcript,
            "estimated_package_mb": round(plan.estimated_package_mb, 2),
            "size_budget_mb": plan.size_budget_mb,
        },
    }


def build_processing_summary(
    *,
    task_type: str,
    preset: ProcessingPreset,
    package_profile: PackageProfile,
    metadata: VideoProbeResult,
    plan: ProcessingPlan,
    tool_version: str,
) -> dict[str, Any]:
    return {
        "task_type": task_type,
        "preset": preset.to_dict(),
        "package_profile": package_profile.to_dict(),
        "metadata": metadata.to_debug_dict(),
        "plan": plan.to_dict(),
        "manifest_preview": build_task_manifest_preview(
            task_type=task_type,
            video=metadata,
            preset=preset,
            package_profile=package_profile,
            plan=plan,
            tool_version=tool_version,
        ),
        "expected_package_contract": {
            "contract_version": "photography-local-package/v1",
            "required_core_files": [
                "task_manifest.json",
                "metadata.json",
                "contact_sheet.jpg 或至少一张 frames/*.jpg",
            ],
            "optional_files": [
                "segments.json",
                "transcript.txt",
                "audio.m4a / audio.mp3 / audio.wav",
            ],
        },
    }
