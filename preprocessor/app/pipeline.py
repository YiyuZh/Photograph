from __future__ import annotations

from pathlib import Path
from typing import Any

from preprocessor.app.config import OUTPUT_ROOT, get_package_profile, load_preset, validate_task_type
from preprocessor.app.services.audio_exporter import export_optional_audio
from preprocessor.app.services.contact_sheet import build_contact_sheet
from preprocessor.app.services.contract_validator import validate_local_package_contract
from preprocessor.app.services.frame_extractor import extract_global_frames
from preprocessor.app.services.keyframe_selector import extract_segment_keyframes
from preprocessor.app.services.manifest import build_processing_summary, suggest_output_directory
from preprocessor.app.services.package_builder import (
    copy_optional_transcript,
    create_package_directories,
    summarize_build_output,
    write_build_diagnostics,
    write_manifest_json,
    write_metadata_json,
    write_segments_json,
    zip_package,
)
from preprocessor.app.services.planner import build_processing_plan
from preprocessor.app.services.scene_detector import detect_segments
from preprocessor.app.services.video_probe import probe_video


def _unique_messages(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        normalized = item.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def _append_step(
    steps: list[dict[str, Any]],
    *,
    name: str,
    status: str,
    detail: str,
    artifacts: list[str] | None = None,
    warnings: list[str] | None = None,
) -> None:
    steps.append(
        {
            "name": name,
            "status": status,
            "detail": detail,
            "artifacts": artifacts or [],
            "warnings": warnings or [],
        }
    )


def inspect_video_for_processing(
    *,
    input_path: str | Path,
    task_type: str,
    preset_name: str,
    package_profile_name: str,
    tool_version: str,
) -> dict[str, Any]:
    normalized_task_type = validate_task_type(task_type)
    preset = load_preset(preset_name)
    package_profile = get_package_profile(package_profile_name)
    metadata = probe_video(input_path)
    plan = build_processing_plan(metadata, preset, package_profile)
    return build_processing_summary(
        task_type=normalized_task_type,
        preset=preset,
        package_profile=package_profile,
        metadata=metadata,
        plan=plan,
        tool_version=tool_version,
    )


def build_analysis_package(
    *,
    input_path: str | Path,
    task_type: str,
    preset_name: str,
    package_profile_name: str,
    tool_version: str,
    output_dir: str | Path | None = None,
    create_zip: bool = False,
    transcript_file: str | Path | None = None,
    ffmpeg_bin: str = "ffmpeg",
) -> dict[str, Any]:
    normalized_task_type = validate_task_type(task_type)
    preset = load_preset(preset_name)
    package_profile = get_package_profile(package_profile_name)
    metadata = probe_video(input_path)
    plan = build_processing_plan(metadata, preset, package_profile)
    diagnostics_steps: list[dict[str, Any]] = []
    runtime_warnings = list(plan.warnings)

    _append_step(
        diagnostics_steps,
        name="probe_video",
        status="success",
        detail=f"读取到 {metadata.file_name}，时长 {metadata.duration_sec:.2f}s，分辨率 {metadata.resolution}，音频轨 {metadata.audio_streams} 条。",
    )
    _append_step(
        diagnostics_steps,
        name="build_plan",
        status="warning" if plan.warnings or plan.blocking_issues else "success",
        detail=f"计划导出约 {plan.estimated_global_frames} 张全局帧、{plan.estimated_segments} 个片段，预计包体积 {plan.estimated_package_mb:.2f} MB。",
        warnings=[*plan.warnings, *plan.blocking_issues],
    )

    target_root = (
        Path(output_dir).expanduser().resolve()
        if output_dir
        else (OUTPUT_ROOT / suggest_output_directory(input_path)).resolve()
    )
    target_root.mkdir(parents=True, exist_ok=True)
    directories = create_package_directories(target_root)
    package_root = directories["package_root"]

    frames = extract_global_frames(
        video_path=input_path,
        output_dir=directories["frames_dir"],
        metadata=metadata,
        plan=plan,
        ffmpeg_bin=ffmpeg_bin,
    )
    _append_step(
        diagnostics_steps,
        name="extract_global_frames",
        status="success",
        detail=f"已导出 {len(frames)} 张全局关键帧。",
        artifacts=[item.relative_path for item in frames],
    )
    scene_diagnostics: dict[str, Any] = {}
    segments, scene_warnings = detect_segments(
        video_path=input_path,
        metadata=metadata,
        preset=preset,
        plan=plan,
        ffmpeg_bin=ffmpeg_bin,
        diagnostics_out=scene_diagnostics,
    )
    if scene_warnings:
        runtime_warnings.extend(scene_warnings)
    _append_step(
        diagnostics_steps,
        name="detect_segments",
        status="warning" if scene_warnings else "success",
        detail=(
            f"已得到 {len(segments)} 个片段。"
            if not scene_diagnostics
            else (
                f"已得到 {len(segments)} 个片段，原始切点 {scene_diagnostics.get('raw_cut_count', 0)} 个，"
                f"合并后片段 {scene_diagnostics.get('post_merge_segment_count', len(segments))} 个。"
            )
        ),
        warnings=scene_warnings,
    )
    segment_keyframe_diagnostics: list[dict[str, Any]] = []
    segments = extract_segment_keyframes(
        video_path=input_path,
        output_dir=directories["segment_keyframes_dir"],
        segments=segments,
        plan=plan,
        ffmpeg_bin=ffmpeg_bin,
        diagnostics_sink=segment_keyframe_diagnostics,
    )
    _append_step(
        diagnostics_steps,
        name="extract_segment_keyframes",
        status="success",
        detail=f"已导出 {len(segments)} 张片段代表帧。",
        artifacts=[item.keyframe_path for item in segments if item.keyframe_path],
    )
    contact_sheet_diagnostics: dict[str, Any] = {}
    contact_sheet_path = build_contact_sheet(
        frames_dir=directories["frames_dir"],
        output_path=package_root / "contact_sheet.jpg",
        plan=plan,
        ffmpeg_bin=ffmpeg_bin,
        diagnostics_out=contact_sheet_diagnostics,
    )
    _append_step(
        diagnostics_steps,
        name="build_contact_sheet",
        status="success",
        detail="已生成 contact_sheet.jpg。",
        artifacts=[contact_sheet_path.name],
    )
    transcript_path = copy_optional_transcript(transcript_path=transcript_file, package_root=package_root)
    if transcript_path:
        _append_step(
            diagnostics_steps,
            name="import_transcript",
            status="success",
            detail="已导入外部 transcript.txt。",
            artifacts=[transcript_path.name],
        )
    else:
        _append_step(
            diagnostics_steps,
            name="import_transcript",
            status="skipped",
            detail="未提供 transcript.txt，后续将按降级模式继续。",
        )

    audio_path = None
    if plan.include_audio:
        try:
            audio_path = export_optional_audio(
                video_path=input_path,
                package_root=package_root,
                plan=plan,
                ffmpeg_bin=ffmpeg_bin,
            )
            _append_step(
                diagnostics_steps,
                name="export_audio",
                status="success",
                detail=f"已导出 {audio_path.name}。",
                artifacts=[audio_path.name],
            )
        except RuntimeError as exc:
            warning_text = f"音频导出失败，已自动降级为无音频包：{exc}"
            runtime_warnings.append(warning_text)
            _append_step(
                diagnostics_steps,
                name="export_audio",
                status="warning",
                detail="音频导出失败，但这不会阻断首版分析包生成。",
                warnings=[warning_text],
            )
    else:
        if metadata.audio_streams == 0:
            detail = "源视频没有音频轨，跳过音频导出。"
        else:
            detail = "当前预设或 package profile 未启用音频导出。"
        _append_step(
            diagnostics_steps,
            name="export_audio",
            status="skipped",
            detail=detail,
        )

    generated_files = {
        "contact_sheet": contact_sheet_path.name,
        "frames_dir": "frames/",
        "segment_keyframes_dir": "segment_keyframes/",
        "segments": "segments.json",
        "metadata": "metadata.json",
        "diagnostics": "build_diagnostics.json",
    }
    if transcript_path:
        generated_files["transcript"] = "transcript.txt"
    if audio_path:
        generated_files["audio"] = audio_path.name

    write_metadata_json(
        package_root=package_root,
        metadata=metadata,
        frame_count=len(frames),
        segment_count=len(segments),
    )
    write_segments_json(package_root=package_root, segments=segments)
    write_manifest_json(
        package_root=package_root,
        task_type=normalized_task_type,
        metadata=metadata,
        preset=preset,
        package_profile=package_profile,
        plan=plan,
        tool_version=tool_version,
        generated_files=generated_files,
        warnings=[*plan.warnings, *scene_warnings],
    )
    _append_step(
        diagnostics_steps,
        name="write_package_metadata",
        status="success",
        detail="已写入 task_manifest.json、metadata.json 和 segments.json。",
        artifacts=["task_manifest.json", "metadata.json", "segments.json"],
    )

    contract_validation = validate_local_package_contract(package_root)
    _append_step(
        diagnostics_steps,
        name="validate_contract",
        status="failed" if contract_validation["blocking_issues"] else ("warning" if contract_validation["warnings"] else "success"),
        detail=(
            "本地契约自校验通过。"
            if not contract_validation["blocking_issues"]
            else "本地契约自校验失败，请先修复分析包结构。"
        ),
        warnings=[*contract_validation["warnings"], *contract_validation["blocking_issues"]],
    )

    all_warnings = _unique_messages([*runtime_warnings, *contract_validation["warnings"]])
    diagnostics_payload = {
        "status": "failed" if contract_validation["blocking_issues"] else ("warning" if all_warnings else "pass"),
        "input_video": str(Path(input_path).expanduser().resolve()),
        "task_type": normalized_task_type,
        "tool_version": tool_version,
        "preset": preset.to_dict(),
        "package_profile": package_profile.to_dict(),
        "metadata": metadata.to_debug_dict(),
        "plan": plan.to_dict(),
        "warnings": all_warnings,
        "blocking_issues": list(contract_validation["blocking_issues"]),
        "steps": diagnostics_steps,
        "segment_keyframes": segment_keyframe_diagnostics,
        "scene_detection": scene_diagnostics,
        "contact_sheet": contact_sheet_diagnostics,
        "transcript_status": "success" if transcript_path else "skipped",
        "audio_status": (
            "success"
            if audio_path
            else ("skipped" if not plan.include_audio else "warning")
        ),
        "contract_validation": contract_validation,
    }
    diagnostics_path = write_build_diagnostics(package_root=package_root, payload=diagnostics_payload)

    if contract_validation["blocking_issues"]:
        raise RuntimeError("PACKAGE_CONTRACT_INVALID: 本地预处理工具生成的分析包没有通过自校验。")

    zip_path = zip_package(package_root, target_root / "analysis_package.zip") if create_zip else None
    if zip_path:
        _append_step(
            diagnostics_steps,
            name="zip_package",
            status="success",
            detail="已生成 analysis_package.zip。",
            artifacts=[zip_path.name],
        )

    return {
        "task_type": normalized_task_type,
        "preset": preset.to_dict(),
        "package_profile": package_profile.to_dict(),
        "metadata": metadata.to_debug_dict(),
        "plan": plan.to_dict(),
        "output": summarize_build_output(
            package_root=package_root,
            zip_path=zip_path,
            frames=frames,
            segments=segments,
            warnings=all_warnings,
            diagnostics_path=diagnostics_path,
            transcript_path=transcript_path,
            audio_path=audio_path,
            contract_validation=contract_validation,
        ),
        "contact_sheet_path": str(contact_sheet_path),
        "transcript_path": str(transcript_path) if transcript_path else None,
        "audio_path": str(audio_path) if audio_path else None,
        "diagnostics_path": str(diagnostics_path),
        "contract_validation": contract_validation,
    }
