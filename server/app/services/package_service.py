from __future__ import annotations

import json
from pathlib import Path
import shutil
from typing import Any
from uuid import uuid4
import zipfile

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Package, PackageFile, Segment, Task
from app.utils.files import guess_file_type, read_json_file, relative_to_root, safe_extract_zip
from app.utils.time import now_iso


ALLOWED_TASK_TYPES = {"reference", "improve"}
SUPPORTED_PACKAGE_FORMAT_MAJOR = "1"


def get_latest_package(task: Task) -> Package | None:
    if not task.packages:
        return None
    return max(task.packages, key=lambda item: item.id)


def _resolve_storage_path(relative_path: str | None) -> Path | None:
    if not relative_path:
        return None
    settings = get_settings()
    return settings.storage_root / relative_path


def _package_error_detail(
    code: str,
    title: str,
    message: str,
    *,
    issues: list[str] | None = None,
    hints: list[str] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "code": code,
        "title": title,
        "message": message,
        "issues": issues or [],
        "hints": hints or [],
        "meta": meta or {},
    }


def _raise_package_error(
    status_code: int,
    code: str,
    title: str,
    message: str,
    *,
    issues: list[str] | None = None,
    hints: list[str] | None = None,
    meta: dict[str, Any] | None = None,
) -> None:
    raise HTTPException(
        status_code=status_code,
        detail=_package_error_detail(code, title, message, issues=issues, hints=hints, meta=meta),
    )


def _find_first_file(base_dir: Path, patterns: list[str]) -> Path | None:
    for pattern in patterns:
        matches = list(base_dir.rglob(pattern))
        if matches:
            return matches[0]
    return None


def _ensure_required_package_files(package_dir: Path) -> tuple[Path, Path, Path | None]:
    manifest_path = package_dir / "task_manifest.json"
    metadata_path = package_dir / "metadata.json"
    contact_sheet = _find_first_file(package_dir, ["contact_sheet.jpg", "contact_sheet.jpeg", "contact_sheet.png"])
    first_frame = _find_first_file(package_dir / "frames", ["*.jpg", "*.jpeg", "*.png"]) if (package_dir / "frames").exists() else None

    if not manifest_path.exists():
        _raise_package_error(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "PACKAGE_REQUIRED_FILE_MISSING",
            "分析包缺少核心文件",
            "系统至少需要 task_manifest.json、metadata.json，以及 Contact Sheet 或 frames 首帧。",
            issues=["缺少 task_manifest.json"],
            hints=["请回到本地预处理工具重新导出分析包", "确认压缩包根目录下直接包含 task_manifest.json"],
        )
    if not metadata_path.exists():
        _raise_package_error(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "PACKAGE_REQUIRED_FILE_MISSING",
            "分析包缺少核心文件",
            "系统至少需要 task_manifest.json、metadata.json，以及 Contact Sheet 或 frames 首帧。",
            issues=["缺少 metadata.json"],
            hints=["请确认 metadata.json 已写入压缩包", "不要只上传 frames 图片目录"],
        )
    if not contact_sheet and not first_frame:
        _raise_package_error(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "PACKAGE_REQUIRED_FILE_MISSING",
            "分析包缺少预览素材",
            "系统需要 contact_sheet 图片，或者至少一张 frames 目录下的关键帧作为预览。",
            issues=["未找到 contact_sheet.*，也未找到 frames/ 下的关键帧"],
            hints=["建议本地工具默认导出 contact_sheet.jpg 或 contact_sheet.png", "至少保留一张 frames 关键帧再重新打包"],
        )
    return manifest_path, metadata_path, contact_sheet or first_frame


def _read_upload_content(upload: UploadFile) -> tuple[str, bytes]:
    settings = get_settings()
    filename = upload.filename or "analysis_package.zip"
    if not filename.lower().endswith(".zip"):
        _raise_package_error(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "PACKAGE_INVALID_FORMAT",
            "上传文件格式不支持",
            "当前只支持上传本地预处理工具导出的 ZIP 分析包。",
            issues=[f"收到的文件名为 {filename}"],
            hints=["请重新选择 .zip 文件", "不要上传原视频或单独的 JSON / 图片文件"],
        )

    max_bytes = settings.max_package_upload_mb * 1024 * 1024
    try:
        upload.file.seek(0)
    except Exception:  # noqa: BLE001
        pass
    content = upload.file.read(max_bytes + 1)
    try:
        upload.file.seek(0)
    except Exception:  # noqa: BLE001
        pass
    if len(content) > max_bytes:
        _raise_package_error(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "PACKAGE_FILE_TOO_LARGE",
            "分析包超过上传上限",
            f"当前服务最多允许上传 {settings.max_package_upload_mb} MB 的分析包。",
            issues=[f"上传文件大小超过 {settings.max_package_upload_mb} MB"],
            hints=["请减少关键帧数量或压缩 Contact Sheet", "确认本地工具没有把原视频一起打进 ZIP"],
            meta={"max_package_upload_mb": settings.max_package_upload_mb},
        )
    return filename, content


