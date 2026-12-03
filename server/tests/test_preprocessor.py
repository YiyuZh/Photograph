from __future__ import annotations

import json
from pathlib import Path
import sys
from types import SimpleNamespace


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from preprocessor.app.config import get_package_profile, load_preset
from preprocessor.app.main import main as preprocessor_main
from preprocessor.app.pipeline import build_analysis_package, inspect_video_for_processing
from preprocessor.app.services.contact_sheet import _select_evenly_spaced_frame_files
from preprocessor.app.services.keyframe_selector import extract_segment_keyframes
from preprocessor.app.services.planner import build_processing_plan
from preprocessor.app.services.scene_detector import DetectedSegment, _merge_segments_toward_target, detect_segments
from preprocessor.app.services.video_probe import VideoProbeResult, probe_video


def _fake_ffprobe_payload(*, duration: float = 18.4, width: int = 1080, height: int = 1920, bitrate: int = 4_200_000):
    return {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": width,
                "height": height,
                "avg_frame_rate": "30000/1001",
                "r_frame_rate": "30/1",
                "duration": str(duration),
                "side_data_list": [{"rotation": 0}],
            },
            {
                "codec_type": "audio",
                "codec_name": "aac",
            },
        ],
        "format": {
            "duration": str(duration),
            "bit_rate": str(bitrate),
        },
    }


def _write_bytes_and_return_path(path: Path, content: bytes) -> Path:
    path.write_bytes(content)
    return path


def test_probe_video_parses_ffprobe_payload(tmp_path: Path, monkeypatch):
    video_path = tmp_path / "demo.mp4"
    video_path.write_bytes(b"fake-video")

    def fake_run(*args, **kwargs):
        return SimpleNamespace(returncode=0, stdout=json.dumps(_fake_ffprobe_payload()), stderr="")

    monkeypatch.setattr("preprocessor.app.services.video_probe.subprocess.run", fake_run)
    result = probe_video(video_path)

    assert result.file_name == "demo.mp4"
    assert result.duration_sec == 18.4
    assert result.resolution == "1080x1920"
    assert result.audio_streams == 1
    assert result.variable_frame_rate_like is False


def test_processing_plan_warns_when_package_budget_is_tight():
    metadata = VideoProbeResult(
        path="D:/videos/long-demo.mp4",
        file_name="long-demo.mp4",
        duration_sec=420.0,
        width=2160,
        height=3840,
        resolution="2160x3840",
        fps=29.97,
        bitrate_kbps=18000,
        file_size_bytes=800_000_000,
        video_codec="h264",
        audio_codec="aac",
        audio_streams=1,
        rotation_degrees=90,
        avg_frame_rate_raw="30000/1001",
        r_frame_rate_raw="30/1",
        variable_frame_rate_like=True,
    )
    preset = load_preset("reference")
    profile = get_package_profile("minimal_upload")
    plan = build_processing_plan(metadata, preset, profile)

    assert plan.estimated_global_frames <= profile.max_global_frames_cap
    assert plan.contact_sheet_thumbnails <= profile.max_contact_sheet_frames
    assert plan.warnings
    assert any("可变帧率" in item for item in plan.warnings)
    assert any("视频时长超过 3 分钟" in item for item in plan.warnings)
    assert any("源视频码率较高" in item for item in plan.warnings)
    assert any("提高抽帧间隔" in item for item in plan.suggestions)


def test_inspect_video_for_processing_builds_manifest_preview(tmp_path: Path, monkeypatch):
    video_path = tmp_path / "sample.mp4"
    video_path.write_bytes(b"fake-video")

    def fake_run(*args, **kwargs):
        return SimpleNamespace(returncode=0, stdout=json.dumps(_fake_ffprobe_payload(duration=22.2)), stderr="")

    monkeypatch.setattr("preprocessor.app.services.video_probe.subprocess.run", fake_run)
    summary = inspect_video_for_processing(
        input_path=video_path,
        task_type="reference",
        preset_name="reference",
        package_profile_name="standard_upload",
        tool_version="0.2.0",
    )

    assert summary["task_type"] == "reference"
    assert summary["metadata"]["file_name"] == "sample.mp4"
    assert summary["plan"]["size_budget_mb"] == 150
    assert summary["manifest_preview"]["tool_version"] == "0.2.0"
    assert summary["manifest_preview"]["video_name"] == "sample.mp4"
    assert summary["expected_package_contract"]["contract_version"] == "photography-local-package/v1"


