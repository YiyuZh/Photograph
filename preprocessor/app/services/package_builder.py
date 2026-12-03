from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import shutil
from typing import Any
from zoneinfo import ZoneInfo
import zipfile

from preprocessor.app.config import PackageProfile, ProcessingPreset
from preprocessor.app.services.frame_extractor import ExtractedFrame
from preprocessor.app.services.manifest import build_task_manifest_preview
from preprocessor.app.services.planner import ProcessingPlan
from preprocessor.app.services.scene_detector import DetectedSegment
from preprocessor.app.services.video_probe import VideoProbeResult


def create_package_directories(output_root: Path) -> dict[str, Path]:
    package_root = output_root / "analysis_package"
    frames_dir = package_root / "frames"
    segment_keyframes_dir = package_root / "segment_keyframes"
    if package_root.exists():
        shutil.rmtree(package_root, ignore_errors=True)
    package_root.mkdir(parents=True, exist_ok=True)
    frames_dir.mkdir(parents=True, exist_ok=True)
    segment_keyframes_dir.mkdir(parents=True, exist_ok=True)
    return {
        "package_root": package_root,
        "frames_dir": frames_dir,
        "segment_keyframes_dir": segment_keyframes_dir,
    }


def write_metadata_json(
    *,
    package_root: Path,
    metadata: VideoProbeResult,
    frame_count: int,
    segment_count: int,
) -> Path:
    payload = metadata.to_metadata_dict()
    payload["frame_count"] = frame_count
    payload["segment_count"] = segment_count
    path = package_root / "metadata.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def write_segments_json(*, package_root: Path, segments: list[DetectedSegment]) -> Path:
    path = package_root / "segments.json"
    payload = [item.to_dict() for item in segments]
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def write_manifest_json(
    *,
    package_root: Path,
    task_type: str,
    metadata: VideoProbeResult,
    preset: ProcessingPreset,
    package_profile: PackageProfile,
    plan: ProcessingPlan,
    tool_version: str,
    generated_files: dict[str, str],
    warnings: list[str],
    timezone: str = "Asia/Shanghai",
    locale: str = "zh-CN",
) -> Path:
    manifest = build_task_manifest_preview(
        task_type=task_type,
        video=metadata,
        preset=preset,
        package_profile=package_profile,
        plan=plan,
        tool_version=tool_version,
        timezone=timezone,
        locale=locale,
    )
    manifest["generated_files"] = generated_files
    manifest["warnings"] = warnings
    manifest["generated_at"] = datetime.now(ZoneInfo(timezone)).isoformat()
    path = package_root / "task_manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def copy_optional_transcript(*, transcript_path: str | Path | None, package_root: Path) -> Path | None:
    if not transcript_path:
        return None
    source = Path(transcript_path).expanduser().resolve()
    if not source.exists():
        raise ValueError(f"TRANSCRIPT_FILE_NOT_FOUND: {source}")
    destination = package_root / "transcript.txt"
    shutil.copyfile(source, destination)
    return destination


def zip_package(package_root: Path, zip_path: Path) -> Path:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for file_path in sorted(package_root.rglob("*")):
            if file_path.is_file():
                archive.write(file_path, file_path.relative_to(package_root))
    return zip_path


def write_build_diagnostics(*, package_root: Path, payload: dict[str, Any]) -> Path:
    path = package_root / "build_diagnostics.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _collect_inventory(package_root: Path) -> tuple[list[dict[str, Any]], int]:
    files: list[dict[str, Any]] = []
    total_bytes = 0
    for file_path in sorted(package_root.rglob("*")):
        if not file_path.is_file():
            continue
        size_bytes = file_path.stat().st_size
        total_bytes += size_bytes
        files.append(
            {
                "path": file_path.relative_to(package_root).as_posix(),
                "size_bytes": size_bytes,
            }
        )
    return files, total_bytes


def summarize_build_output(
    *,
    package_root: Path,
    zip_path: Path | None,
    frames: list[ExtractedFrame],
    segments: list[DetectedSegment],
    warnings: list[str],
    diagnostics_path: Path | None = None,
    transcript_path: Path | None = None,
    audio_path: Path | None = None,
    contract_validation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    files, package_bytes = _collect_inventory(package_root)
    return {
        "package_root": str(package_root),
        "zip_path": str(zip_path) if zip_path else None,
        "zip_size_bytes": zip_path.stat().st_size if zip_path and zip_path.exists() else None,
        "package_size_bytes": package_bytes,
        "frame_count": len(frames),
        "segment_count": len(segments),
        "diagnostics_path": str(diagnostics_path) if diagnostics_path else None,
        "transcript_path": str(transcript_path) if transcript_path else None,
        "audio_path": str(audio_path) if audio_path else None,
        "warnings": warnings,
        "contract_validation": contract_validation,
        "generated_files": files,
    }
