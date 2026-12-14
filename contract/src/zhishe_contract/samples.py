"""生成用于测试和演示的最小合法分析包。"""

from __future__ import annotations

import base64
import zipfile
from pathlib import Path

from zhishe_contract.describe import render_summary
from zhishe_contract.io import write_manifest
from zhishe_contract.models import (
    CONTACT_SHEET_NAME,
    KEYFRAME_DIR,
    SUMMARY_NAME,
    TRANSCRIPT_NAME,
    AnalysisPackage,
    AudioInfo,
    AudioSummary,
    ColorInfo,
    ExposureZones,
    FrameMetrics,
    Generator,
    Keyframe,
    MotionInfo,
    PaletteColor,
    Segment,
    TaskType,
    Transcript,
    VideoInfo,
)

TINY_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAoHBwgHBgoICAgLCgoLDhgQDg0NDh0VFhEYIx8lJCIfIiEmKzcvJik0KSEiMEExNDk7Pj4+JS5ESUM8SDc9Pjv/"
    "2wBDAQoLCw4NDhwQEBw7KCIoOzs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozs7Ozv/wAARCAAEAAQDASIAAhEBAxEB/8QAHwAA"
    "AQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRol"
    "JicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW"
    "19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdh"
    "cRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJma"
    "oqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwCaiiivLPaP/9k="
)


def sample_package(
    task_type: TaskType = TaskType.REFERENCE,
    segment_count: int = 3,
    with_transcript: bool = True,
    title: str | None = "城市夜景参考",
    multi_keyframe: bool = False,
) -> AnalysisPackage:
    duration = 4.0 * segment_count
    segments = []
    levels = ("static", "gentle", "moderate", "dynamic")
    for index in range(1, segment_count + 1):
        start = (index - 1) * 4.0
        metrics = FrameMetrics(
            brightness=40 + index * 5,
            contrast=20,
            saturation=35,
            shadows_clipped=1.0,
            highlights_clipped=0.5,
            warmth=6.0 - index,
            tint=1.0,
            sharpness=120.0,
            palette=[PaletteColor(hex="#1f2a44", share=0.5), PaletteColor(hex="#e0a060", share=0.3)],
            exposure_zones=ExposureZones(shadows=35.0, midtones=50.0, highlights=15.0),
        )
        keyframes = [
            Keyframe(path=f"{KEYFRAME_DIR}/shot_{index:03d}_1.jpg", time_sec=start + 1.5, metrics=metrics)
        ]
        if multi_keyframe and index == 1:
            keyframes.append(
                Keyframe(path=f"{KEYFRAME_DIR}/shot_{index:03d}_2.jpg", time_sec=start + 3.0, metrics=metrics)
            )
        segments.append(
            Segment(
                index=index,
                start_sec=start,
                end_sec=start + 4.0,
                keyframes=keyframes,
                motion=MotionInfo(magnitude=round(0.4 * index, 2), stability=0.15, level=levels[(index - 1) % 4]),
            )
        )
    cuts = max(segment_count - 1, 0)
    return AnalysisPackage(
        task_type=task_type,
        title=title,
        generator=Generator(tool="zhishe-preprocessor", version="2.1.0", created_at="2026-12-14T10:00:00+08:00"),
        video=VideoInfo(
            file_name="night_city.mp4",
            duration_sec=duration,
            width=1920,
            height=1080,
            fps=59.94,
            bitrate_kbps=42000,
            codec="hevc",
            color=ColorInfo(pix_fmt="yuv420p10le", bit_depth=10, primaries="bt2020", transfer="arib-std-b67"),
            audio=AudioInfo(codec="aac", sample_rate=48000, channels=2),
            device="Apple iPhone 15 Pro",
        ),
        segments=segments,
        transcript=Transcript(source="import", language="zh") if with_transcript else None,
        audio_summary=AudioSummary(
            rms_dbfs=-16.5,
            peak_dbfs=-1.4,
            silence_ratio=12.0,
            beat_count=8,
            cuts_on_beat=cuts,
            beat_alignment=100.0 if cuts else None,
        ),
        hdr_tone_mapped=True,
    )


def write_sample_package(root: Path, package: AnalysisPackage | None = None) -> AnalysisPackage:
    package = package or sample_package()
    root.mkdir(parents=True, exist_ok=True)
    (root / KEYFRAME_DIR).mkdir(exist_ok=True)
    (root / CONTACT_SHEET_NAME).write_bytes(TINY_JPEG)
    for segment in package.segments:
        for keyframe in segment.keyframes:
            (root / keyframe.path).write_bytes(TINY_JPEG)
    transcript_text = None
    if package.transcript:
        transcript_text = "[0:00.0 - 0:04.0] 夜色降临，城市的灯一盏盏亮起。"
        (root / TRANSCRIPT_NAME).write_text(transcript_text, encoding="utf-8")
    write_manifest(package, root)
    (root / SUMMARY_NAME).write_text(render_summary(package, transcript_text), encoding="utf-8")
    return package


def zip_directory(root: Path, zip_path: Path) -> Path:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(root).as_posix())
    return zip_path