def test_preprocessor_cli_can_write_output_json(tmp_path: Path, monkeypatch):
    video_path = tmp_path / "sample.mp4"
    output_path = tmp_path / "plan.json"
    video_path.write_bytes(b"fake-video")

    def fake_run(*args, **kwargs):
        return SimpleNamespace(returncode=0, stdout=json.dumps(_fake_ffprobe_payload()), stderr="")

    monkeypatch.setattr("preprocessor.app.services.video_probe.subprocess.run", fake_run)
    exit_code = preprocessor_main(
        [
            "inspect",
            "--input",
            str(video_path),
            "--task-type",
            "improve",
            "--preset",
            "improve",
            "--package-profile",
            "standard_upload",
            "--output-json",
            str(output_path),
        ]
    )

    assert exit_code == 0
    payload = json.loads(output_path.read_text(encoding="utf-8"))
    assert payload["task_type"] == "improve"
    assert payload["plan"]["estimated_global_frames"] >= 1


def test_scene_detector_falls_back_when_no_scene_is_found(monkeypatch):
    metadata = VideoProbeResult(
        path="D:/videos/demo.mp4",
        file_name="demo.mp4",
        duration_sec=18.0,
        width=1080,
        height=1920,
        resolution="1080x1920",
        fps=30.0,
        bitrate_kbps=4200,
        file_size_bytes=12_000_000,
        video_codec="h264",
        audio_codec="aac",
        audio_streams=1,
        rotation_degrees=0,
        avg_frame_rate_raw="30/1",
        r_frame_rate_raw="30/1",
        variable_frame_rate_like=False,
    )
    preset = load_preset("default")
    profile = get_package_profile("standard_upload")
    plan = build_processing_plan(metadata, preset, profile)

    def fake_run_command(*args, **kwargs):
        return SimpleNamespace(stdout="", stderr="")

    monkeypatch.setattr("preprocessor.app.services.scene_detector.run_command", fake_run_command)
    segments, warnings = detect_segments(
        video_path=metadata.path,
        metadata=metadata,
        preset=preset,
        plan=plan,
    )

    assert warnings
    assert segments
    assert all(item.detection_source == "duration_fallback" for item in segments)


def test_segment_keyframe_selection_uses_thumbnail_strategy(tmp_path: Path, monkeypatch):
    output_dir = tmp_path / "segment_keyframes"
    segment = DetectedSegment(
        segment_index=0,
        start_sec=0.0,
        end_sec=9.0,
        duration_sec=9.0,
        title="Segment 01",
        summary="original summary",
        detection_source="scene_detect",
    )
    plan = SimpleNamespace(image_max_width=960)
    commands: list[list[str]] = []

    def fake_run_command(command, **kwargs):
        commands.append(command)
        Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
        Path(command[-1]).write_bytes(b"segment-keyframe")
        return SimpleNamespace(stdout="", stderr="")

    monkeypatch.setattr("preprocessor.app.services.keyframe_selector.run_command", fake_run_command)
    diagnostics: list[dict] = []
    updated = extract_segment_keyframes(
        video_path="D:/videos/demo.mp4",
        output_dir=output_dir,
        segments=[segment],
        plan=plan,
        diagnostics_sink=diagnostics,
    )

    assert len(commands) == 1
    assert "thumbnail=6" in commands[0][commands[0].index("-vf") + 1]
    assert "fps=0.6667" in commands[0][commands[0].index("-vf") + 1]
    assert updated[0].summary.endswith("Representative keyframe selected via segment_thumbnail_filter (candidate_frames=6, sample_fps=0.6667).")
    assert diagnostics[0]["strategy"] == "segment_thumbnail_filter"


