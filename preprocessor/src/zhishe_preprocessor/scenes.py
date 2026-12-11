"""镜头切分：交给 PySceneDetect 的 AdaptiveDetector。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from scenedetect import AdaptiveDetector, SceneManager, open_video

# 越敏感，阈值越低，切出的镜头越多
SENSITIVITY = {
    "low": {"adaptive_threshold": 4.0, "min_content_val": 20.0},
    "standard": {"adaptive_threshold": 3.0, "min_content_val": 15.0},
    "high": {"adaptive_threshold": 2.2, "min_content_val": 10.0},
}

logging.getLogger("pyscenedetect").setLevel(logging.ERROR)


@dataclass(frozen=True)
class Shot:
    start_sec: float
    end_sec: float
    detection: str

    @property
    def duration_sec(self) -> float:
        return self.end_sec - self.start_sec


def detect_shots(path: Path, duration_sec: float, sensitivity: str = "standard", min_shot_sec: float = 0.5) -> list[Shot]:
    if sensitivity not in SENSITIVITY:
        raise ValueError(f"未知的切分敏感度：{sensitivity}")
    video = open_video(str(path), backend="pyav")
    manager = SceneManager()
    manager.auto_downscale = True
    manager.add_detector(AdaptiveDetector(min_scene_len=float(min_shot_sec), **SENSITIVITY[sensitivity]))
    manager.detect_scenes(video)
    scenes = manager.get_scene_list(start_in_scene=True)
    shots = [Shot(start.seconds, end.seconds, "cut") for start, end in scenes]
    if len(shots) <= 1:
        return [Shot(0.0, duration_sec, "single")]
    return _tidy(shots, duration_sec)


def _tidy(shots: list[Shot], duration_sec: float) -> list[Shot]:
    """让镜头首尾相接并覆盖整段视频，时间保留三位小数。"""
    tidy: list[Shot] = []
    for index, shot in enumerate(shots):
        start = 0.0 if index == 0 else tidy[-1].end_sec
        end = duration_sec if index == len(shots) - 1 else min(shot.end_sec, duration_sec)
        if end - start > 0.04:
            tidy.append(Shot(round(start, 3), round(end, 3), shot.detection))
    return tidy
