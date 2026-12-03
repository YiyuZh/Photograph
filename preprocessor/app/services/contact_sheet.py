from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from preprocessor.app.services.ffmpeg_runner import run_command
from preprocessor.app.services.planner import ProcessingPlan


def _select_evenly_spaced_frame_files(frame_files: list[Path], *, thumbnail_count: int) -> list[Path]:
    if not frame_files:
        return []
    if thumbnail_count >= len(frame_files):
        return list(frame_files)
    if thumbnail_count <= 1:
        return [frame_files[0]]

    total = len(frame_files)
    indices = []
    seen: set[int] = set()
    for index in range(thumbnail_count):
        selected = round(index * (total - 1) / (thumbnail_count - 1))
        if selected not in seen:
            seen.add(selected)
            indices.append(selected)
    if len(indices) < thumbnail_count:
        for selected in range(total):
            if selected in seen:
                continue
            indices.append(selected)
            seen.add(selected)
            if len(indices) == thumbnail_count:
                break
    return [frame_files[item] for item in sorted(indices)]


def build_contact_sheet(
    *,
    frames_dir: Path,
    output_path: Path,
    plan: ProcessingPlan,
    ffmpeg_bin: str = "ffmpeg",
    diagnostics_out: dict[str, Any] | None = None,
) -> Path:
    frame_files = sorted(frames_dir.glob("frame_*.jpg"))
    if not frame_files:
        raise RuntimeError("CONTACT_SHEET_SOURCE_EMPTY: 缺少可拼接的全局关键帧。")

    thumbnail_count = min(len(frame_files), plan.contact_sheet_thumbnails)
    selected_frames = _select_evenly_spaced_frame_files(frame_files, thumbnail_count=thumbnail_count)
    columns = max(1, plan.contact_sheet_columns)
    rows = max(1, math.ceil(len(selected_frames) / columns))
    selected_names = [item.name for item in selected_frames]
    if diagnostics_out is not None:
        diagnostics_out.clear()
        diagnostics_out.update(
            {
                "contact_sheet_strategy": "evenly_spaced_global_frames",
                "contact_sheet_thumbnail_count": len(selected_frames),
                "contact_sheet_selected_frames": selected_names,
            }
        )

    select_expression = "+".join(f"eq(n\\,{frame_files.index(item)})" for item in selected_frames)

    command = [
        ffmpeg_bin,
        "-y",
        "-framerate",
        "1",
        "-start_number",
        "1",
        "-i",
        str(frames_dir / "frame_%04d.jpg"),
        "-frames:v",
        "1",
        "-vf",
        (
            f"select='{select_expression}',"
            f"scale=320:-1:force_original_aspect_ratio=decrease,"
            f"tile={columns}x{rows}:padding=8:margin=16:color=white"
        ),
        "-q:v",
        "2",
        str(output_path),
    ]
    run_command(
        command,
        missing_binary_message="FFMPEG_NOT_FOUND: 请先安装 ffmpeg 并确保命令可执行。",
        failure_prefix="CONTACT_SHEET_FAILED",
    )
    if not output_path.exists():
        raise RuntimeError("CONTACT_SHEET_OUTPUT_MISSING")
    return output_path