def test_segment_keyframe_selection_falls_back_to_midpoint(tmp_path: Path, monkeypatch):
    output_dir = tmp_path / "segment_keyframes"
    segment = DetectedSegment(
        segment_index=0,
        start_sec=4.0,
        end_sec=10.0,
        duration_sec=6.0,
        title="Segment 01",
        summary="fallback summary",
        detection_source="scene_detect",
    )
    plan = SimpleNamespace(image_max_width=960)
    commands: list[list[str]] = []
    call_count = {"value": 0}

    def fake_run_command(command, **kwargs):
        call_count["value"] += 1
        commands.append(command)
        if call_count["value"] == 1:
            raise RuntimeError("SEGMENT_KEYFRAME_EXTRACTION_FAILED: mock failure")
        Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
        Path(command[-1]).write_bytes(b"segment-keyframe")
        return SimpleNamespace(stdout="", stderr="")

    monkeypatch.setattr("preprocessor.app.services.keyframe_selector.run_command", fake_run_command)
    diagnostics: list[dict] = []
    updated = extract_segment_keyframes(
        video_path="D:/videos/demo.mp4",
        output_dir=output_dir,
        segments=[segment],
        plan=plan,
        diagnostics_sink=diagnostics,
    )

    assert len(commands) == 2
    assert "thumbnail=" in commands[0][commands[0].index("-vf") + 1]
    assert commands[1][commands[1].index("-ss") + 1] == "7.000"
    assert updated[0].keyframe_timestamp_sec == 7.0
    assert diagnostics[0]["strategy"] == "midpoint_fallback"


def test_merge_segments_toward_target_prefers_neighbor_closest_to_target():
    segments = [
        DetectedSegment(0, 0.0, 6.0, 6.0, "Segment 01", "left", "scene_detect"),
        DetectedSegment(1, 6.0, 7.0, 1.0, "Segment 02", "short", "scene_detect"),
        DetectedSegment(2, 7.0, 11.0, 4.0, "Segment 03", "right", "scene_detect"),
    ]

    merged, diagnostics = _merge_segments_toward_target(
        segments,
        merge_under_sec=2.0,
        min_duration_sec=1.0,
        target_segment_seconds=8.0,
    )

    assert len(merged) == 2
    assert merged[0].duration_sec == 7.0
    assert diagnostics["merge_actions"][0]["direction"] == "left"


def test_scene_detector_falls_back_when_post_merge_still_too_fragmented(monkeypatch):
    metadata = VideoProbeResult(
        path="D:/videos/demo.mp4",
        file_name="demo.mp4",
        duration_sec=41.0,
        width=1080,
        height=1920,
        resolution="1080x1920",
        fps=30.0,
        bitrate_kbps=4200,
        file_size_bytes=12_000_000,
        video_codec="h264",
        audio_codec="aac",
        audio_streams=1,
        rotation_degrees=0,
        avg_frame_rate_raw="30/1",
        r_frame_rate_raw="30/1",
        variable_frame_rate_like=False,
    )
    preset = SimpleNamespace(scene_sensitivity="standard", target_segment_seconds=10.0)
    plan = SimpleNamespace(estimated_segments=10, merge_short_segments_under_sec=0.5, min_segment_duration_sec=0.5)
    diagnostics: dict = {}

    stderr_payload = "\n".join(f"pts_time:{index}.0" for index in range(1, 41))

    def fake_run_command(*args, **kwargs):
        return SimpleNamespace(stdout="", stderr=stderr_payload)

    monkeypatch.setattr("preprocessor.app.services.scene_detector.run_command", fake_run_command)
    segments, warnings = detect_segments(
        video_path=metadata.path,
        metadata=metadata,
        preset=preset,
        plan=plan,
        diagnostics_out=diagnostics,
    )

    assert warnings
    assert diagnostics["duration_fallback_triggered"] is True
    assert diagnostics["duration_fallback_reason"] == "post_merge_segments_too_fragmented"
    assert all(item.detection_source == "duration_fallback" for item in segments)


