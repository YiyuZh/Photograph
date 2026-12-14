"""智摄分析包契约 v2。

本地预处理工具写出 ``package.json``，云端用同一套模型解析，两边不再各写一份校验。
"""

from __future__ import annotations

import statistics
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator

CONTRACT_VERSION = "zhishe-package/2"
MANIFEST_NAME = "package.json"
CONTACT_SHEET_NAME = "contact_sheet.jpg"
TRANSCRIPT_NAME = "transcript.txt"
SUMMARY_NAME = "summary.md"
KEYFRAME_DIR = "keyframes"
ALLOWED_SUFFIXES = frozenset({".json", ".jpg", ".jpeg", ".png", ".webp", ".txt", ".md", ".srt", ".vtt"})
TIME_TOLERANCE_SEC = 0.5


class TaskType(StrEnum):
    REFERENCE = "reference"
    IMPROVE = "improve"

    @property
    def label(self) -> str:
        return TASK_TYPE_LABELS[self]


TASK_TYPE_LABELS = {
    TaskType.REFERENCE: "拆解参考视频",
    TaskType.IMPROVE: "优化我的视频",
}


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


def check_relative_path(value: str) -> str:
    """包内路径只能是相对 POSIX 路径，不能跳出包目录。"""
    if not value or "\\" in value:
        raise ValueError(f"路径必须是包内相对路径：{value!r}")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or ":" in path.parts[0]:
        raise ValueError(f"路径必须是包内相对路径：{value!r}")
    if path.suffix.lower() not in ALLOWED_SUFFIXES:
        raise ValueError(f"不支持的文件类型：{value!r}")
    return path.as_posix()


class ColorInfo(_Model):
    pix_fmt: str | None = None
    bit_depth: int | None = None
    primaries: str | None = None
    transfer: str | None = None
    matrix: str | None = None
    range: str | None = None

    @computed_field
    @property
    def hdr(self) -> bool:
        return (self.transfer or "") in {"arib-std-b67", "smpte2084"}


class AudioInfo(_Model):
    codec: str | None = None
    sample_rate: int | None = None
    channels: int | None = None