def _load_json_or_raise(file_path: Path, label: str) -> dict | list:
    try:
        return read_json_file(file_path)
    except json.JSONDecodeError:
        _raise_package_error(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "PACKAGE_JSON_INVALID",
            "分析包中的 JSON 文件无法解析",
            f"{label} 存在 JSON 格式问题，系统无法继续导入。",
            issues=[f"{file_path.name} 不是合法 JSON"],
            hints=["请确认本地预处理工具完整输出 JSON 文件", "不要手动编辑后再压缩上传"],
            meta={"file": file_path.name},
        )


def _is_non_empty_string(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _append_contract_check(
    container: dict[str, list[dict[str, Any]]],
    *,
    section: str,
    label: str,
    passed: bool,
    detail: str,
    blocking: bool,
    blocking_issues: list[str],
    warnings: list[str],
) -> None:
    container[section].append(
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


def _load_segments_payload(segments_file: Path | None) -> list[dict[str, Any]] | None:
    if not segments_file or not segments_file.exists():
        return None
    payload = _load_json_or_raise(segments_file, "segments.json")
    if isinstance(payload, list):
        segment_items = payload
    elif isinstance(payload, dict) and isinstance(payload.get("segments"), list):
        segment_items = payload["segments"]
    else:
        _raise_package_error(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "PACKAGE_SEGMENTS_INVALID",
            "segments.json 结构不符合约定",
            "segments.json 必须是数组，或者是带有 segments 数组字段的对象。",
            issues=["segments.json 不是可解析的片段列表结构"],
            hints=["请让本地预处理工具输出标准 segments.json", "不要把其他调试 JSON 文件重命名为 segments.json"],
        )
    return [item for item in segment_items if isinstance(item, dict)]


def _validate_package_contract(
    package_dir: Path,
    manifest: dict[str, Any],
    metadata: dict[str, Any],
    segments_file: Path | None,
) -> dict[str, Any]:
    checks: dict[str, list[dict[str, Any]]] = {"manifest": [], "metadata": [], "segments": []}
    blocking_issues: list[str] = []
    warnings: list[str] = []

    required_manifest_fields = {
        "task_id": "task_manifest.json.task_id",
        "task_type": "task_manifest.json.task_type",
        "package_name": "task_manifest.json.package_name",
        "video_name": "task_manifest.json.video_name",
        "tool_version": "task_manifest.json.tool_version",
        "package_format_version": "task_manifest.json.package_format_version",
    }
    for field_name, label in required_manifest_fields.items():
        passed = _is_non_empty_string(manifest.get(field_name))
        _append_contract_check(
            checks,
            section="manifest",
            label=label,
            passed=passed,
            detail="字段已提供" if passed else "必须提供非空字符串",
            blocking=True,
            blocking_issues=blocking_issues,
            warnings=warnings,
        )

    task_type = manifest.get("task_type")
    _append_contract_check(
        checks,
        section="manifest",
        label="task_manifest.json.task_type 枚举",
        passed=task_type in ALLOWED_TASK_TYPES,
        detail=f"当前值为 {task_type!r}" if task_type in ALLOWED_TASK_TYPES else "只允许 reference 或 improve",
        blocking=True,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )

    package_format_version = str(manifest.get("package_format_version") or "").strip()
    version_major = package_format_version.split(".", 1)[0] if package_format_version else ""
    version_passed = version_major == SUPPORTED_PACKAGE_FORMAT_MAJOR
    _append_contract_check(
        checks,
        section="manifest",
        label="task_manifest.json.package_format_version 兼容性",
        passed=version_passed,
        detail=f"当前值为 {package_format_version or '空值'}" if version_passed else "当前服务仅支持 1.x 契约包",
        blocking=True,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )

    _append_contract_check(
        checks,
        section="manifest",
        label="task_manifest.json.timezone",
        passed=_is_non_empty_string(manifest.get("timezone")),
        detail="字段已提供" if _is_non_empty_string(manifest.get("timezone")) else "建议显式记录时区，默认推荐 Asia/Shanghai",
        blocking=False,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )
    _append_contract_check(
        checks,
        section="manifest",
        label="task_manifest.json.locale",
        passed=_is_non_empty_string(manifest.get("locale")),
        detail="字段已提供" if _is_non_empty_string(manifest.get("locale")) else "建议补充 locale，便于后续跨环境兼容",
        blocking=False,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )

    required_metadata_text_fields = {
        "file_name": "metadata.json.file_name",
        "resolution": "metadata.json.resolution",
    }
    for field_name, label in required_metadata_text_fields.items():
        passed = _is_non_empty_string(metadata.get(field_name))
        _append_contract_check(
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
        value = metadata.get(field_name)
        passed = _is_number(value) and validator(value)
        _append_contract_check(
            checks,
            section="metadata",
            label=label,
            passed=passed,
            detail=f"当前值为 {value}" if passed else error_text,
            blocking=True,
            blocking_issues=blocking_issues,
            warnings=warnings,
        )

    resolution = str(metadata.get("resolution") or "")
    resolution_passed = "x" in resolution and all(part.isdigit() and int(part) > 0 for part in resolution.lower().split("x", 1))
    _append_contract_check(
        checks,
        section="metadata",
        label="metadata.json.resolution 格式",
        passed=resolution_passed,
        detail=f"当前值为 {resolution}" if resolution_passed else "分辨率应为 1080x1920 这类宽x高格式",
        blocking=True,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )

    manifest_video_name = str(manifest.get("video_name") or "").strip()
    metadata_file_name = str(metadata.get("file_name") or "").strip()
    _append_contract_check(
        checks,
        section="metadata",
        label="manifest.video_name 与 metadata.file_name 一致性",
        passed=bool(manifest_video_name and metadata_file_name and manifest_video_name == metadata_file_name),
        detail="文件名已对齐" if manifest_video_name == metadata_file_name and manifest_video_name else "两个文件中的视频名必须一致",
        blocking=True,
        blocking_issues=blocking_issues,
        warnings=warnings,
    )

    segment_items = _load_segments_payload(segments_file)
    if segment_items is None:
        _append_contract_check(
            checks,
            section="segments",
            label="segments.json",
            passed=False,
            detail="未提供 segments.json，将按降级模式继续",
            blocking=False,
            blocking_issues=blocking_issues,
            warnings=warnings,
        )
    else:
        expected_segment_count = int(metadata.get("segment_count") or 0)
        _append_contract_check(
            checks,
            section="segments",
            label="segments.json 数量与 metadata.segment_count 一致性",
            passed=len(segment_items) == expected_segment_count,
            detail=f"metadata 声明 {expected_segment_count} 段，实际检测 {len(segment_items)} 段"
            if len(segment_items) != expected_segment_count
            else f"共 {len(segment_items)} 段",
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

            _append_contract_check(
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
            _append_contract_check(
                checks,
                section="segments",
                label=f"{segment_label}.start/end_sec",
                passed=times_passed,
                detail=f"{start_sec}s -> {end_sec}s" if times_passed else "必须提供合法的起止时间，且 end_sec > start_sec",
                blocking=True,
                blocking_issues=blocking_issues,
                warnings=warnings,
            )
            duration_passed = _is_number(duration_sec) and duration_sec > 0
            _append_contract_check(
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
                _append_contract_check(
                    checks,
                    section="segments",
                    label=f"{segment_label}.duration 与 start/end 一致性",
                    passed=duration_match,
                    detail=f"当前差值 {abs(expected_duration - actual_duration):.3f}s"
                    if not duration_match
                    else f"差值 {abs(expected_duration - actual_duration):.3f}s",
                    blocking=True,
                    blocking_issues=blocking_issues,
                    warnings=warnings,
                )

            keyframe_exists = _is_non_empty_string(keyframe_path) and (package_dir / str(keyframe_path)).exists()
            _append_contract_check(
                checks,
                section="segments",
                label=f"{segment_label}.keyframe_path",
                passed=keyframe_exists,
                detail=str(keyframe_path) if keyframe_exists else "必须提供存在于压缩包内的片段关键帧路径",
                blocking=True,
                blocking_issues=blocking_issues,
                warnings=warnings,
            )

    status_name = "failed" if blocking_issues else ("warning" if warnings else "pass")
    return {
        "contract_version": "photography-local-package/v1",
        "status": status_name,
        "blocking_issues": blocking_issues,
        "warnings": warnings,
        "checks": checks,
    }


def _inspect_package_directory(package_dir: Path, filename: str) -> dict[str, Any]:
    manifest_path, metadata_path, preview_path = _ensure_required_package_files(package_dir)
    metadata = _load_json_or_raise(metadata_path, "metadata.json")
    manifest = _load_json_or_raise(manifest_path, "task_manifest.json")
    if not isinstance(metadata, dict) or not isinstance(manifest, dict):
        _raise_package_error(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "PACKAGE_JSON_INVALID",
            "分析包中的 JSON 顶层结构不符合约定",
            "task_manifest.json 与 metadata.json 的顶层都必须是对象。",
            issues=["task_manifest.json 或 metadata.json 顶层不是 JSON 对象"],
            hints=["请使用本地预处理工具重新导出", "不要手动改写 JSON 顶层结构"],
        )

    segments_path = package_dir / "segments.json"
    transcript_path = package_dir / "transcript.txt"
    audio_path = _find_first_file(package_dir, ["audio.wav", "audio.mp3", "audio.m4a"])

    contract = _validate_package_contract(
        package_dir,
        manifest,
        metadata,
        segments_path if segments_path.exists() else None,
    )
    return {
        "manifest_path": manifest_path,
        "metadata_path": metadata_path,
        "preview_path": preview_path,
        "segments_path": segments_path,
        "transcript_path": transcript_path,
        "audio_path": audio_path,
        "manifest": manifest,
        "metadata": metadata,
        "contract": contract,
        "filename": filename,
    }


def _build_precheck_summary(package_dir: Path, inspection: dict[str, Any]) -> dict[str, Any]:
    manifest = inspection["manifest"]
    metadata = inspection["metadata"]
    contract = inspection["contract"]
    preview_path = inspection["preview_path"]
    segments_path = inspection["segments_path"]
    transcript_path = inspection["transcript_path"]
    audio_path = inspection["audio_path"]

    frames_count = _count_assets(package_dir / "frames", ["*.jpg", "*.jpeg", "*.png"]) if (package_dir / "frames").exists() else 0
    segment_keyframes_count = (
        _count_assets(package_dir / "segment_keyframes", ["*.jpg", "*.jpeg", "*.png"])
        if (package_dir / "segment_keyframes").exists()
        else 0
    )
    preview_name = Path(preview_path).name.lower()
    preview_source = "contact_sheet" if preview_name.startswith("contact_sheet") else "frame_fallback"

    warnings = list(contract["warnings"])
    if preview_source == "frame_fallback":
        warnings.append("当前包没有独立 Contact Sheet，系统将改用 frames 目录中的首帧作为预览图。")
    if not segments_path.exists():
        warnings.append("缺少 segments.json，后续 Prompt 仍可生成，但片段级总结会更粗。")
    if not transcript_path.exists():
        warnings.append("缺少 transcript.txt，系统会基于 metadata、关键帧和知识库继续生成 Prompt。")
    if not audio_path:
        warnings.append("未检测到音频文件，这不会阻断当前首版链路。")

    return {
        "filename": inspection["filename"],
        "package_name": manifest.get("package_name") or manifest.get("task_name") or inspection["filename"],
        "task_type": manifest.get("task_type"),
        "video_name": metadata.get("file_name") or metadata.get("video_name") or manifest.get("video_name"),
        "duration_sec": metadata.get("duration_sec") or metadata.get("duration"),
        "resolution": metadata.get("resolution"),
        "fps": metadata.get("fps"),
        "frame_count": metadata.get("frame_count"),
        "segment_count": metadata.get("segment_count"),
        "has_transcript": transcript_path.exists(),
        "preview_path": str(preview_path.relative_to(package_dir).as_posix()),
        "diagnostics": {
            "schema_version": manifest.get("package_format_version")
            or manifest.get("schema_version")
            or manifest.get("schemaVersion")
            or (manifest.get("schema") or {}).get("version")
            or "legacy-unversioned",
            "preview_source": preview_source,
            "preview_source_label": "Contact Sheet" if preview_source == "contact_sheet" else "Frames 首帧兜底",
            "frames_count": frames_count,
            "segment_keyframes_count": segment_keyframes_count,
            "can_import": not contract["blocking_issues"],
            "optional_inputs": {
                "segments": segments_path.exists(),
                "transcript": transcript_path.exists(),
                "audio": bool(audio_path),
            },
            "warnings": warnings,
            "contract_validation": contract,
        },
    }


def _raise_contract_error(contract: dict[str, Any]) -> None:
    if not contract["blocking_issues"]:
        return
    _raise_package_error(
        status.HTTP_422_UNPROCESSABLE_ENTITY,
        "PACKAGE_CONTRACT_INVALID",
        "分析包没有通过本地预处理包契约校验",
        "压缩包已经解压成功，但 manifest / metadata / segments 的字段或引用关系不符合当前服务约定。",
        issues=contract["blocking_issues"],
        hints=[
            "请回到本地预处理工具重新导出分析包",
            "优先检查 task_manifest.json、metadata.json、segments.json 中的字段和 keyframe_path",
            "确认 metadata.segment_count 与 segments.json 的实际片段数一致",
        ],
        meta={"contract_version": contract["contract_version"]},
    )


def _extract_segments(package_record: Package, package_dir: Path, segments_file: Path | None) -> list[Segment]:
    segment_items = _load_segments_payload(segments_file) or []
    segments: list[Segment] = []
    for index, item in enumerate(segment_items):
        keyframe = item.get("keyframe_path") or item.get("keyframe") or item.get("frame")
        if keyframe:
            keyframe = str(Path(keyframe).as_posix())
        segments.append(
            Segment(
                package_id=package_record.id,
                segment_index=item.get("segment_index", index),
                start_sec=item.get("start_sec") or item.get("start"),
                end_sec=item.get("end_sec") or item.get("end"),
                duration_sec=item.get("duration_sec") or item.get("duration"),
                title=item.get("title") or item.get("label"),
                summary=item.get("summary") or item.get("description"),
                keyframe_path=keyframe,
                raw_json=json.dumps(item, ensure_ascii=False),
            )
        )
    return segments


def _index_package_files(package_record: Package, package_dir: Path) -> list[PackageFile]:
    files: list[PackageFile] = []
    settings = get_settings()
    for file_path in sorted(package_dir.rglob("*")):
        if file_path.is_dir():
            continue
        files.append(
            PackageFile(
                package_id=package_record.id,
                relative_path=relative_to_root(file_path, settings.storage_root),
                file_type=guess_file_type(file_path),
                size_bytes=file_path.stat().st_size,
                created_at=now_iso(),
            )
        )
    return files


def _read_package_manifest(package: Package) -> dict[str, Any]:
    manifest_path = _resolve_storage_path(package.manifest_path)
    if not manifest_path or not manifest_path.exists():
        return {}
    try:
        payload = read_json_file(manifest_path)
    except Exception:  # noqa: BLE001
        return {}
    return payload if isinstance(payload, dict) else {}


def _read_package_metadata(package: Package) -> dict[str, Any]:
    metadata_path = _resolve_storage_path(package.metadata_path)
    if not metadata_path or not metadata_path.exists():
        return {}
    try:
        payload = read_json_file(metadata_path)
    except Exception:  # noqa: BLE001
        return {}
    return payload if isinstance(payload, dict) else {}


def _count_assets(package_dir: Path, patterns: list[str]) -> int:
    total = 0
    for pattern in patterns:
        total += sum(1 for path in package_dir.rglob(pattern) if path.is_file())
    return total


def package_diagnostics(package: Package) -> dict:
    settings = get_settings()
    package_dir = _resolve_storage_path(package.package_path)
    package_dir_exists = bool(package_dir and package_dir.exists())
    manifest = _read_package_manifest(package)
    metadata = _read_package_metadata(package)
    contract = (
        _validate_package_contract(
            package_dir,
            manifest,
            metadata,
            _resolve_storage_path(package.segments_path),
        )
        if package_dir_exists and package_dir
        else {
            "contract_version": "photography-local-package/v1",
            "status": "warning",
            "blocking_issues": [],
            "warnings": ["当前分析包目录不可见，无法重新执行契约校验。"],
            "checks": {"manifest": [], "metadata": [], "segments": []},
        }
    )
    preview_name = Path(package.contact_sheet_path or "").name.lower()

    frames_count = 0
    segment_keyframes_count = 0
    if package_dir_exists and package_dir:
        frames_count = _count_assets(package_dir / "frames", ["*.jpg", "*.jpeg", "*.png"]) if (package_dir / "frames").exists() else 0
        segment_keyframes_count = (
            _count_assets(package_dir / "segment_keyframes", ["*.jpg", "*.jpeg", "*.png"])
            if (package_dir / "segment_keyframes").exists()
            else 0
        )

    preview_source = "contact_sheet" if preview_name.startswith("contact_sheet") else "frame_fallback"
    core_checks = {
        "manifest": {
            "label": "task_manifest.json",
            "present": bool(package.manifest_path and _resolve_storage_path(package.manifest_path) and _resolve_storage_path(package.manifest_path).exists()),
            "detail": package.manifest_path or "未记录 manifest 路径",
            "severity": "ok" if package.manifest_path else "missing",
        },
        "metadata": {
            "label": "metadata.json",
            "present": bool(package.metadata_path and _resolve_storage_path(package.metadata_path) and _resolve_storage_path(package.metadata_path).exists()),
            "detail": package.metadata_path or "未记录 metadata 路径",
            "severity": "ok" if package.metadata_path else "missing",
        },
        "preview": {
            "label": "预览素材",
            "present": bool(package.contact_sheet_path and _resolve_storage_path(package.contact_sheet_path) and _resolve_storage_path(package.contact_sheet_path).exists()),
            "detail": package.contact_sheet_path or "缺少 Contact Sheet 与关键帧",
            "severity": "ok" if package.contact_sheet_path else "missing",
        },
    }
    optional_checks = {
        "segments": {
            "label": "segments.json",
            "present": bool(package.segments_path and _resolve_storage_path(package.segments_path) and _resolve_storage_path(package.segments_path).exists()),
            "detail": package.segments_path or "未提供 segments.json，将弱化片段拆解",
            "severity": "ok" if package.segments_path else "warn",
        },
        "transcript": {
            "label": "transcript.txt",
            "present": bool(package.transcript_path and _resolve_storage_path(package.transcript_path) and _resolve_storage_path(package.transcript_path).exists()),
            "detail": package.transcript_path or "未提供 transcript.txt，将以 metadata 与关键帧为主",
            "severity": "ok" if package.transcript_path else "warn",
        },
        "frames": {
            "label": "frames/",
            "present": frames_count > 0,
            "detail": f"检测到 {frames_count} 张关键帧" if frames_count else "未检测到 frames 目录关键帧",
            "severity": "ok" if frames_count else "warn",
        },
        "segment_keyframes": {
            "label": "segment_keyframes/",
            "present": segment_keyframes_count > 0,
            "detail": f"检测到 {segment_keyframes_count} 张片段关键帧" if segment_keyframes_count else "未检测到片段关键帧目录",
            "severity": "ok" if segment_keyframes_count else "warn",
        },
        "audio": {
            "label": "音频文件",
            "present": bool(package.audio_path and _resolve_storage_path(package.audio_path) and _resolve_storage_path(package.audio_path).exists()),
            "detail": package.audio_path or "未检测到音频文件，这不会阻断首版链路",
            "severity": "ok" if package.audio_path else "warn",
        },
    }

    blocking_issues = [item["label"] for item in core_checks.values() if not item["present"]]
    warnings: list[str] = []
    if preview_source == "frame_fallback":
        warnings.append("当前包没有独立 Contact Sheet，系统改用 frames 目录中的首帧作为预览图。")
    if not optional_checks["segments"]["present"]:
        warnings.append("缺少 segments.json，后续 Prompt 仍可生成，但片段级总结会更粗。")
    if not optional_checks["transcript"]["present"]:
        warnings.append("缺少 transcript.txt，系统会基于 metadata、关键帧和知识库继续生成 Prompt。")
    if not optional_checks["audio"]["present"]:
        warnings.append("未检测到音频文件，首版链路不受阻断。")
    if not package_dir_exists:
        warnings.append("当前分析包目录在磁盘上不可见，建议检查 storage 挂载。")

    return {
        "schema_version": manifest.get("package_format_version")
        or manifest.get("schema_version")
        or manifest.get("schemaVersion")
        or (manifest.get("schema") or {}).get("version")
        or "legacy-unversioned",
        "preview_source": preview_source,
        "preview_source_label": "Contact Sheet" if preview_source == "contact_sheet" else "Frames 首帧兜底",
        "frames_count": frames_count,
        "segment_keyframes_count": segment_keyframes_count,
        "can_generate_prompt": not blocking_issues,
        "blocking_issues": blocking_issues,
        "warnings": warnings,
        "core_checks": core_checks,
        "optional_checks": optional_checks,
        "contract_validation": contract,
        "package_dir": relative_to_root(package_dir, settings.storage_root) if package_dir_exists and package_dir else package.package_path,
    }


def _deprecated_precheck_package_upload(upload: UploadFile) -> dict[str, Any]:
    settings = get_settings()
    filename, content = _read_upload_content(upload)

    precheck_root = settings.storage_root / ".package_precheck" / str(uuid4())
    zip_path = precheck_root / filename
    package_dir = precheck_root / "package"
    package_dir.mkdir(parents=True, exist_ok=True)
    try:
        zip_path.write_bytes(content)
        try:
            safe_extract_zip(zip_path, package_dir)
            inspection = _inspect_package_directory(package_dir, filename)
            _raise_contract_error(inspection["contract"])
            return _build_precheck_summary(package_dir, inspection)
        except HTTPException:
            raise
        except zipfile.BadZipFile:
            _raise_package_error(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "PACKAGE_BAD_ARCHIVE",
                "压缩包无法解压",
                "当前上传文件不是一个可解析的 ZIP 分析包。",
                issues=["ZIP 文件结构损坏或压缩格式异常"],
                hints=["请重新导出分析包后再上传", "不要直接改后缀伪装成 .zip 文件"],
            )
        except ValueError as exc:
            if str(exc) == "非法路径":
                _raise_package_error(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "PACKAGE_UNSAFE_ARCHIVE",
                    "压缩包包含非法路径",
                    "当前压缩包存在路径穿越风险，系统已拒绝解压。",
                    issues=["ZIP 内部存在越界路径"],
                    hints=["请使用本地预处理工具重新打包", "不要手动拼装或修改 ZIP 内部目录结构"],
                )
            raise
        except Exception as exc:  # noqa: BLE001
            _raise_package_error(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "PACKAGE_PRECHECK_FAILED",
                "分析包预检失败",
                "系统在预检分析包时发生了未预期错误。",
                issues=[str(exc)],
                hints=["请先确认 ZIP 结构和 JSON 内容正常", "如果重复出现，请查看服务日志进一步排查"],
            )
    finally:
        if precheck_root.exists():
            shutil.rmtree(precheck_root, ignore_errors=True)


def _deprecated_upload_package(db: Session, task: Task, upload: UploadFile) -> Package:
    settings = get_settings()
    filename, content = _read_upload_content(upload)
    if not filename.lower().endswith(".zip"):
        _raise_package_error(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "PACKAGE_INVALID_FORMAT",
            "上传文件格式不支持",
            "当前只支持上传本地预处理工具导出的 ZIP 分析包。",
            issues=[f"收到的文件名为 {filename}"],
            hints=["请重新选择 .zip 文件", "不要上传原视频或单独的 JSON / 图片文件"],
        )

    max_bytes = settings.max_package_upload_mb * 1024 * 1024
    content = upload.file.read(max_bytes + 1)
    if len(content) > max_bytes:
        _raise_package_error(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "PACKAGE_FILE_TOO_LARGE",
            "分析包超过上传上限",
            f"当前服务最多允许上传 {settings.max_package_upload_mb} MB 的分析包。",
            issues=[f"上传文件大小超过 {settings.max_package_upload_mb} MB"],
            hints=["请减少关键帧数量或压缩 Contact Sheet", "确认本地工具没有把原视频一起打进 ZIP"],
            meta={"max_package_upload_mb": settings.max_package_upload_mb},
        )

    task_root = settings.tasks_dir / task.task_uuid
    upload_dir = task_root / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    package_uuid = str(uuid4())
    zip_path = upload_dir / f"{package_uuid}.zip"
    zip_path.write_bytes(content)

    package_dir = task_root / "package" / package_uuid
    package_dir.mkdir(parents=True, exist_ok=True)
    try:
        try:
            safe_extract_zip(zip_path, package_dir)
            manifest_path, metadata_path, preview_path = _ensure_required_package_files(package_dir)
            metadata = _load_json_or_raise(metadata_path, "metadata.json")
            manifest = _load_json_or_raise(manifest_path, "task_manifest.json")
            if not isinstance(metadata, dict) or not isinstance(manifest, dict):
                _raise_package_error(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "PACKAGE_JSON_INVALID",
                    "分析包中的 JSON 顶层结构不符合约定",
                    "task_manifest.json 与 metadata.json 的顶层都必须是对象。",
                    issues=["task_manifest.json 或 metadata.json 顶层不是 JSON 对象"],
                    hints=["请使用本地预处理工具重新导出", "不要手动改写 JSON 顶层结构"],
                )

            segments_path = package_dir / "segments.json"
            transcript_path = package_dir / "transcript.txt"
            audio_path = _find_first_file(package_dir, ["audio.wav", "audio.mp3", "audio.m4a"])

            contract = _validate_package_contract(
                package_dir,
                manifest,
                metadata,
                segments_path if segments_path.exists() else None,
            )
            if contract["blocking_issues"]:
                _raise_package_error(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "PACKAGE_CONTRACT_INVALID",
                    "分析包没有通过本地预处理包契约校验",
                    "压缩包已经解压成功，但 manifest / metadata / segments 的字段或引用关系不符合当前服务约定。",
                    issues=contract["blocking_issues"],
                    hints=[
                        "请回到本地预处理工具重新导出分析包",
                        "优先检查 task_manifest.json、metadata.json、segments.json 中的字段与 keyframe_path",
                        "确认 metadata.segment_count 与 segments.json 的实际片段数一致",
                    ],
                    meta={"contract_version": contract["contract_version"]},
                )

            package_record = Package(
                task_id=task.id,
                package_uuid=package_uuid,
                package_name=manifest.get("package_name") or manifest.get("task_name") or filename,
                package_path=relative_to_root(package_dir, settings.storage_root),
                zip_path=relative_to_root(zip_path, settings.storage_root),
                manifest_path=relative_to_root(manifest_path, settings.storage_root),
                metadata_path=relative_to_root(metadata_path, settings.storage_root),
                segments_path=relative_to_root(segments_path, settings.storage_root) if segments_path.exists() else None,
                transcript_path=relative_to_root(transcript_path, settings.storage_root) if transcript_path.exists() else None,
                contact_sheet_path=relative_to_root(preview_path, settings.storage_root),
                audio_path=relative_to_root(audio_path, settings.storage_root) if audio_path else None,
                video_name=metadata.get("file_name") or metadata.get("video_name") or manifest.get("video_name"),
                duration_sec=metadata.get("duration_sec") or metadata.get("duration"),
                resolution=metadata.get("resolution"),
                fps=metadata.get("fps"),
                bitrate_kbps=metadata.get("bitrate_kbps"),
                frame_count=metadata.get("frame_count"),
                segment_count=metadata.get("segment_count"),
                has_transcript=transcript_path.exists(),
                package_status="parsed_with_warnings" if contract["warnings"] else "parsed",
                package_size_bytes=len(content),
                metadata_json=json.dumps(metadata, ensure_ascii=False, indent=2),
            )
            db.add(package_record)
            db.flush()

            for item in _index_package_files(package_record, package_dir):
                db.add(item)
            for segment in _extract_segments(package_record, package_dir, segments_path if segments_path.exists() else None):
                db.add(segment)

            task.source_video_name = package_record.video_name
            task.status = "package_uploaded"
            db.add(task)
            db.commit()
            db.refresh(package_record)
            return package_record
        except HTTPException:
            raise
        except zipfile.BadZipFile:
            _raise_package_error(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "PACKAGE_BAD_ARCHIVE",
                "压缩包无法解压",
                "当前上传文件不是一个可解析的 ZIP 分析包。",
                issues=["ZIP 文件结构损坏或压缩格式异常"],
                hints=["请重新导出分析包后再上传", "不要直接改后缀伪装成 .zip 文件"],
            )
        except ValueError as exc:
            if str(exc) == "非法路径":
                _raise_package_error(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "PACKAGE_UNSAFE_ARCHIVE",
                    "压缩包包含非法路径",
                    "当前压缩包存在路径穿越风险，系统已拒绝解压。",
                    issues=["ZIP 内部存在越界路径"],
                    hints=["请使用本地预处理工具重新打包", "不要手动拼装或修改 ZIP 内部目录结构"],
                )
            raise
        except Exception as exc:  # noqa: BLE001
            _raise_package_error(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "PACKAGE_PARSE_FAILED",
                "分析包导入失败",
                "系统在解析分析包时发生了未预期错误。",
                issues=[str(exc)],
                hints=["请先确认 ZIP 结构和 JSON 内容正常", "如果重复出现，请查看服务日志进一步排查"],
            )
    except Exception:
        db.rollback()
        if package_dir.exists():
            shutil.rmtree(package_dir, ignore_errors=True)
        if zip_path.exists():
            zip_path.unlink(missing_ok=True)
        raise


def precheck_package_upload(upload: UploadFile) -> dict[str, Any]:
    settings = get_settings()
    filename, content = _read_upload_content(upload)

    precheck_root = settings.storage_root / ".package_precheck" / str(uuid4())
    zip_path = precheck_root / filename
    package_dir = precheck_root / "package"
    package_dir.mkdir(parents=True, exist_ok=True)
    try:
        zip_path.write_bytes(content)
        try:
            safe_extract_zip(zip_path, package_dir)
            inspection = _inspect_package_directory(package_dir, filename)
            _raise_contract_error(inspection["contract"])
            return _build_precheck_summary(package_dir, inspection)
        except HTTPException:
            raise
        except zipfile.BadZipFile:
            _raise_package_error(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "PACKAGE_BAD_ARCHIVE",
                "压缩包无法解压",
                "当前上传文件不是一个可解析的 ZIP 分析包。",
                issues=["ZIP 文件结构损坏或压缩格式异常"],
                hints=["请重新导出分析包后再上传", "不要直接改后缀伪装成 .zip 文件"],
            )
        except ValueError as exc:
            if str(exc) == "非法路径":
                _raise_package_error(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "PACKAGE_UNSAFE_ARCHIVE",
                    "压缩包包含非法路径",
                    "当前压缩包存在路径穿越风险，系统已拒绝解压。",
                    issues=["ZIP 内部存在越界路径"],
                    hints=["请使用本地预处理工具重新打包", "不要手动拼装或修改 ZIP 内部目录结构"],
                )
            raise
        except Exception as exc:  # noqa: BLE001
            _raise_package_error(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "PACKAGE_PRECHECK_FAILED",
                "分析包预检失败",
                "系统在预检分析包时发生了未预期错误。",
                issues=[str(exc)],
                hints=["请先确认 ZIP 结构和 JSON 内容正常", "如果重复出现，请查看服务日志进一步排查"],
            )
    finally:
        if precheck_root.exists():
            shutil.rmtree(precheck_root, ignore_errors=True)


def upload_package(db: Session, task: Task, upload: UploadFile) -> Package:
    settings = get_settings()
    filename, content = _read_upload_content(upload)

    task_root = settings.tasks_dir / task.task_uuid
    upload_dir = task_root / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    package_uuid = str(uuid4())
    zip_path = upload_dir / f"{package_uuid}.zip"
    zip_path.write_bytes(content)

    package_dir = task_root / "package" / package_uuid
    package_dir.mkdir(parents=True, exist_ok=True)
    try:
        try:
            safe_extract_zip(zip_path, package_dir)
            inspection = _inspect_package_directory(package_dir, filename)
            manifest_path = inspection["manifest_path"]
            metadata_path = inspection["metadata_path"]
            preview_path = inspection["preview_path"]
            segments_path = inspection["segments_path"]
            transcript_path = inspection["transcript_path"]
            audio_path = inspection["audio_path"]
            manifest = inspection["manifest"]
            metadata = inspection["metadata"]
            contract = inspection["contract"]
            _raise_contract_error(contract)

            package_record = Package(
                task_id=task.id,
                package_uuid=package_uuid,
                package_name=manifest.get("package_name") or manifest.get("task_name") or filename,
                package_path=relative_to_root(package_dir, settings.storage_root),
                zip_path=relative_to_root(zip_path, settings.storage_root),
                manifest_path=relative_to_root(manifest_path, settings.storage_root),
                metadata_path=relative_to_root(metadata_path, settings.storage_root),
                segments_path=relative_to_root(segments_path, settings.storage_root) if segments_path.exists() else None,
                transcript_path=relative_to_root(transcript_path, settings.storage_root) if transcript_path.exists() else None,
                contact_sheet_path=relative_to_root(preview_path, settings.storage_root),
                audio_path=relative_to_root(audio_path, settings.storage_root) if audio_path else None,
                video_name=metadata.get("file_name") or metadata.get("video_name") or manifest.get("video_name"),
                duration_sec=metadata.get("duration_sec") or metadata.get("duration"),
                resolution=metadata.get("resolution"),
                fps=metadata.get("fps"),
                bitrate_kbps=metadata.get("bitrate_kbps"),
                frame_count=metadata.get("frame_count"),
                segment_count=metadata.get("segment_count"),
                has_transcript=transcript_path.exists(),
                package_status="parsed_with_warnings" if contract["warnings"] else "parsed",
                package_size_bytes=len(content),
                metadata_json=json.dumps(metadata, ensure_ascii=False, indent=2),
            )
            db.add(package_record)
            db.flush()

            for item in _index_package_files(package_record, package_dir):
                db.add(item)
            for segment in _extract_segments(package_record, package_dir, segments_path if segments_path.exists() else None):
                db.add(segment)

            task.source_video_name = package_record.video_name
            task.status = "package_uploaded"
            db.add(task)
            db.commit()
            db.refresh(package_record)
            return package_record
        except HTTPException:
            raise
        except zipfile.BadZipFile:
            _raise_package_error(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "PACKAGE_BAD_ARCHIVE",
                "压缩包无法解压",
                "当前上传文件不是一个可解析的 ZIP 分析包。",
                issues=["ZIP 文件结构损坏或压缩格式异常"],
                hints=["请重新导出分析包后再上传", "不要直接改后缀伪装成 .zip 文件"],
            )
        except ValueError as exc:
            if str(exc) == "非法路径":
                _raise_package_error(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    "PACKAGE_UNSAFE_ARCHIVE",
                    "压缩包包含非法路径",
                    "当前压缩包存在路径穿越风险，系统已拒绝解压。",
                    issues=["ZIP 内部存在越界路径"],
                    hints=["请使用本地预处理工具重新打包", "不要手动拼装或修改 ZIP 内部目录结构"],
                )
            raise
        except Exception as exc:  # noqa: BLE001
            _raise_package_error(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "PACKAGE_PARSE_FAILED",
                "分析包导入失败",
                "系统在解析分析包时发生了未预期错误。",
                issues=[str(exc)],
                hints=["请先确认 ZIP 结构和 JSON 内容正常", "如果重复出现，请查看服务日志进一步排查"],
            )
    except Exception:
        db.rollback()
        if package_dir.exists():
            shutil.rmtree(package_dir, ignore_errors=True)
        if zip_path.exists():
            zip_path.unlink(missing_ok=True)
        raise


def package_summary(package: Package) -> dict:
    metadata = json.loads(package.metadata_json) if package.metadata_json else {}
    return {
        "id": package.id,
        "package_uuid": package.package_uuid,
        "package_name": package.package_name,
        "video_name": package.video_name,
        "duration_sec": package.duration_sec,
        "resolution": package.resolution,
        "fps": package.fps,
        "frame_count": package.frame_count,
        "segment_count": package.segment_count,
        "has_transcript": package.has_transcript,
        "contact_sheet_path": package.contact_sheet_path,
        "metadata": metadata,
        "diagnostics": package_diagnostics(package),
    }