def test_contact_sheet_uses_evenly_spaced_frames():
    frame_files = [Path(f"frame_{index:04d}.jpg") for index in range(1, 11)]
    selected = _select_evenly_spaced_frame_files(frame_files, thumbnail_count=4)
    assert [item.name for item in selected] == ["frame_0001.jpg", "frame_0004.jpg", "frame_0007.jpg", "frame_0010.jpg"]


def test_build_analysis_package_creates_expected_structure(tmp_path: Path, monkeypatch):
    input_video = tmp_path / "demo.mp4"
    transcript_file = tmp_path / "external_transcript.txt"
    output_dir = tmp_path / "output"
    input_video.write_bytes(b"fake-video")
    transcript_file.write_text("hello transcript", encoding="utf-8")

    metadata = VideoProbeResult(
        path=str(input_video),
        file_name="demo.mp4",
        duration_sec=18.0,
        width=1080,
        height=1920,
        resolution="1080x1920",
        fps=30.0,
        bitrate_kbps=4200,
        file_size_bytes=12_000_000,
        video_codec="h264",
        audio_codec="aac",
        audio_streams=1,
        rotation_degrees=0,
        avg_frame_rate_raw="30/1",
        r_frame_rate_raw="30/1",
        variable_frame_rate_like=False,
    )

    monkeypatch.setattr("preprocessor.app.pipeline.probe_video", lambda *args, **kwargs: metadata)

    def fake_extract_global_frames(**kwargs):
        frames_dir = kwargs["output_dir"]
        frames_dir.mkdir(parents=True, exist_ok=True)
        frame_one = frames_dir / "frame_0001.jpg"
        frame_two = frames_dir / "frame_0002.jpg"
        frame_one.write_bytes(b"frame-1")
        frame_two.write_bytes(b"frame-2")
        from preprocessor.app.services.frame_extractor import ExtractedFrame

        return [
            ExtractedFrame(index=1, timestamp_sec=0.0, file_name=frame_one.name, relative_path=f"frames/{frame_one.name}"),
            ExtractedFrame(index=2, timestamp_sec=9.0, file_name=frame_two.name, relative_path=f"frames/{frame_two.name}"),
        ]

    monkeypatch.setattr("preprocessor.app.pipeline.extract_global_frames", fake_extract_global_frames)

    monkeypatch.setattr(
        "preprocessor.app.pipeline.detect_segments",
        lambda **kwargs: (
            kwargs.get("diagnostics_out", {}).update(
                {
                    "raw_cut_count": 2,
                    "pre_merge_segment_count": 2,
                    "post_merge_segment_count": 2,
                    "duration_fallback_triggered": False,
                    "duration_fallback_reason": None,
                    "merge_actions": [],
                }
            )
            or (
                [
                    DetectedSegment(
                        segment_index=0,
                        start_sec=0.0,
                        end_sec=9.0,
                        duration_sec=9.0,
                        title="Segment 01",
                        summary="first half",
                        detection_source="scene_detect",
                    ),
                    DetectedSegment(
                        segment_index=1,
                        start_sec=9.0,
                        end_sec=18.0,
                        duration_sec=9.0,
                        title="Segment 02",
                        summary="second half",
                        detection_source="scene_detect",
                    ),
                ],
                [],
            )
        ),
    )

    def fake_extract_segment_keyframes(**kwargs):
        output_dir_local = kwargs["output_dir"]
        output_dir_local.mkdir(parents=True, exist_ok=True)
        updated = []
        for segment in kwargs["segments"]:
            file_name = f"seg_{segment.segment_index:03d}_01.jpg"
            (output_dir_local / file_name).write_bytes(b"segment-keyframe")
            updated.append(
                DetectedSegment(
                    segment_index=segment.segment_index,
                    start_sec=segment.start_sec,
                    end_sec=segment.end_sec,
                    duration_sec=segment.duration_sec,
                    title=segment.title,
                    summary=segment.summary,
                    detection_source=segment.detection_source,
                    keyframe_path=f"segment_keyframes/{file_name}",
                    keyframe_timestamp_sec=round(segment.start_sec + segment.duration_sec / 2, 3),
                )
            )
            diagnostics_sink = kwargs.get("diagnostics_sink")
            if diagnostics_sink is not None:
                diagnostics_sink.append(
                    {
                        "segment_index": segment.segment_index,
                        "strategy": "segment_thumbnail_filter",
                        "candidate_frames": 6,
                        "sample_fps": 0.6667,
                        "keyframe_path": f"segment_keyframes/{file_name}",
                        "keyframe_timestamp_sec": round(segment.start_sec + segment.duration_sec / 2, 3),
                    }
                )
        return updated

    monkeypatch.setattr("preprocessor.app.pipeline.extract_segment_keyframes", fake_extract_segment_keyframes)

    def fake_build_contact_sheet(**kwargs):
        output_path = kwargs["output_path"]
        diagnostics_out = kwargs.get("diagnostics_out")
        if diagnostics_out is not None:
            diagnostics_out.update(
                {
                    "contact_sheet_strategy": "evenly_spaced_global_frames",
                    "contact_sheet_thumbnail_count": 2,
                    "contact_sheet_selected_frames": ["frame_0001.jpg", "frame_0002.jpg"],
                }
            )
        output_path.write_bytes(b"contact-sheet")
        return output_path

    monkeypatch.setattr("preprocessor.app.pipeline.build_contact_sheet", fake_build_contact_sheet)
    monkeypatch.setattr(
        "preprocessor.app.pipeline.export_optional_audio",
        lambda **kwargs: _write_bytes_and_return_path(kwargs["package_root"] / "audio.m4a", b"audio-bytes"),
    )

    summary = build_analysis_package(
        input_path=input_video,
        task_type="reference",
        preset_name="reference",
        package_profile_name="high_quality",
        tool_version="0.2.0",
        output_dir=output_dir,
        create_zip=True,
        transcript_file=transcript_file,
    )

    package_root = output_dir / "analysis_package"
    assert summary["output"]["frame_count"] == 2
    assert summary["output"]["segment_count"] == 2
    assert summary["contract_validation"]["status"] == "pass"
    assert (package_root / "task_manifest.json").exists()
    assert (package_root / "metadata.json").exists()
    assert (package_root / "segments.json").exists()
    assert (package_root / "build_diagnostics.json").exists()
    assert (package_root / "transcript.txt").exists()
    assert (package_root / "audio.m4a").exists()
    assert (package_root / "contact_sheet.jpg").exists()
    assert (output_dir / "analysis_package.zip").exists()
    assert summary["audio_path"]
    assert summary["diagnostics_path"]
    assert summary["output"]["package_size_bytes"] > 0

    diagnostics = json.loads((package_root / "build_diagnostics.json").read_text(encoding="utf-8"))
    assert diagnostics["contract_validation"]["status"] == "pass"
    assert any(step["name"] == "export_audio" and step["status"] == "success" for step in diagnostics["steps"])
    assert diagnostics["segment_keyframes"][0]["strategy"] == "segment_thumbnail_filter"
    assert diagnostics["scene_detection"]["raw_cut_count"] == 2
    assert diagnostics["contact_sheet"]["contact_sheet_strategy"] == "evenly_spaced_global_frames"


