"""音轨分析：基于 PyAV + numpy 计算整体响度、峰值、静音占比与切点踩点率。"""

from __future__ import annotations

import math
from pathlib import Path

import av
import numpy as np

from zhishe_contract import AudioSummary

TARGET_RATE = 16000
HOP_SEC = 0.05  # 50ms 帧窗
HOP_SAMPLES = int(TARGET_RATE * HOP_SEC)
SILENCE_THRESHOLD = 10.0 ** (-45.0 / 20.0)  # -45 dBFS
MIN_BEAT_INTERVAL_HOPS = 5  # 至少间隔 0.25s
BEAT_TOLERANCE_SEC = 0.15


def _dbfs(value: float) -> float:
    return round(20.0 * math.log10(max(value, 1e-6)), 1)


def _detect_beats(rms_frames: np.ndarray) -> list[float]:
    """用能量正向差分 + 局部自适应阈值检出重拍时间点（秒）。"""
    if len(rms_frames) < 4:
        return []
    onset = np.maximum(0.0, np.diff(rms_frames, prepend=rms_frames[0]))
    global_std = float(onset.std())
    if global_std < 1e-4:
        return []
    win = min(21, max(5, len(onset)))
    kernel = np.ones(win, dtype=np.float32) / win
    local_mean = np.convolve(onset, kernel, mode="same")
    threshold = np.maximum(local_mean + 1.5 * global_std, 0.015)

    beats: list[float] = []
    last_idx = -MIN_BEAT_INTERVAL_HOPS
    for idx in range(1, len(onset) - 1):
        val = float(onset[idx])
        if val >= float(threshold[idx]) and val >= float(onset[idx - 1]) and val >= float(onset[idx + 1]):
            if idx - last_idx >= MIN_BEAT_INTERVAL_HOPS:
                beats.append(round(idx * HOP_SEC, 3))
                last_idx = idx
    return beats


def analyze_audio(path: Path, cut_times: list[float]) -> AudioSummary | None:
    """解码音轨为单声道 16kHz float32，流式统计 50ms RMS 序列；无音轨返回 None。"""
    with av.open(str(path)) as container:
        if not container.streams.audio:
            return None
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="fltp", layout="mono", rate=TARGET_RATE)

        sum_sq = 0.0
        total_samples = 0
        peak = 0.0
        rms_list: list[float] = []
        pending = np.empty(0, dtype=np.float32)

        def consume(chunk: np.ndarray) -> None:
            nonlocal sum_sq, total_samples, peak, pending
            if chunk.size == 0:
                return
            arr = chunk.reshape(-1).astype(np.float32, copy=False)
            sum_sq += float(np.dot(arr, arr))
            total_samples += int(arr.size)
            chunk_peak = float(np.max(np.abs(arr)))
            if chunk_peak > peak:
                peak = chunk_peak
            combined = np.concatenate((pending, arr)) if pending.size else arr
            full = (combined.size // HOP_SAMPLES) * HOP_SAMPLES
            if full:
                blocks = combined[:full].reshape(-1, HOP_SAMPLES)
                block_rms = np.sqrt(np.mean(blocks * blocks, axis=1))
                rms_list.extend(float(v) for v in block_rms)
            pending = combined[full:]

        for frame in container.decode(stream):
            for resampled in resampler.resample(frame):
                consume(resampled.to_ndarray())
        for resampled in resampler.resample(None):
            consume(resampled.to_ndarray())
        if pending.size >= HOP_SAMPLES // 2:
            rms_list.append(float(np.sqrt(np.mean(pending * pending))))

    if total_samples == 0:
        return None

    rms_global = math.sqrt(sum_sq / total_samples)
    rms_arr = np.asarray(rms_list, dtype=np.float32)
    silence_ratio = round(float((rms_arr < SILENCE_THRESHOLD).mean() * 100.0), 1) if rms_arr.size else 0.0
    beats = _detect_beats(rms_arr)

    cuts_on_beat = 0
    if cut_times and beats:
        beat_arr = np.asarray(beats, dtype=np.float32)
        for cut in cut_times:
            if float(np.min(np.abs(beat_arr - cut))) <= BEAT_TOLERANCE_SEC:
                cuts_on_beat += 1
    beat_alignment = round(cuts_on_beat / len(cut_times) * 100.0, 1) if cut_times else None

    return AudioSummary(
        rms_dbfs=_dbfs(rms_global),
        peak_dbfs=_dbfs(peak),
        silence_ratio=silence_ratio,
        beat_count=len(beats),
        cuts_on_beat=cuts_on_beat,
        beat_alignment=beat_alignment,
    )
