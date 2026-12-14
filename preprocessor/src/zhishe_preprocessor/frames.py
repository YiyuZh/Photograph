"""抽取候选帧、HDR 转 SDR 色调映射、计算画面与运动指标、为每个镜头挑代表帧。"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import av
import cv2
import numpy as np

from zhishe_contract import ExposureZones, FrameMetrics, MotionInfo, PaletteColor

from zhishe_preprocessor.scenes import Shot

EDGE_MARGIN_SEC = 0.15  # 避开切点附近的过渡帧
CANDIDATES_PER_SLOT = 4
SECONDS_PER_KEYFRAME = 6.0
MAX_KEYFRAMES_PER_SHOT = 4
HDR_TRANSFERS = {"arib-std-b67", "smpte2084"}
MOTION_STEP_SEC = 0.25
MOTION_WIDTH = 240


@dataclass
class Candidate:
    slot: tuple[int, int]  # (镜头序号, 槽位序号)
    time_sec: float
    image: np.ndarray | None = None
    metrics: FrameMetrics | None = None

    @property
    def score(self) -> float:
        assert self.metrics is not None
        m = self.metrics
        score = math.log1p(m.sharpness)
        if m.brightness < 8 or m.brightness > 97 or m.contrast < 4:
            score *= 0.1  # 黑场、白场、淡入淡出
        score -= 0.02 * (m.highlights_clipped + m.shadows_clipped)
        return score


def plan_candidates(shots: list[Shot]) -> list[Candidate]:
    """每个镜头按时长分成若干槽位，每个槽位取几个候选时间点。"""
    candidates = []
    for shot_index, shot in enumerate(shots):
        slots = min(MAX_KEYFRAMES_PER_SHOT, max(1, math.ceil(shot.duration_sec / SECONDS_PER_KEYFRAME)))
        margin = min(EDGE_MARGIN_SEC, shot.duration_sec / 4)
        usable_start, usable_end = shot.start_sec + margin, shot.end_sec - margin
        slot_length = (usable_end - usable_start) / slots
        for slot in range(slots):
            slot_start = usable_start + slot * slot_length
            count = max(1, min(CANDIDATES_PER_SLOT, int(slot_length / 0.1)))
            for step in range(count):
                time_sec = slot_start + slot_length * (step + 0.5) / count
                candidates.append(Candidate(slot=(shot_index, slot), time_sec=round(time_sec, 3)))
    return candidates


def _hable_curve(x: np.ndarray | float) -> np.ndarray | float:
    a, b, c, d, e, f = 0.15, 0.50, 0.10, 0.20, 0.02, 0.30
    return ((x * (a * x + c * b) + d * e) / (x * (a * x + b) + d * f)) - e / f


def tone_map_hdr_array(rgb_float: np.ndarray, transfer: str) -> np.ndarray:
    """将归一化 [0, 1] 的 HDR（PQ / HLG）浮点图像色调映射到 SDR sRGB/Rec.709 uint8。"""
    rgb = np.clip(rgb_float.astype(np.float32, copy=False), 0.0, 1.0)
    if transfer == "smpte2084":
        # SMPTE ST 2084 (PQ) 逆 EOTF -> 线性光，相对 203 nits 基准白归一
        m1 = 2610.0 / 16384.0
        m2 = 2523.0 / 4096.0 * 128.0
        c1 = 3424.0 / 4096.0
        c2 = 2413.0 / 4096.0 * 32.0
        c3 = 2392.0 / 4096.0 * 32.0
        p = np.power(rgb, 1.0 / m2)
        num = np.maximum(p - c1, 0.0)
        den = np.maximum(c2 - c3 * p, 1e-6)
        linear = np.power(num / den, 1.0 / m1) * (10000.0 / 203.0)
    else:
        # ITU-R BT.2100 HLG 逆 OETF + 1.2 系统伽马
        a, b, c = 0.17883277, 0.28466892, 0.55991073
        scene = np.where(rgb <= 0.5, (rgb * rgb) / 3.0, (np.exp((rgb - c) / a) + b) / 12.0)
        ys = 0.2627 * scene[..., 0] + 0.6780 * scene[..., 1] + 0.0593 * scene[..., 2]
        gain = np.power(np.maximum(ys, 1e-6), 0.2)[..., None]
        linear = scene * gain * 3.0

    # 按亮度通道做 Hable 色调映射，尽量保持原有色相与饱和比例
    lum = 0.2126 * linear[..., 0] + 0.7152 * linear[..., 1] + 0.0722 * linear[..., 2]
    white_scale = 1.0 / float(_hable_curve(11.2))
    mapped_lum = np.maximum(_hable_curve(lum * 2.0) * white_scale, 0.0)
    ratio = np.where(lum > 1e-6, mapped_lum / np.maximum(lum, 1e-6), 0.0)[..., None]
    sdr_linear = np.clip(linear * ratio, 0.0, 1.0)
    # Rec.709 / sRGB OETF
    sdr = np.where(sdr_linear <= 0.0031308, 12.92 * sdr_linear, 1.055 * np.power(sdr_linear, 1.0 / 2.4) - 0.055)
    return np.clip(np.round(sdr * 255.0), 0, 255).astype(np.uint8)


def _to_rgb(frame: av.VideoFrame, max_width: int, rotation: int, transfer: str | None = None) -> np.ndarray:
    longest = max(frame.width, frame.height)
    if longest > max_width:
        scale = max_width / longest
        width = max(2, round(frame.width * scale / 2) * 2)
        height = max(2, round(frame.height * scale / 2) * 2)
        frame = frame.reformat(width=width, height=height)
    if transfer in HDR_TRANSFERS:
        raw16 = frame.to_ndarray(format="rgb48le")
        image = tone_map_hdr_array(raw16.astype(np.float32) / 65535.0, transfer)
    else:
        image = frame.to_ndarray(format="rgb24")
    if rotation:
        image = np.ascontiguousarray(np.rot90(image, k=(rotation // 90) % 4))
    return image


def select_keyframes(
    path: Path,
    candidates: list[Candidate],
    max_width: int,
    rotation: int = 0,
    transfer: str | None = None,
) -> dict[tuple[int, int], Candidate]:
    """按时间顺序取候选帧并当场打分，每个槽位只留得分最高的一张，内存里不堆积候选图。

    相邻候选相隔较远时 seek，较近时继续向前解码。
    """
    best: dict[tuple[int, int], Candidate] = {}

    def consider(candidate: Candidate, frame: av.VideoFrame) -> None:
        candidate.image = _to_rgb(frame, max_width, rotation, transfer=transfer)
        candidate.metrics = compute_metrics(candidate.image)
        current = best.get(candidate.slot)
        if current is None or candidate.score > current.score:
            if current is not None:
                current.image = None
            best[candidate.slot] = candidate
        else:
            candidate.image = None

    ordered = sorted(candidates, key=lambda item: item.time_sec)
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        time_base = float(stream.time_base)
        frames: Iterator[av.VideoFrame] | None = None
        last: av.VideoFrame | None = None
        for candidate in ordered:
            if frames is None or last is None or candidate.time_sec - (last.time or 0.0) > 2.0:
                container.seek(max(0, int(candidate.time_sec / time_base)), stream=stream, backward=True, any_frame=False)
                frames = container.decode(stream)
                last = None
            if last is None or (last.time or 0.0) < candidate.time_sec:
                for frame in frames:
                    last = frame
                    if frame.time is not None and frame.time >= candidate.time_sec - 0.001:
                        break
            if last is not None:
                consider(candidate, last)
    return best


def _motion_level(magnitude: float) -> str:
    if magnitude < 0.25:
        return "static"
    if magnitude < 1.2:
        return "gentle"
    if magnitude < 3.5:
        return "moderate"
    return "dynamic"


def _to_motion_gray(frame: av.VideoFrame, rotation: int) -> np.ndarray:
    longest = max(frame.width, frame.height)
    if longest > MOTION_WIDTH:
        scale = MOTION_WIDTH / longest
        width = max(2, round(frame.width * scale / 2) * 2)
        height = max(2, round(frame.height * scale / 2) * 2)
        frame = frame.reformat(width=width, height=height)
    gray = frame.to_ndarray(format="gray")
    if rotation:
        gray = np.ascontiguousarray(np.rot90(gray, k=(rotation // 90) % 4))
    return gray


def measure_motion(path: Path, shots: list[Shot], rotation: int = 0) -> dict[int, MotionInfo]:
    """为每个镜头采样 1–3 组间隔 0.25s 的帧对，用降采样稠密光流估算运镜/运动幅度。"""
    tasks: list[tuple[float, int, int, int]] = []  # (time_sec, shot_index, pair_index, endpoint 0|1)
    for shot_index, shot in enumerate(shots):
        margin = min(EDGE_MARGIN_SEC, shot.duration_sec / 6)
        usable = shot.duration_sec - 2 * margin
        if usable < 0.12:
            continue
        step = min(MOTION_STEP_SEC, usable * 0.6)
        pair_count = 1 if usable < 1.5 else (2 if usable < 5.0 else 3)
        for pair_idx in range(pair_count):
            anchor = shot.start_sec + margin + (usable - step) * (pair_idx + 0.5) / pair_count
            tasks.append((round(anchor, 3), shot_index, pair_idx, 0))
            tasks.append((round(anchor + step, 3), shot_index, pair_idx, 1))
    if not tasks:
        return {}

    tasks.sort(key=lambda item: item[0])
    pair_first: dict[tuple[int, int], tuple[float, np.ndarray]] = {}
    shot_mags: dict[int, list[float]] = {}

    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        time_base = float(stream.time_base)
        frames: Iterator[av.VideoFrame] | None = None
        last: av.VideoFrame | None = None
        for target_sec, shot_index, pair_idx, endpoint in tasks:
            if frames is None or last is None or target_sec - (last.time or 0.0) > 2.0:
                container.seek(max(0, int(target_sec / time_base)), stream=stream, backward=True, any_frame=False)
                frames = container.decode(stream)
                last = None
            if last is None or (last.time or 0.0) < target_sec:
                for frame in frames:
                    last = frame
                    if frame.time is not None and frame.time >= target_sec - 0.001:
                        break
            if last is None:
                continue
            gray = _to_motion_gray(last, rotation)
            actual_t = float(last.time if last.time is not None else target_sec)
            key = (shot_index, pair_idx)
            if endpoint == 0:
                pair_first[key] = (actual_t, gray)
            elif key in pair_first:
                t0, g0 = pair_first.pop(key)
                dt = max(actual_t - t0, 0.04)
                if g0.shape == gray.shape:
                    flow = cv2.calcOpticalFlowFarneback(g0, gray, None, 0.5, 2, 13, 2, 5, 1.1, 0)
                    mag = np.hypot(flow[..., 0], flow[..., 1])
                    diag = math.hypot(gray.shape[1], gray.shape[0])
                    normalized = float(mag.mean()) * (MOTION_STEP_SEC / dt) / max(diag, 1.0) * 100.0
                    shot_mags.setdefault(shot_index, []).append(normalized)

    results: dict[int, MotionInfo] = {}
    for shot_index, values in shot_mags.items():
        mean_mag = round(float(np.mean(values)), 2)
        stability = round(float(np.std(values)) if len(values) > 1 else 0.0, 2)
        results[shot_index] = MotionInfo(magnitude=mean_mag, stability=stability, level=_motion_level(mean_mag))
    return results


def compute_metrics(image: np.ndarray, palette_size: int = 5) -> FrameMetrics:
    height, width = image.shape[:2]
    scale = 480 / width if width > 480 else 1.0
    small = cv2.resize(image, (max(1, round(width * scale)), max(1, round(height * scale))), interpolation=cv2.INTER_AREA)

    lab = cv2.cvtColor(small, cv2.COLOR_RGB2LAB).astype(np.float32)
    lightness = lab[..., 0] * (100.0 / 255.0)
    tint = lab[..., 1] - 128.0
    warmth = lab[..., 2] - 128.0
    hsv = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)

    shadows_pct = round(float((lightness < 30.0).mean() * 100.0), 1)
    highlights_pct = round(float((lightness > 70.0).mean() * 100.0), 1)
    midtones_pct = round(max(0.0, 100.0 - shadows_pct - highlights_pct), 1)

    sharp_scale = 640 / width if width > 640 else 1.0
    sharp_gray = cv2.cvtColor(
        cv2.resize(image, (max(1, round(width * sharp_scale)), max(1, round(height * sharp_scale))), interpolation=cv2.INTER_AREA),
        cv2.COLOR_RGB2GRAY,
    )
    sharpness = float(cv2.Laplacian(sharp_gray, cv2.CV_64F).var())

    return FrameMetrics(
        brightness=round(float(lightness.mean()), 1),
        contrast=round(float(lightness.std()), 1),
        saturation=round(float(hsv[..., 1].mean()) / 255 * 100, 1),
        shadows_clipped=round(float((gray <= 4).mean() * 100), 2),
        highlights_clipped=round(float((gray >= 251).mean() * 100), 2),
        warmth=round(float(warmth.mean()), 1),
        tint=round(float(tint.mean()), 1),
        sharpness=round(sharpness, 1),
        palette=dominant_colors(small, palette_size),
        exposure_zones=ExposureZones(shadows=shadows_pct, midtones=midtones_pct, highlights=highlights_pct),
    )


def dominant_colors(image: np.ndarray, count: int) -> list[PaletteColor]:
    height, width = image.shape[:2]
    scale = 96 / max(width, height)
    tiny = cv2.resize(image, (max(1, round(width * scale)), max(1, round(height * scale))), interpolation=cv2.INTER_AREA)
    pixels = tiny.reshape(-1, 3).astype(np.float32)
    count = min(count, len(np.unique(pixels, axis=0)))
    if count == 0:
        return []
    cv2.setRNGSeed(7)
    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0)
    _, labels, centers = cv2.kmeans(pixels, count, None, criteria, 2, cv2.KMEANS_PP_CENTERS)
    shares = np.bincount(labels.ravel(), minlength=count) / len(labels)
    order = np.argsort(-shares)
    return [
        PaletteColor(hex="#{:02x}{:02x}{:02x}".format(*np.clip(centers[i], 0, 255).astype(int)), share=round(float(shares[i]), 3))
        for i in order
        if shares[i] >= 0.02
    ]