def test_build_analysis_package_degrades_when_audio_export_fails(tmp_path: Path, monkeypatch):
    input_video = tmp_path / "demo.mp4"
    output_dir = tmp_path / "output"
    input_video.write_bytes(b"fake-video")

    metadata = VideoProbeResult(
        path=str(input_video),
        file_name="demo.mp4",
        duration_sec=18.0,
        width=1080,
        height=1920,
        resolution="1080x1920",
        fps=30.0,
        bitrate_kbps=4200,
        file_size_bytes=12_000_000,
        video_codec="h264",
        audio_codec="aac",
        audio_streams=1,
        rotation_degrees=0,
        avg_frame_rate_raw="30/1",
        r_frame_rate_raw="30/1",
        variable_frame_rate_like=False,
    )

    monkeypatch.setattr("preprocessor.app.pipeline.probe_video", lambda *args, **kwargs: metadata)

    def fake_extract_global_frames(**kwargs):
        frames_dir = kwargs["output_dir"]
        frames_dir.mkdir(parents=True, exist_ok=True)
        frame_one = frames_dir / "frame_0001.jpg"
        frame_one.write_bytes(b"frame-1")
        from preprocessor.app.services.frame_extractor import ExtractedFrame

        return [
            ExtractedFrame(index=1, timestamp_sec=0.0, file_name=frame_one.name, relative_path=f"frames/{frame_one.name}"),
        ]

    monkeypatch.setattr("preprocessor.app.pipeline.extract_global_frames", fake_extract_global_frames)
    monkeypatch.setattr(
        "preprocessor.app.pipeline.detect_segments",
        lambda **kwargs: (
            kwargs.get("diagnostics_out", {}).update(
                {
                    "raw_cut_count": 1,
                    "pre_merge_segment_count": 1,
                    "post_merge_segment_count": 1,
                    "duration_fallback_triggered": False,
                    "duration_fallback_reason": None,
                    "merge_actions": [],
                }
            )
            or (
                [
                    DetectedSegment(
                        segment_index=0,
                        start_sec=0.0,
                        end_sec=18.0,
                        duration_sec=18.0,
                        title="Segment 01",
                        summary="all",
                        detection_source="scene_detect",
                    ),
                ],
                [],
            )
        ),
    )

    def fake_extract_segment_keyframes(**kwargs):
        output_dir_local = kwargs["output_dir"]
        output_dir_local.mkdir(parents=True, exist_ok=True)
        file_name = "seg_000_01.jpg"
        (output_dir_local / file_name).write_bytes(b"segment-keyframe")
        diagnostics_sink = kwargs.get("diagnostics_sink")
        if diagnostics_sink is not None:
            diagnostics_sink.append(
                {
                    "segment_index": 0,
                    "strategy": "midpoint_fallback",
                    "candidate_frames": 12,
                    "sample_fps": 0.6667,
                    "keyframe_path": f"segment_keyframes/{file_name}",
                    "keyframe_timestamp_sec": 9.0,
                }
            )
        return [
            DetectedSegment(
                segment_index=0,
                start_sec=0.0,
                end_sec=18.0,
                duration_sec=18.0,
                title="Segment 01",
                summary="all",
                detection_source="scene_detect",
                keyframe_path=f"segment_keyframes/{file_name}",
                keyframe_timestamp_sec=9.0,
            )
        ]

    monkeypatch.setattr("preprocessor.app.pipeline.extract_segment_keyframes", fake_extract_segment_keyframes)
    monkeypatch.setattr(
        "preprocessor.app.pipeline.build_contact_sheet",
        lambda **kwargs: (
            kwargs.get("diagnostics_out", {}).update(
                {
                    "contact_sheet_strategy": "evenly_spaced_global_frames",
                    "contact_sheet_thumbnail_count": 1,
                    "contact_sheet_selected_frames": ["frame_0001.jpg"],
                }
            )
            or _write_bytes_and_return_path(kwargs["output_path"], b"contact-sheet")
        ),
    )
    monkeypatch.setattr(
        "preprocessor.app.pipeline.export_optional_audio",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("AUDIO_EXPORT_FAILED: mock failure")),
    )

    summary = build_analysis_package(
        input_path=input_video,
        task_type="reference",
        preset_name="reference",
        package_profile_name="high_quality",
        tool_version="0.2.0",
        output_dir=output_dir,
        create_zip=False,
    )

    package_root = output_dir / "analysis_package"
    diagnostics = json.loads((package_root / "build_diagnostics.json").read_text(encoding="utf-8"))

    assert summary["audio_path"] is None
    assert summary["contract_validation"]["status"] == "warning"
    assert any("音频导出失败" in item for item in summary["output"]["warnings"])
    assert diagnostics["contract_validation"]["optional_files"]["audio"] is False
    assert any(step["name"] == "export_audio" and step["status"] == "warning" for step in diagnostics["steps"])
    assert diagnostics["audio_status"] == "warning"
