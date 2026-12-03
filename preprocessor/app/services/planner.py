from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Any

from preprocessor.app.config import PackageProfile, ProcessingPreset
from preprocessor.app.services.video_probe import VideoProbeResult


SENSITIVITY_MULTIPLIER = {
    "low": 0.8,
    "standard": 1.0,
    "high": 1.25,
}


@dataclass(frozen=True, slots=True)
class ProcessingPlan:
    global_frame_interval_sec: float
    estimated_global_frames: int
    estimated_segments: int
    estimated_segment_keyframes: int
    image_max_width: int
    jpeg_quality: int
    include_audio: bool
    include_transcript: bool
    contact_sheet_columns: int
    contact_sheet_thumbnails: int
    merge_short_segments_under_sec: float
    min_segment_duration_sec: float
    size_budget_mb: int
    estimated_package_mb: float
    warnings: list[str]
    blocking_issues: list[str]
    suggestions: list[str]

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["estimated_package_mb"] = round(self.estimated_package_mb, 2)
        return payload


def _estimate_global_frame_interval(duration_sec: float, preset: ProcessingPreset, package_profile: PackageProfile) -> float:
    desired_frames = min(preset.max_global_frames, package_profile.max_global_frames_cap)
    duration_driven_interval = duration_sec / max(desired_frames, 1)
    interval = max(preset.base_frame_interval_sec, duration_driven_interval, preset.min_frame_interval_sec)
    return round(interval, 2)


def _estimate_segment_count(duration_sec: float, preset: ProcessingPreset) -> int:
    multiplier = SENSITIVITY_MULTIPLIER[preset.scene_sensitivity]
    effective_target = max(preset.min_segment_duration_sec, preset.target_segment_seconds / multiplier)
    estimated = max(1, round(duration_sec / effective_target))
    return min(estimated, 48)


def _estimate_frame_size_mb(metadata: VideoProbeResult, image_max_width: int, jpeg_quality: int) -> float:
    scale_ratio = min(1.0, image_max_width / max(metadata.width, 1))
    megapixels = (metadata.width * metadata.height) / 1_000_000
    quality_factor = max(0.55, jpeg_quality / 100)
    return max(0.045, megapixels * scale_ratio * scale_ratio * quality_factor * 0.14)


def _estimate_audio_size_mb(duration_sec: float) -> float:
    # 假设本地工具首批默认导出轻量压缩音频，而不是无损 wav。
    return max(0.5, duration_sec * 0.0125 / 8)


def build_processing_plan(metadata: VideoProbeResult, preset: ProcessingPreset, package_profile: PackageProfile) -> ProcessingPlan:
    interval = _estimate_global_frame_interval(metadata.duration_sec, preset, package_profile)
    estimated_global_frames = max(1, min(math.ceil(metadata.duration_sec / interval), package_profile.max_global_frames_cap))
    estimated_segments = _estimate_segment_count(metadata.duration_sec, preset)
    estimated_segment_keyframes = min(
        estimated_segments * preset.segment_keyframes_per_segment,
        package_profile.max_segment_keyframes_total,
    )
    image_max_width = min(preset.image_max_width, package_profile.image_width_cap)
    jpeg_quality = min(preset.jpeg_quality, package_profile.jpeg_quality_cap)
    include_audio = preset.include_audio and package_profile.include_audio and metadata.audio_streams > 0
    include_transcript = preset.include_transcript and package_profile.include_transcript
    contact_sheet_thumbnails = min(estimated_global_frames, package_profile.max_contact_sheet_frames)

    frame_size_mb = _estimate_frame_size_mb(metadata, image_max_width, jpeg_quality)
    global_frames_mb = estimated_global_frames * frame_size_mb
    segment_keyframes_mb = estimated_segment_keyframes * (frame_size_mb * 0.85)
    contact_sheet_mb = max(0.2, contact_sheet_thumbnails * frame_size_mb * 0.18)
    manifest_and_json_mb = 0.15
    transcript_mb = 0.12 if include_transcript else 0.0
    audio_mb = _estimate_audio_size_mb(metadata.duration_sec) if include_audio else 0.0
    estimated_package_mb = global_frames_mb + segment_keyframes_mb + contact_sheet_mb + manifest_and_json_mb + transcript_mb + audio_mb

    warnings: list[str] = []
    blocking_issues: list[str] = []
    suggestions: list[str] = []

    if metadata.variable_frame_rate_like:
        warnings.append("检测到可变帧率迹象，建议后续抽帧阶段优先按时间轴而不是帧号采样。")
    if metadata.rotation_degrees not in {0, 180, -180}:
        warnings.append("检测到视频带旋转信息，后续抽帧和 Contact Sheet 需要先做方向归一。")
    if metadata.duration_sec > 180:
        warnings.append("视频时长超过 3 分钟，建议优先使用 standard_upload 或 minimal_upload 档位。")
        suggestions.append("长视频先提高抽帧间隔，并限制 Contact Sheet 缩略图数量。")
    if metadata.bitrate_kbps and metadata.bitrate_kbps > 12000:
        warnings.append("源视频码率较高，本地工具应优先压缩关键帧与预览图，避免分析包过大。")
    if metadata.width >= 2160 or metadata.height >= 2160:
        warnings.append("源视频分辨率较高，建议在本地处理时统一降到可上传的关键帧宽度。")
    if metadata.audio_streams == 0:
        warnings.append("未检测到音频轨，后续 transcript 和音频导出会自动降级。")

    if estimated_package_mb > package_profile.size_budget_mb:
        blocking_issues.append(
            f"预计分析包体积约 {estimated_package_mb:.1f} MB，超过当前档位预算 {package_profile.size_budget_mb} MB。"
        )
        suggestions.extend(
            [
                "切换到更轻的 package profile，例如 standard_upload 或 minimal_upload。",
                "提高全局抽帧间隔，并压缩关键帧输出宽度。",
                "关闭音频导出或减少 Contact Sheet 缩略图数量。",
            ]
        )
    elif estimated_package_mb > package_profile.size_budget_mb * 0.8:
        warnings.append(
            f"预计分析包体积约 {estimated_package_mb:.1f} MB，已经接近当前档位预算 {package_profile.size_budget_mb} MB。"
        )
        suggestions.append("如果目标是上传到云端，建议优先检查是否真的需要保留音频导出。")

    if estimated_segments > 30:
        warnings.append("预计片段数量偏多，后续切分阶段需要合并过短片段，避免 segments.json 过碎。")
        suggestions.append("提高片段最短时长，或降低场景切分敏感度。")

    return ProcessingPlan(
        global_frame_interval_sec=interval,
        estimated_global_frames=estimated_global_frames,
        estimated_segments=estimated_segments,
        estimated_segment_keyframes=estimated_segment_keyframes,
        image_max_width=image_max_width,
        jpeg_quality=jpeg_quality,
        include_audio=include_audio,
        include_transcript=include_transcript,
        contact_sheet_columns=preset.contact_sheet_columns,
        contact_sheet_thumbnails=contact_sheet_thumbnails,
        merge_short_segments_under_sec=preset.merge_short_segments_under_sec,
        min_segment_duration_sec=preset.min_segment_duration_sec,
        size_budget_mb=package_profile.size_budget_mb,
        estimated_package_mb=estimated_package_mb,
        warnings=warnings,
        blocking_issues=blocking_issues,
        suggestions=suggestions,
    )
