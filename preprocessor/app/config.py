from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


PREPROCESSOR_ROOT = Path(__file__).resolve().parents[1]
PRESETS_DIR = PREPROCESSOR_ROOT / "presets"
OUTPUT_ROOT = PREPROCESSOR_ROOT / "output"
ALLOWED_TASK_TYPES = {"reference", "improve"}
ALLOWED_SENSITIVITY = {"low", "standard", "high"}


@dataclass(slots=True)
class ProcessingPreset:
    name: str
    scene_sensitivity: str
    base_frame_interval_sec: float
    min_frame_interval_sec: float
    max_global_frames: int
    target_segment_seconds: float
    min_segment_duration_sec: float
    merge_short_segments_under_sec: float
    segment_keyframes_per_segment: int
    contact_sheet_columns: int
    preferred_preview: str
    include_audio: bool
    include_transcript: bool
    image_max_width: int
    jpeg_quality: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class PackageProfile:
    name: str
    size_budget_mb: int
    max_global_frames_cap: int
    max_contact_sheet_frames: int
    max_segment_keyframes_total: int
    image_width_cap: int
    jpeg_quality_cap: int
    include_audio: bool
    include_transcript: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


PACKAGE_PROFILES: dict[str, PackageProfile] = {
    "high_quality": PackageProfile(
        name="high_quality",
        size_budget_mb=220,
        max_global_frames_cap=30,
        max_contact_sheet_frames=20,
        max_segment_keyframes_total=24,
        image_width_cap=1440,
        jpeg_quality_cap=88,
        include_audio=True,
        include_transcript=True,
    ),
    "standard_upload": PackageProfile(
        name="standard_upload",
        size_budget_mb=150,
        max_global_frames_cap=18,
        max_contact_sheet_frames=12,
        max_segment_keyframes_total=18,
        image_width_cap=960,
        jpeg_quality_cap=82,
        include_audio=False,
        include_transcript=True,
    ),
    "minimal_upload": PackageProfile(
        name="minimal_upload",
        size_budget_mb=80,
        max_global_frames_cap=10,
        max_contact_sheet_frames=9,
        max_segment_keyframes_total=10,
        image_width_cap=720,
        jpeg_quality_cap=76,
        include_audio=False,
        include_transcript=True,
    ),
}


def load_preset(name: str) -> ProcessingPreset:
    preset_path = PRESETS_DIR / f"{name}.json"
    if not preset_path.exists():
        raise ValueError(f"PRESET_NOT_FOUND: {name}")
    payload = json.loads(preset_path.read_text(encoding="utf-8"))
    payload["name"] = name
    preset = ProcessingPreset(**payload)
    validate_preset(preset)
    return preset


def validate_task_type(task_type: str) -> str:
    if task_type not in ALLOWED_TASK_TYPES:
        raise ValueError(f"TASK_TYPE_INVALID: {task_type}")
    return task_type


def get_package_profile(name: str) -> PackageProfile:
    profile = PACKAGE_PROFILES.get(name)
    if not profile:
        raise ValueError(f"PACKAGE_PROFILE_NOT_FOUND: {name}")
    return profile


def validate_preset(preset: ProcessingPreset) -> None:
    if preset.scene_sensitivity not in ALLOWED_SENSITIVITY:
        raise ValueError(f"SCENE_SENSITIVITY_INVALID: {preset.scene_sensitivity}")
    if preset.base_frame_interval_sec <= 0 or preset.min_frame_interval_sec <= 0:
        raise ValueError("FRAME_INTERVAL_INVALID")
    if preset.max_global_frames <= 0 or preset.segment_keyframes_per_segment <= 0:
        raise ValueError("FRAME_COUNT_INVALID")
    if preset.target_segment_seconds <= 0 or preset.min_segment_duration_sec <= 0:
        raise ValueError("SEGMENT_SECONDS_INVALID")
    if preset.contact_sheet_columns <= 0:
        raise ValueError("CONTACT_SHEET_COLUMNS_INVALID")
    if not 1 <= preset.jpeg_quality <= 100:
        raise ValueError("JPEG_QUALITY_INVALID")
    if preset.image_max_width < 320:
        raise ValueError("IMAGE_WIDTH_INVALID")
