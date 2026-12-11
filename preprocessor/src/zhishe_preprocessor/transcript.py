"""字幕/口播：导入现成的 txt/srt/vtt，或用 faster-whisper 在本地转写。"""

from __future__ import annotations

import re
from pathlib import Path

from zhishe_contract.describe import fmt_time

CUE_TIME = re.compile(
    r"(?P<h1>\d+):(?P<m1>\d{2}):(?P<s1>\d{2})[.,](?P<ms1>\d{1,3})\s*-->\s*"
    r"(?P<h2>\d+):(?P<m2>\d{2}):(?P<s2>\d{2})[.,](?P<ms2>\d{1,3})"
)
SHORT_CUE_TIME = re.compile(r"(?P<m1>\d{2}):(?P<s1>\d{2})\.(?P<ms1>\d{3})\s*-->\s*(?P<m2>\d{2}):(?P<s2>\d{2})\.(?P<ms2>\d{3})")


def _seconds(match: re.Match[str], suffix: str) -> float:
    groups = match.groupdict()
    hours = int(groups.get(f"h{suffix}") or 0)
    return hours * 3600 + int(groups[f"m{suffix}"]) * 60 + int(groups[f"s{suffix}"]) + int(groups[f"ms{suffix}"].ljust(3, "0")) / 1000


def format_line(start: float, end: float, text: str) -> str:
    return f"[{fmt_time(start)} - {fmt_time(end)}] {text.strip()}"


def parse_subtitles(content: str) -> str:
    """把 srt/vtt 转成每行一条带时间的文本；不是字幕格式就原样返回。"""
    lines: list[str] = []
    current: tuple[float, float] | None = None
    buffer: list[str] = []

    def flush() -> None:
        if current and buffer:
            lines.append(format_line(current[0], current[1], " ".join(buffer)))

    for raw in content.splitlines():
        line = raw.strip().lstrip("﻿")
        match = CUE_TIME.search(line) or SHORT_CUE_TIME.search(line)
        if match:
            flush()
            current, buffer = (_seconds(match, "1"), _seconds(match, "2")), []
        elif not line:
            flush()
            current, buffer = None, []
        elif current and not line.isdigit():
            buffer.append(re.sub(r"<[^>]+>", "", line))
    flush()
    return "\n".join(lines) if lines else content.strip()


def import_transcript(path: Path) -> str:
    content = path.read_text(encoding="utf-8-sig", errors="replace")
    return parse_subtitles(content) if path.suffix.lower() in {".srt", ".vtt"} else content.strip()


def whisper_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True


def transcribe(video: Path, model_size: str = "small", language: str | None = "zh") -> tuple[str, str | None]:
    """返回 (带时间的文本, 识别出的语言)。首次使用会下载模型。"""
    from faster_whisper import WhisperModel

    model = WhisperModel(model_size, device="auto", compute_type="int8")
    segments, info = model.transcribe(str(video), language=language, vad_filter=True)
    lines = [format_line(segment.start, segment.end, segment.text) for segment in segments if segment.text.strip()]
    return "\n".join(lines), info.language
