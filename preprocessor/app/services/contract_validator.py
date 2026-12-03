from __future__ import annotations

import json
from pathlib import Path
from typing import Any


ALLOWED_TASK_TYPES = {"reference", "improve"}
SUPPORTED_PACKAGE_FORMAT_MAJOR = "1"
LOCAL_PACKAGE_CONTRACT_VERSION = "photography-local-package/v1"


def _is_non_empty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _append_check(
    checks: dict[str, list[dict[str, Any]]],
    *,
    section: str,
    label: str,
    passed: bool,
    detail: str,
    blocking: bool,
    blocking_issues: list[str],
    warnings: list[str],
) -> None:
    checks[section].append(
        {
            "label": label,
            "passed": passed,
            "detail": detail,
            "severity": "ok" if passed else ("error" if blocking else "warn"),
        }
    )
    if passed:
        return
    if blocking:
        blocking_issues.append(f"{label}：{detail}")
    else:
        warnings.append(f"{label}：{detail}")


def _load_json(path: Path, *, label: str, checks: dict[str, list[dict[str, Any]]], section: str, blocking_issues: list[str], warnings: list[str]) -> dict[str, Any] | list[dict[str, Any]] | None:
    if not path.exists():
        _append_check(
            checks,
            section=section,
            label=label,
            passed=False,
            detail="文件缺失",
            blocking=True,
            blocking_issues=blocking_issues,
            warnings=warnings,
        )
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        _append_check(
            checks,
            section=section,
            label=label,
            passed=False,
            detail="不是合法的 UTF-8 JSON 文件",
            blocking=True,
            blocking_issues=blocking_issues,
            warnings=warnings,
        )
        return None

    _append_check(
        checks,
        section=section,
        label=label,
        passed=True,
        detail="文件可解析",
        blocking=True,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )
    return payload


def _load_segments(path: Path, *, checks: dict[str, list[dict[str, Any]]], blocking_issues: list[str], warnings: list[str]) -> list[dict[str, Any]] | None:
    if not path.exists():
        _append_check(
            checks,
            section="segments",
            label="segments.json",
            passed=False,
            detail="未提供 segments.json，将按降级模式继续",
            blocking=False,
            blocking_issues=blocking_issues,
            warnings=warnings,
        )
        return None

    payload = _load_json(
        path,
        label="segments.json",
        checks=checks,
        section="segments",
        blocking_issues=blocking_issues,
        warnings=warnings,
    )
    if payload is None:
        return None

    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict) and isinstance(payload.get("segments"), list):
        items = payload["segments"]
    else:
        _append_check(
            checks,
            section="segments",
            label="segments.json 顶层结构",
            passed=False,
            detail="必须是数组，或者是带有 segments 数组字段的对象",
            blocking=True,
            blocking_issues=blocking_issues,
            warnings=warnings,
        )
        return None

    return [item for item in items if isinstance(item, dict)]


