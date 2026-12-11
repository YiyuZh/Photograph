"""用 PyAV 读取视频元信息（PyAV 自带 FFmpeg，不需要系统里装 ffprobe）。"""

from __future__ import annotations

from pathlib import Path

import av

from zhishe_contract import AudioInfo, ColorInfo, VideoInfo

# FFmpeg 枚举值 -> 名称（只列常见值）
PRIMARIES = {1: "bt709", 5: "bt470bg", 6: "smpte170m", 9: "bt2020", 11: "smpte431", 12: "smpte432"}
TRANSFERS = {1: "bt709", 6: "smpte170m", 13: "iec61966-2-1", 14: "bt2020-10", 15: "bt2020-12", 16: "smpte2084", 18: "arib-std-b67"}
MATRICES = {0: "gbr", 1: "bt709", 5: "bt470bg", 6: "smpte170m", 9: "bt2020nc", 10: "bt2020c"}
RANGES = {1: "tv", 2: "pc"}

DEVICE_TAGS = (
    ("com.apple.quicktime.make", "com.apple.quicktime.model"),
    ("com.android.manufacturer", "com.android.model"),
    ("make", "model"),
)


def _lookup(table: dict[int, str], value: object) -> str | None:
    if isinstance(value, str):
        return value if value not in {"unknown", "unspecified", "reserved"} else None
    try:
        return table.get(int(value))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _device(metadata: dict[str, str]) -> str | None:
    lowered = {key.lower(): value.strip() for key, value in metadata.items() if value}
    for make_key, model_key in DEVICE_TAGS:
        make, model = lowered.get(make_key), lowered.get(model_key)
        if model:
            return model if make and model.lower().startswith(make.lower()) else " ".join(filter(None, [make, model]))
    return None


def _bit_depth(pix_fmt: str | None, raw_bits: int | None) -> int | None:
    if raw_bits:
        return raw_bits
    if not pix_fmt:
        return None
    for depth in (16, 12, 10):
        if f"p{depth}" in pix_fmt:
            return depth
    return 8


def _duration(container: av.container.InputContainer, stream: av.video.stream.VideoStream) -> float:
    if stream.duration and stream.time_base:
        return float(stream.duration * stream.time_base)
    if container.duration:
        return container.duration / av.time_base
    raise ValueError("无法读取视频时长")


def _rotation(container: av.container.InputContainer, stream: av.video.stream.VideoStream) -> int:
    for frame in container.decode(stream):
        return int(round(getattr(frame, "rotation", 0) or 0)) % 360
    return 0


def probe_video(path: Path) -> VideoInfo:
    with av.open(str(path)) as container:
        if not container.streams.video:
            raise ValueError(f"{path.name} 里没有视频轨")
        stream = container.streams.video[0]
        context = stream.codec_context
        fps = float(stream.average_rate or stream.guessed_rate or 0)
        audio = None
        if container.streams.audio:
            audio_stream = container.streams.audio[0]
            audio = AudioInfo(
                codec=audio_stream.codec_context.name,
                sample_rate=audio_stream.sample_rate,
                channels=audio_stream.channels,
            )
        metadata = {**dict(container.metadata), **dict(stream.metadata)}
        info = VideoInfo(
            file_name=path.name,
            duration_sec=round(_duration(container, stream), 3),
            width=context.width,
            height=context.height,
            fps=round(fps, 3),
            bitrate_kbps=round(container.bit_rate / 1000, 1) if container.bit_rate else None,
            codec=context.name,
            color=ColorInfo(
                pix_fmt=context.pix_fmt,
                bit_depth=_bit_depth(context.pix_fmt, context.bits_per_raw_sample or None),
                primaries=_lookup(PRIMARIES, context.color_primaries),
                transfer=_lookup(TRANSFERS, context.color_trc),
                matrix=_lookup(MATRICES, context.colorspace),
                range=_lookup(RANGES, context.color_range),
            ),
            audio=audio,
            device=_device(metadata),
            recorded_at=metadata.get("creation_time"),
            rotation=_rotation(container, stream),
        )
    return info
