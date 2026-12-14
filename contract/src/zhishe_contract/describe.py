"""把分析包里的数字翻译成可读的中文描述，本地 summary.md 和云端 Prompt 共用。"""

from __future__ import annotations

from zhishe_contract.models import (
    AnalysisPackage,
    AudioSummary,
    ColorSummary,
    ExposureZones,
    FrameMetrics,
    MotionInfo,
    Rhythm,
    VideoInfo,
)

TRANSFER_LABELS = {
    "arib-std-b67": "HLG（HDR）",
    "smpte2084": "PQ（HDR10/杜比视界）",
    "bt709": "BT.709（SDR）",
}

MOTION_LABELS = {
    "static": "静止机位",
    "gentle": "缓慢运镜",
    "moderate": "中等运动",
    "dynamic": "快速运动/手持波动",
}


def fmt_time(seconds: float) -> str:
    minutes, rest = divmod(max(seconds, 0.0), 60)
    return f"{int(minutes)}:{rest:04.1f}"


def brightness_label(value: float) -> str:
    if value < 30:
        return "很暗"
    if value < 42:
        return "偏暗"
    if value <= 62:
        return "正常"
    if value <= 74:
        return "偏亮"
    return "很亮"


def contrast_label(value: float) -> str:
    if value < 12:
        return "很平"
    if value < 18:
        return "偏平"
    if value <= 28:
        return "适中"
    return "偏硬"


def saturation_label(value: float) -> str:
    if value < 15:
        return "接近去色"
    if value < 28:
        return "低饱和"
    if value <= 48:
        return "适中"
    return "高饱和"


def warmth_label(value: float) -> str:
    if value > 10:
        return "明显偏暖"
    if value > 4:
        return "略暖"
    if value >= -4:
        return "中性"
    if value >= -10:
        return "略冷"
    return "明显偏冷"


def tint_label(value: float) -> str:
    if value > 6:
        return "偏洋红"
    if value < -6:
        return "偏绿"
    return "中性"


def motion_label(motion: MotionInfo | None) -> str:
    if motion is None:
        return ""
    return MOTION_LABELS.get(motion.level, motion.level)


def exposure_zones_text(zones: ExposureZones | None) -> str:
    if zones is None:
        return ""
    return f"暗部 {zones.shadows:.0f}% / 中间调 {zones.midtones:.0f}% / 高光 {zones.highlights:.0f}%"


def audio_text(audio: AudioSummary | None, shot_count: int | None = None) -> str:
    if audio is None:
        return ""
    parts = [
        f"平均响度 {audio.rms_dbfs:.1f} dBFS",
        f"峰值 {audio.peak_dbfs:.1f} dBFS",
        f"静音占比 {audio.silence_ratio:.0f}%",
        f"检出重拍 {audio.beat_count} 处",
    ]
    if audio.beat_alignment is not None:
        cuts = max((shot_count or 0) - 1, audio.cuts_on_beat)
        ratio = f"（{audio.cuts_on_beat}/{cuts} 个切点）" if cuts > 0 else ""
        parts.append(f"切点踩点率 {audio.beat_alignment:.0f}%{ratio}")
    return "，".join(parts) + "。"


def describe_metrics(metrics: FrameMetrics) -> str:
    parts = [
        f"亮度 {metrics.brightness:.0f}（{brightness_label(metrics.brightness)}）",
        f"对比 {metrics.contrast:.0f}（{contrast_label(metrics.contrast)}）",
        f"饱和 {metrics.saturation:.0f}%（{saturation_label(metrics.saturation)}）",
        f"冷暖 {metrics.warmth:+.1f}（{warmth_label(metrics.warmth)}）",
        f"绿/品 {metrics.tint:+.1f}（{tint_label(metrics.tint)}）",
    ]
    if metrics.exposure_zones is not None:
        z = metrics.exposure_zones
        parts.append(f"三区 暗{z.shadows:.0f}%/中{z.midtones:.0f}%/亮{z.highlights:.0f}%")
    if metrics.highlights_clipped >= 1:
        parts.append(f"高光溢出 {metrics.highlights_clipped:.1f}%")
    if metrics.shadows_clipped >= 3:
        parts.append(f"暗部死黑 {metrics.shadows_clipped:.1f}%")
    if metrics.palette:
        parts.append("主色 " + " ".join(color.hex for color in metrics.palette[:4]))
    return " · ".join(parts)


def video_facts(video: VideoInfo) -> list[str]:
    facts = [
        f"文件：{video.file_name}",
        f"时长：{video.duration_sec:.1f} 秒",
        f"画幅：{video.resolution}（{video.orientation}）",
        f"帧率：{video.fps:g} fps",
    ]
    if video.codec:
        codec = video.codec
        if video.color.bit_depth:
            codec += f"，{video.color.bit_depth} bit"
        facts.append(f"编码：{codec}")
    if video.bitrate_kbps:
        facts.append(f"码率：{video.bitrate_kbps / 1000:.1f} Mbps")
    if video.color.transfer:
        facts.append(f"传递函数：{TRANSFER_LABELS.get(video.color.transfer, video.color.transfer)}")
    if video.device:
        facts.append(f"拍摄设备：{video.device}")
    facts.append(f"音轨：{'有' if video.audio else '无'}")
    return facts


