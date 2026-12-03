from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import subprocess
from typing import Any


@dataclass(frozen=True, slots=True)
class VideoProbeResult:
    path: str
    file_name: str
    duration_sec: float
    width: int
    height: int
    resolution: str
    fps: float
    bitrate_kbps: int | None
    file_size_bytes: int
    video_codec: str | None
    audio_codec: str | None
    audio_streams: int
    rotation_degrees: int
    avg_frame_rate_raw: str | None
    r_frame_rate_raw: str | None
    variable_frame_rate_like: bool

    def to_metadata_dict(self) -> dict[str, Any]:
        return {
            "file_name": self.file_name,
            "duration_sec": round(self.duration_sec, 3),
            "resolution": self.resolution,
            "fps": round(self.fps, 3),
            "bitrate_kbps": self.bitrate_kbps,
            "frame_count": None,
            "segment_count": None,
        }

    def to_debug_dict(self) -> dict[str, Any]:
        return asdict(self)


def _parse_fraction(raw: str | None) -> float:
    if not raw or raw in {"0/0", "N/A"}:
        return 0.0
    if "/" not in raw:
        try:
            return float(raw)
        except ValueError:
            return 0.0
    numerator, denominator = raw.split("/", 1)
    try:
        denominator_value = float(denominator)
        if denominator_value == 0:
            return 0.0
        return float(numerator) / denominator_value
    except ValueError:
        return 0.0


def _read_rotation(video_stream: dict[str, Any]) -> int:
    for side_data in video_stream.get("side_data_list", []) or []:
        rotation = side_data.get("rotation")
        if rotation is not None:
            try:
                return int(rotation)
            except (TypeError, ValueError):
                return 0
    tags = video_stream.get("tags") or {}
    rotation = tags.get("rotate")
    if rotation is None:
        return 0
    try:
        return int(rotation)
    except (TypeError, ValueError):
        return 0


def probe_video(video_path: str | Path, ffprobe_bin: str = "ffprobe") -> VideoProbeResult:
    path = Path(video_path).expanduser().resolve()
    if not path.exists():
        raise ValueError(f"VIDEO_NOT_FOUND: {path}")

    command = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_streams",
        "-show_format",
        "-print_format",
        "json",
        str(path),
    ]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        raise RuntimeError("FFPROBE_NOT_FOUND: 请先安装 ffprobe / FFmpeg 并确保命令可执行。") from exc

    if completed.returncode != 0:
        stderr = completed.stderr.strip() or "unknown ffprobe error"
        raise RuntimeError(f"FFPROBE_FAILED: {stderr}")

    try:
        payload = json.loads(completed.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError("FFPROBE_OUTPUT_INVALID") from exc

    streams = payload.get("streams") or []
    format_info = payload.get("format") or {}
    video_stream = next((item for item in streams if item.get("codec_type") == "video"), None)
    if not video_stream:
        raise RuntimeError("VIDEO_STREAM_NOT_FOUND")

    audio_streams = [item for item in streams if item.get("codec_type") == "audio"]
    avg_frame_rate_raw = video_stream.get("avg_frame_rate")
    r_frame_rate_raw = video_stream.get("r_frame_rate")
    avg_fps = _parse_fraction(avg_frame_rate_raw)
    nominal_fps = _parse_fraction(r_frame_rate_raw)
    fps = avg_fps or nominal_fps
    if fps <= 0:
        raise RuntimeError("VIDEO_FPS_INVALID")

    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    if width <= 0 or height <= 0:
        raise RuntimeError("VIDEO_RESOLUTION_INVALID")

    duration_raw = video_stream.get("duration") or format_info.get("duration")
    try:
        duration_sec = float(duration_raw)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("VIDEO_DURATION_INVALID") from exc
    if duration_sec <= 0:
        raise RuntimeError("VIDEO_DURATION_INVALID")

    bit_rate_raw = format_info.get("bit_rate") or video_stream.get("bit_rate")
    bitrate_kbps: int | None
    try:
        bitrate_kbps = int(float(bit_rate_raw) / 1000) if bit_rate_raw else None
    except (TypeError, ValueError):
        bitrate_kbps = None

    variable_frame_rate_like = False
    if avg_fps and nominal_fps:
        variable_frame_rate_like = abs(avg_fps - nominal_fps) > 0.15

    return VideoProbeResult(
        path=str(path),
        file_name=path.name,
        duration_sec=duration_sec,
        width=width,
        height=height,
        resolution=f"{width}x{height}",
        fps=fps,
        bitrate_kbps=bitrate_kbps,
        file_size_bytes=path.stat().st_size,
        video_codec=video_stream.get("codec_name"),
        audio_codec=audio_streams[0].get("codec_name") if audio_streams else None,
        audio_streams=len(audio_streams),
        rotation_degrees=_read_rotation(video_stream),
        avg_frame_rate_raw=avg_frame_rate_raw,
        r_frame_rate_raw=r_frame_rate_raw,
        variable_frame_rate_like=variable_frame_rate_like,
    )