class VideoInfo(_Model):
    file_name: str = Field(min_length=1)
    duration_sec: float = Field(gt=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    fps: float = Field(gt=0)
    bitrate_kbps: float | None = None
    codec: str | None = None
    rotation: int = 0
    color: ColorInfo = Field(default_factory=ColorInfo)
    audio: AudioInfo | None = None
    device: str | None = None
    recorded_at: str | None = None

    @computed_field
    @property
    def display_width(self) -> int:
        return self.height if self.rotation % 180 else self.width

    @computed_field
    @property
    def display_height(self) -> int:
        return self.width if self.rotation % 180 else self.height

    @property
    def resolution(self) -> str:
        return f"{self.display_width}x{self.display_height}"

    @property
    def orientation(self) -> str:
        if self.display_width == self.display_height:
            return "方形"
        return "竖屏" if self.display_height > self.display_width else "横屏"


class PaletteColor(_Model):
    hex: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    share: float = Field(ge=0, le=1)


class ExposureZones(_Model):
    """三区曝光占比（%）：基于 CIELAB L*（暗部 <30，中间调 30-70，高光 >70）。"""

    shadows: float = Field(ge=0, le=100)
    midtones: float = Field(ge=0, le=100)
    highlights: float = Field(ge=0, le=100)


class FrameMetrics(_Model):
    """画面客观指标。亮度、对比度基于 CIELAB L*（0-100），色偏基于 a*/b* 均值。"""

    brightness: float = Field(ge=0, le=100)
    contrast: float = Field(ge=0)
    saturation: float = Field(ge=0, le=100)
    shadows_clipped: float = Field(ge=0, le=100)
    highlights_clipped: float = Field(ge=0, le=100)
    warmth: float
    tint: float
    sharpness: float = Field(ge=0)
    palette: list[PaletteColor] = Field(default_factory=list)
    exposure_zones: ExposureZones | None = None


class MotionInfo(_Model):
    """镜头内画面运动量化（基于降采样光流，单位为每 0.25s 占画面对角线的百分比）。"""

    magnitude: float = Field(ge=0)
    stability: float = Field(ge=0)
    level: Literal["static", "gentle", "moderate", "dynamic"]


class AudioSummary(_Model):
    """音轨响度、静音占比与剪辑切点踩点统计。"""

    rms_dbfs: float
    peak_dbfs: float
    silence_ratio: float = Field(ge=0, le=100)
    beat_count: int = Field(ge=0)
    cuts_on_beat: int = Field(ge=0)
    beat_alignment: float | None = Field(default=None, ge=0, le=100)


class Keyframe(_Model):
    path: str
    time_sec: float = Field(ge=0)
    metrics: FrameMetrics

    @field_validator("path")
    @classmethod
    def _check_path(cls, value: str) -> str:
        return check_relative_path(value)


class Segment(_Model):
    index: int = Field(ge=1)
    start_sec: float = Field(ge=0)
    end_sec: float
    detection: Literal["cut", "window", "single"] = "cut"
    keyframes: list[Keyframe] = Field(min_length=1)
    motion: MotionInfo | None = None

    @computed_field
    @property
    def duration_sec(self) -> float:
        return round(self.end_sec - self.start_sec, 3)

    @model_validator(mode="after")
    def _check_times(self) -> Segment:
        if self.end_sec <= self.start_sec:
            raise ValueError(f"片段 {self.index} 的结束时间必须大于开始时间")
        for keyframe in self.keyframes:
            if not (self.start_sec - TIME_TOLERANCE_SEC <= keyframe.time_sec <= self.end_sec + TIME_TOLERANCE_SEC):
                raise ValueError(f"片段 {self.index} 的关键帧时间 {keyframe.time_sec}s 不在片段范围内")
        return self

    @property
    def primary(self) -> Keyframe:
        return self.keyframes[0]


class Rhythm(_Model):
    shot_count: int
    average_sec: float
    median_sec: float
    shortest_sec: float
    longest_sec: float
    cuts_per_minute: float


class ColorSummary(_Model):
    brightness: float
    contrast: float
    saturation: float
    warmth: float
    tint: float
    brightness_spread: float
    warmth_spread: float
    highlights_clipped_max: float
    shadows_clipped_max: float


class Transcript(_Model):
    path: str = TRANSCRIPT_NAME
    source: str
    language: str | None = None

    @field_validator("path")
    @classmethod
    def _check_path(cls, value: str) -> str:
        return check_relative_path(value)


class Generator(_Model):
    tool: str
    version: str
    created_at: str
    settings: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


class AnalysisPackage(_Model):
    contract_version: Literal["zhishe-package/2"] = CONTRACT_VERSION
    task_type: TaskType
    title: str | None = None
    generator: Generator
    video: VideoInfo
    segments: list[Segment] = Field(min_length=1)
    contact_sheet: str = CONTACT_SHEET_NAME
    transcript: Transcript | None = None
    audio_summary: AudioSummary | None = None
    hdr_tone_mapped: bool = False
    warnings: list[str] = Field(default_factory=list)

    @field_validator("contact_sheet")
    @classmethod
    def _check_contact_sheet(cls, value: str) -> str:
        return check_relative_path(value)

    @model_validator(mode="after")
    def _check_segments(self) -> AnalysisPackage:
        expected = list(range(1, len(self.segments) + 1))
        if [segment.index for segment in self.segments] != expected:
            raise ValueError("片段编号必须从 1 开始连续递增")
        previous_end = 0.0
        for segment in self.segments:
            if segment.start_sec < previous_end - TIME_TOLERANCE_SEC:
                raise ValueError(f"片段 {segment.index} 与前一片段时间重叠")
            previous_end = segment.end_sec
        if previous_end > self.video.duration_sec + TIME_TOLERANCE_SEC:
            raise ValueError("最后一个片段超出了视频时长")
        return self

    @computed_field
    @property
    def rhythm(self) -> Rhythm:
        durations = [segment.duration_sec for segment in self.segments]
        minutes = self.video.duration_sec / 60
        return Rhythm(
            shot_count=len(durations),
            average_sec=round(statistics.fmean(durations), 2),
            median_sec=round(statistics.median(durations), 2),
            shortest_sec=round(min(durations), 2),
            longest_sec=round(max(durations), 2),
            cuts_per_minute=round(max(len(durations) - 1, 0) / minutes, 1) if minutes else 0.0,
        )

    @computed_field
    @property
    def color(self) -> ColorSummary:
        metrics = [segment.primary.metrics for segment in self.segments]
        weights = [segment.duration_sec for segment in self.segments]

        def weighted(values: list[float]) -> float:
            return round(sum(v * w for v, w in zip(values, weights, strict=True)) / sum(weights), 1)

        def spread(values: list[float]) -> float:
            return round(statistics.pstdev(values), 1) if len(values) > 1 else 0.0

        return ColorSummary(
            brightness=weighted([m.brightness for m in metrics]),
            contrast=weighted([m.contrast for m in metrics]),
            saturation=weighted([m.saturation for m in metrics]),
            warmth=weighted([m.warmth for m in metrics]),
            tint=weighted([m.tint for m in metrics]),
            brightness_spread=spread([m.brightness for m in metrics]),
            warmth_spread=spread([m.warmth for m in metrics]),
            highlights_clipped_max=round(max(m.highlights_clipped for m in metrics), 1),
            shadows_clipped_max=round(max(m.shadows_clipped for m in metrics), 1),
        )

    def all_keyframes(self) -> list[tuple[Segment, Keyframe, int]]:
        """按时间顺序展开全部关键帧（含长镜头子帧），返回 (镜头, 关键帧, 镜内序号 1-based)。"""
        return [
            (segment, keyframe, slot)
            for segment in self.segments
            for slot, keyframe in enumerate(segment.keyframes, start=1)
        ]

    def referenced_files(self) -> list[str]:
        files = [self.contact_sheet]
        files.extend(keyframe.path for segment in self.segments for keyframe in segment.keyframes)
        if self.transcript:
            files.append(self.transcript.path)
        return files