def validate_local_package_contract(package_root: str | Path) -> dict[str, Any]:
    root = Path(package_root).expanduser().resolve()
    checks: dict[str, list[dict[str, Any]]] = {"files": [], "manifest": [], "metadata": [], "segments": []}
    blocking_issues: list[str] = []
    warnings: list[str] = []

    manifest_path = root / "task_manifest.json"
    metadata_path = root / "metadata.json"
    segments_path = root / "segments.json"
    transcript_path = root / "transcript.txt"
    contact_sheet_path = root / "contact_sheet.jpg"
    frame_files = sorted(root.glob("frames/*.jpg"))
    audio_candidates = [root / "audio.wav", root / "audio.mp3", root / "audio.m4a"]
    audio_path = next((item for item in audio_candidates if item.exists()), None)

    preview_exists = contact_sheet_path.exists() or bool(frame_files)
    preview_detail = "已提供 contact_sheet.jpg 或至少一张 frames 关键帧" if preview_exists else "必须提供 contact_sheet.jpg，或至少一张 frames/*.jpg"
    _append_check(
        checks,
        section="files",
        label="分析包预览文件",
        passed=preview_exists,
        detail=preview_detail,
        blocking=True,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )

    manifest = _load_json(
        manifest_path,
        label="task_manifest.json",
        checks=checks,
        section="manifest",
        blocking_issues=blocking_issues,
        warnings=warnings,
    )
    metadata = _load_json(
        metadata_path,
        label="metadata.json",
        checks=checks,
        section="metadata",
        blocking_issues=blocking_issues,
        warnings=warnings,
    )
    segment_items = _load_segments(
        segments_path,
        checks=checks,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )

    manifest_obj = manifest if isinstance(manifest, dict) else {}
    metadata_obj = metadata if isinstance(metadata, dict) else {}

    required_manifest_fields = {
        "task_id": "task_manifest.json.task_id",
        "task_type": "task_manifest.json.task_type",
        "package_name": "task_manifest.json.package_name",
        "video_name": "task_manifest.json.video_name",
        "tool_version": "task_manifest.json.tool_version",
        "package_format_version": "task_manifest.json.package_format_version",
    }
    for field_name, label in required_manifest_fields.items():
        passed = _is_non_empty_string(manifest_obj.get(field_name))
        _append_check(
            checks,
            section="manifest",
            label=label,
            passed=passed,
            detail="字段已提供" if passed else "必须提供非空字符串",
            blocking=True,
            blocking_issues=blocking_issues,
            warnings=warnings,
        )

    task_type = manifest_obj.get("task_type")
    _append_check(
        checks,
        section="manifest",
        label="task_manifest.json.task_type 枚举",
        passed=task_type in ALLOWED_TASK_TYPES,
        detail=f"当前值为 {task_type!r}" if task_type in ALLOWED_TASK_TYPES else "只允许 reference 或 improve",
        blocking=True,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )

    package_format_version = str(manifest_obj.get("package_format_version") or "").strip()
    version_major = package_format_version.split(".", 1)[0] if package_format_version else ""
    _append_check(
        checks,
        section="manifest",
        label="task_manifest.json.package_format_version 兼容性",
        passed=version_major == SUPPORTED_PACKAGE_FORMAT_MAJOR,
        detail=f"当前值为 {package_format_version}" if version_major == SUPPORTED_PACKAGE_FORMAT_MAJOR else "当前工具只支持 1.x 契约包",
        blocking=True,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )

    for field_name in ("timezone", "locale", "contract_version"):
        _append_check(
            checks,
            section="manifest",
            label=f"task_manifest.json.{field_name}",
            passed=_is_non_empty_string(manifest_obj.get(field_name)),
            detail="字段已提供" if _is_non_empty_string(manifest_obj.get(field_name)) else f"建议补充 {field_name}",
            blocking=False,
            blocking_issues=blocking_issues,
            warnings=warnings,
        )

    required_metadata_text_fields = {
        "file_name": "metadata.json.file_name",
        "resolution": "metadata.json.resolution",
    }
    for field_name, label in required_metadata_text_fields.items():
        passed = _is_non_empty_string(metadata_obj.get(field_name))
        _append_check(
            checks,
            section="metadata",
            label=label,
            passed=passed,
            detail="字段已提供" if passed else "必须提供非空字符串",
            blocking=True,
            blocking_issues=blocking_issues,
            warnings=warnings,
        )

    required_metadata_number_fields = {
        "duration_sec": ("metadata.json.duration_sec", lambda value: value > 0, "必须是大于 0 的数字"),
        "fps": ("metadata.json.fps", lambda value: value > 0, "必须是大于 0 的数字"),
        "frame_count": ("metadata.json.frame_count", lambda value: int(value) > 0, "必须是大于 0 的整数"),
        "segment_count": ("metadata.json.segment_count", lambda value: int(value) >= 0, "必须是大于等于 0 的整数"),
    }
    for field_name, (label, validator, error_text) in required_metadata_number_fields.items():
        value = metadata_obj.get(field_name)
        passed = _is_number(value) and validator(value)
        _append_check(
            checks,
            section="metadata",
            label=label,
            passed=passed,
            detail=f"当前值为 {value}" if passed else error_text,
            blocking=True,
            blocking_issues=blocking_issues,
            warnings=warnings,
        )

    resolution = str(metadata_obj.get("resolution") or "")
    resolution_passed = "x" in resolution and all(part.isdigit() and int(part) > 0 for part in resolution.lower().split("x", 1))
    _append_check(
        checks,
        section="metadata",
        label="metadata.json.resolution 格式",
        passed=resolution_passed,
        detail=f"当前值为 {resolution}" if resolution_passed else "分辨率应为 1080x1920 这类宽x高格式",
        blocking=True,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )

    manifest_video_name = str(manifest_obj.get("video_name") or "").strip()
    metadata_file_name = str(metadata_obj.get("file_name") or "").strip()
    _append_check(
        checks,
        section="metadata",
        label="manifest.video_name 与 metadata.file_name 一致性",
        passed=bool(manifest_video_name and metadata_file_name and manifest_video_name == metadata_file_name),
        detail="文件名已对齐" if manifest_video_name == metadata_file_name and manifest_video_name else "两个文件中的视频名必须一致",
        blocking=True,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )

    metadata_frame_count = metadata_obj.get("frame_count")
    frame_count_matches = _is_number(metadata_frame_count) and int(metadata_frame_count) == len(frame_files)
    _append_check(
        checks,
        section="files",
        label="metadata.frame_count 与 frames 数量一致性",
        passed=frame_count_matches,
        detail=f"metadata 声明 {metadata_frame_count} 张，实际导出 {len(frame_files)} 张" if frame_count_matches else f"metadata 声明 {metadata_frame_count} 张，实际导出 {len(frame_files)} 张",
        blocking=True,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )

    if segment_items is not None:
        expected_segment_count = int(metadata_obj.get("segment_count") or 0) if _is_number(metadata_obj.get("segment_count")) else None
        count_passed = expected_segment_count is not None and len(segment_items) == expected_segment_count
        _append_check(
            checks,
            section="segments",
            label="segments.json 数量与 metadata.segment_count 一致性",
            passed=count_passed,
            detail=f"metadata 声明 {expected_segment_count} 段，实际检测 {len(segment_items)} 段" if count_passed else f"metadata 声明 {expected_segment_count} 段，实际检测 {len(segment_items)} 段",
            blocking=True,
            blocking_issues=blocking_issues,
            warnings=warnings,
        )

        for index, item in enumerate(segment_items):
            segment_label = f"segments[{index}]"
            segment_index = item.get("segment_index")
            start_sec = item.get("start_sec")
            end_sec = item.get("end_sec")
            duration_sec = item.get("duration_sec")
            keyframe_path = item.get("keyframe_path") or item.get("keyframe") or item.get("frame")

            _append_check(
                checks,
                section="segments",
                label=f"{segment_label}.segment_index",
                passed=isinstance(segment_index, int),
                detail=f"当前值为 {segment_index}" if isinstance(segment_index, int) else "必须为整数",
                blocking=True,
                blocking_issues=blocking_issues,
                warnings=warnings,
            )
            times_passed = _is_number(start_sec) and _is_number(end_sec) and float(end_sec) > float(start_sec)
            _append_check(
                checks,
                section="segments",
                label=f"{segment_label}.start/end_sec",
                passed=times_passed,
                detail=f"{start_sec}s -> {end_sec}s" if times_passed else "必须提供合法的起止时间，且 end_sec > start_sec",
                blocking=True,
                blocking_issues=blocking_issues,
                warnings=warnings,
            )
            duration_passed = _is_number(duration_sec) and float(duration_sec) > 0
            _append_check(
                checks,
                section="segments",
                label=f"{segment_label}.duration_sec",
                passed=duration_passed,
                detail=f"当前值为 {duration_sec}" if duration_passed else "必须为大于 0 的数字",
                blocking=True,
                blocking_issues=blocking_issues,
                warnings=warnings,
            )
            if times_passed and duration_passed:
                expected_duration = round(float(end_sec) - float(start_sec), 3)
                actual_duration = round(float(duration_sec), 3)
                duration_match = abs(expected_duration - actual_duration) <= 0.5
                _append_check(
                    checks,
                    section="segments",
                    label=f"{segment_label}.duration 与 start/end 一致性",
                    passed=duration_match,
                    detail=f"差值 {abs(expected_duration - actual_duration):.3f}s" if duration_match else f"当前差值 {abs(expected_duration - actual_duration):.3f}s",
                    blocking=True,
                    blocking_issues=blocking_issues,
                    warnings=warnings,
                )

            keyframe_exists = _is_non_empty_string(keyframe_path) and (root / str(keyframe_path)).exists()
            _append_check(
                checks,
                section="segments",
                label=f"{segment_label}.keyframe_path",
                passed=keyframe_exists,
                detail=str(keyframe_path) if keyframe_exists else "必须提供存在于分析包内的片段关键帧路径",
                blocking=True,
                blocking_issues=blocking_issues,
                warnings=warnings,
            )

    _append_check(
        checks,
        section="files",
        label="transcript.txt",
        passed=transcript_path.exists(),
        detail="已提供 transcript.txt" if transcript_path.exists() else "未提供 transcript.txt，将按降级模式继续",
        blocking=False,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )
    _append_check(
        checks,
        section="files",
        label="音频导出",
        passed=audio_path is not None,
        detail=f"已导出 {audio_path.name}" if audio_path else "未导出音频文件，这不会阻断首版链路",
        blocking=False,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )

    status_name = "failed" if blocking_issues else ("warning" if warnings else "pass")
    return {
        "contract_version": LOCAL_PACKAGE_CONTRACT_VERSION,
        "status": status_name,
        "blocking_issues": blocking_issues,
        "warnings": warnings,
        "checks": checks,
        "optional_files": {
            "transcript": transcript_path.exists(),
            "audio": audio_path is not None,
        },
    }