def rhythm_text(rhythm: Rhythm) -> str:
    return (
        f"{rhythm.shot_count} 个镜头，平均 {rhythm.average_sec:g} 秒，中位 {rhythm.median_sec:g} 秒，"
        f"最短 {rhythm.shortest_sec:g} 秒，最长 {rhythm.longest_sec:g} 秒，每分钟 {rhythm.cuts_per_minute:g} 次切换"
    )


def color_text(color: ColorSummary) -> str:
    text = (
        f"整体亮度 {color.brightness:.0f}（{brightness_label(color.brightness)}），"
        f"对比 {color.contrast:.0f}（{contrast_label(color.contrast)}），"
        f"饱和 {color.saturation:.0f}%（{saturation_label(color.saturation)}），"
        f"冷暖 {color.warmth:+.1f}（{warmth_label(color.warmth)}），绿/品 {color.tint:+.1f}（{tint_label(color.tint)}）。"
        f"镜头间亮度波动 {color.brightness_spread:.1f}，冷暖波动 {color.warmth_spread:.1f}"
    )
    if color.highlights_clipped_max >= 1:
        text += f"，最严重的高光溢出 {color.highlights_clipped_max:.1f}%"
    if color.shadows_clipped_max >= 3:
        text += f"，最严重的暗部死黑 {color.shadows_clipped_max:.1f}%"
    return text + "。"


METRIC_NOTE = (
    "指标说明：亮度/对比基于 CIELAB L*（0-100），三区曝光为暗部(<30)/中间调(30-70)/高光(>70)像素占比，"
    "饱和为 HSV 平均饱和度，冷暖为 b* 均值（正值偏暖），绿/品为 a* 均值（正值偏洋红），"
    "运镜幅度基于光流估算。这些是客观测量值，风格判断以画面为准。"
)


def segment_lines(package: AnalysisPackage, limit: int | None = None) -> list[str]:
    lines = []
    for segment in package.segments[:limit]:
        extras = []
        if segment.motion is not None:
            extras.append(f"运镜：{motion_label(segment.motion)}（幅度 {segment.motion.magnitude:.2f}）")
        if len(segment.keyframes) > 1:
            extras.append(f"含 {len(segment.keyframes)} 张关键帧")
        suffix = (" · " + " · ".join(extras)) if extras else ""
        lines.append(
            f"- 镜头 #{segment.index:02d}（{fmt_time(segment.start_sec)}-{fmt_time(segment.end_sec)}，"
            f"{segment.duration_sec:.1f}s）：{describe_metrics(segment.primary.metrics)}{suffix}"
        )
    if limit is not None and len(package.segments) > limit:
        lines.append(f"- 其余 {len(package.segments) - limit} 个镜头见 package.json")
    return lines


def transcript_source(source: str) -> str:
    if source == "import":
        return "导入的字幕文件"
    if source.startswith("whisper:"):
        return f"语音识别（{source.split(':', 1)[1]} 模型）"
    return source


def render_summary(package: AnalysisPackage, transcript_text: str | None = None) -> str:
    """生成 summary.md：分析包说明，也可以直接贴给大模型。"""
    title = package.title or package.video.file_name
    lines = [
        f"# {title} · 分析包说明",
        "",
        f"任务类型：{package.task_type.label}",
        f"生成工具：{package.generator.tool} {package.generator.version}，{package.generator.created_at}",
        "",
        "## 视频信息",
        *[f"- {fact}" for fact in video_facts(package.video)],
        "",
        "## 镜头节奏",
        rhythm_text(package.rhythm),
        "",
        "## 画面色彩",
        color_text(package.color) + ("（HDR 已转 SDR 色调映射）" if package.hdr_tone_mapped else ""),
        "",
        *(
            ["## 声音与踩点", audio_text(package.audio_summary, package.rhythm.shot_count), ""]
            if package.audio_summary is not None
            else []
        ),
        METRIC_NOTE,
        "",
        "## 镜头列表",
        *segment_lines(package),
        "",
        "## 附带素材",
        f"- 联系表：{package.contact_sheet}",
        f"- 关键帧：{sum(len(s.keyframes) for s in package.segments)} 张，位于 keyframes/",
        f"- 字幕/口播：{'transcript.txt，' + transcript_source(package.transcript.source) if package.transcript else '无'}",
    ]
    if transcript_text:
        lines += ["", "## 字幕/口播", transcript_text.strip()]
    if package.warnings:
        lines += ["", "## 处理提示", *[f"- {warning}" for warning in package.warnings]]
    return "\n".join(lines) + "\n"
