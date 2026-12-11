"""抽取候选帧、计算画面指标、为每个镜头挑代表帧。"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import av
import cv2
import numpy as np

from zhishe_contract import FrameMetrics, PaletteColor

from zhishe_preprocessor.scenes import Shot

EDGE_MARGIN_SEC = 0.15  # 避开切点附近的过渡帧
CANDIDATES_PER_SLOT = 4
SECONDS_PER_KEYFRAME = 6.0
MAX_KEYFRAMES_PER_SHOT = 4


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


def _to_rgb(frame: av.VideoFrame, max_width: int, rotation: int) -> np.ndarray:
    width = frame.width
    if width > max_width:
        height = round(frame.height * max_width / width / 2) * 2
        frame = frame.reformat(width=max_width, height=height)
    image = frame.to_ndarray(format="rgb24")
    if rotation:
        image = np.ascontiguousarray(np.rot90(image, k=(rotation // 90) % 4))
    return image


def select_keyframes(path: Path, candidates: list[Candidate], max_width: int, rotation: int = 0) -> dict[tuple[int, int], Candidate]:
    """按时间顺序取候选帧并当场打分，每个槽位只留得分最高的一张，内存里不堆积候选图。

    相邻候选相隔较远时 seek，较近时继续向前解码。
    """
    best: dict[tuple[int, int], Candidate] = {}

    def consider(candidate: Candidate, frame: av.VideoFrame) -> None:
        candidate.image = _to_rgb(frame, max_width, rotation)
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
