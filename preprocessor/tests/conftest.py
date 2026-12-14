from __future__ import annotations

from pathlib import Path

import av
import numpy as np
import pytest

SHOT_COLORS = [(200, 60, 40), (30, 60, 200), (60, 170, 80)]


def make_video(
    path: Path,
    colors: list[tuple[int, int, int]],
    seconds_per_shot: float = 2.0,
    fps: int = 30,
    size: tuple[int, int] = (320, 180),
    audio: bool = True,
    rotation: int = 0,
    moving: bool = True,
    audio_beats: list[float] | None = None,
    left_stripe: tuple[int, int, int] | None = None,
) -> Path:
    width, height = size
    container = av.open(str(path), "w")
    video = container.add_stream("libx264", rate=fps)
    video.width, video.height, video.pix_fmt = width, height, "yuv420p"
    video.options = {"g": str(fps), "preset": "ultrafast"}
    if rotation:
        video.set_display_rotation(rotation)
    audio_stream = container.add_stream("aac", rate=48000) if audio else None
    frames_per_shot = int(seconds_per_shot * fps)
    for index in range(frames_per_shot * len(colors)):
        image = np.zeros((height, width, 3), np.uint8)
        image[:] = colors[index // frames_per_shot]
        if left_stripe is not None:
            image[:, : width // 4] = left_stripe
        if moving:
            x = (index * 4) % (width - 40)
            image[height // 3 : height // 3 * 2, x : x + 40] = 255  # 移动的白块，让画面有细节
        for packet in video.encode(av.VideoFrame.from_ndarray(image, format="rgb24")):
            container.mux(packet)
    for packet in video.encode():
        container.mux(packet)
    if audio_stream is not None:
        total = int(48000 * seconds_per_shot * len(colors))
        beat_list = audio_beats or []
        for start in range(0, total, 1024):
            t = (np.arange(1024) + start) / 48000
            amp = np.full_like(t, 0.04 if beat_list else 0.2)
            for beat in beat_list:
                mask = (t >= beat) & (t < beat + 0.12)
                amp[mask] = 0.85
            samples = (amp * np.sin(2 * np.pi * 440 * t)).astype(np.float32).reshape(1, -1)
            frame = av.AudioFrame.from_ndarray(samples, format="flt", layout="mono")
            frame.sample_rate, frame.pts = 48000, start
            for packet in audio_stream.encode(frame):
                container.mux(packet)
        for packet in audio_stream.encode():
            container.mux(packet)
    container.close()
    return path


@pytest.fixture(scope="session")
def three_shot_video(tmp_path_factory) -> Path:
    return make_video(tmp_path_factory.mktemp("video") / "three_shots.mp4", SHOT_COLORS)


@pytest.fixture(scope="session")
def single_shot_video(tmp_path_factory) -> Path:
    return make_video(tmp_path_factory.mktemp("video") / "one_shot.mp4", [(120, 120, 120)], seconds_per_shot=3, audio=False)


@pytest.fixture(scope="session")
def video_factory():
    return make_video
