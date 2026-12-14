from __future__ import annotations

import json
import zipfile

import httpx
import numpy as np
import pytest
from PIL import Image
from typer.testing import CliRunner

from zhishe_contract import TaskType, load_package_dir
from zhishe_preprocessor.cli import app
from zhishe_preprocessor.frames import tone_map_hdr_array
from zhishe_preprocessor.pipeline import BuildOptions, build_package
from zhishe_preprocessor.probe import probe_video
from zhishe_preprocessor.scenes import detect_shots
from zhishe_preprocessor.transcript import parse_subtitles
from zhishe_preprocessor.upload import ServerConfig, UploadError, upload_package



def test_probe_reads_basic_info(three_shot_video):
    info = probe_video(three_shot_video)
    assert info.duration_sec == pytest.approx(6.0, abs=0.1)
    assert info.fps == pytest.approx(30)
    assert (info.width, info.height, info.rotation) == (320, 180, 0)
    assert info.codec == "h264" and info.audio is not None
    assert info.color.bit_depth == 8


def test_probe_reports_rotation(tmp_path, video_factory):
    video = video_factory(tmp_path / "portrait.mp4", [(90, 90, 90)], seconds_per_shot=1, audio=False, rotation=-90)
    info = probe_video(video)
    assert info.rotation == 270
    assert info.resolution == "180x320" and info.orientation == "竖屏"


def test_detect_shots_finds_the_cuts(three_shot_video):
    shots = detect_shots(three_shot_video, 6.0)
    assert len(shots) == 3
    assert [round(shot.start_sec, 1) for shot in shots] == [0.0, 2.0, 4.0]
    assert shots[-1].end_sec == 6.0


def test_build_package_writes_a_valid_package(three_shot_video, tmp_path):
    out = tmp_path / "pkg"
    result = build_package(three_shot_video, BuildOptions(task_type=TaskType.IMPROVE, title="测试", out_dir=out))
    package = load_package_dir(out)
    assert package == result.package
    assert package.task_type is TaskType.IMPROVE and package.title == "测试"
    assert len(package.segments) == 3
    first, second, third = (segment.primary.metrics for segment in package.segments)
    assert first.warmth > 10 > -10 > second.warmth  # 红色镜头偏暖，蓝色镜头偏冷
    assert third.tint < -10  # 绿色镜头偏绿
    assert first.exposure_zones is not None
    assert first.exposure_zones.shadows + first.exposure_zones.midtones + first.exposure_zones.highlights == pytest.approx(100.0, abs=0.2)
    assert package.segments[0].motion is not None and package.segments[0].motion.magnitude > 0
    assert package.audio_summary is not None and package.audio_summary.rms_dbfs > -30
    assert package.segments[0].primary.metrics.palette[0].hex.startswith("#")
    assert (out / "contact_sheet.jpg").stat().st_size > 1000
    assert "## 镜头节奏" in (out / "summary.md").read_text(encoding="utf-8")
    with zipfile.ZipFile(result.zip_path) as archive:
        names = set(archive.namelist())
    assert {"package.json", "summary.md", "contact_sheet.jpg", "keyframes/shot_001_1.jpg"} <= names


def test_single_shot_video_and_transcript_import(single_shot_video, tmp_path):
    subtitle = tmp_path / "sub.srt"
    subtitle.write_text("1\n00:00:00,500 --> 00:00:02,000\n<i>你好</i>，城市\n\n2\n00:00:02,000 --> 00:00:03,000\n晚安\n", encoding="utf-8")
    result = build_package(
        single_shot_video, BuildOptions(out_dir=tmp_path / "pkg", transcript_file=subtitle, make_zip=False)
    )
    assert [segment.detection for segment in result.package.segments] == ["single"]
    assert result.zip_path is None
    assert (tmp_path / "pkg" / "transcript.txt").read_text(encoding="utf-8").splitlines() == [
        "[0:00.5 - 0:02.0] 你好，城市",
        "[0:02.0 - 0:03.0] 晚安",
    ]


def test_transcribe_without_audio_is_skipped(single_shot_video, tmp_path):
    result = build_package(single_shot_video, BuildOptions(out_dir=tmp_path / "pkg", transcribe=True, make_zip=False))
    assert result.package.transcript is None
    assert "视频没有音轨，跳过了转写" in result.warnings


def test_rebuild_reuses_package_dir_but_protects_other_folders(single_shot_video, tmp_path):
    out = tmp_path / "pkg"
    build_package(single_shot_video, BuildOptions(out_dir=out, make_zip=False))
    build_package(single_shot_video, BuildOptions(out_dir=out, make_zip=False))
    other = tmp_path / "photos"
    other.mkdir()
    (other / "keep.txt").write_text("x")
    with pytest.raises(FileExistsError):
        build_package(single_shot_video, BuildOptions(out_dir=other))
    assert (other / "keep.txt").exists()


def test_parse_vtt():
    vtt = "WEBVTT\n\n00:01.000 --> 00:02.500\nhello\n"
    assert parse_subtitles(vtt) == "[0:01.0 - 0:02.5] hello"


def test_upload_sends_zip_and_reads_task_url(three_shot_video, tmp_path):
    result = build_package(three_shot_video, BuildOptions(out_dir=tmp_path / "pkg"))
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers["authorization"]
        seen["body"] = request.read()
        return httpx.Response(201, json={"task_id": 7, "path": "/tasks/7"})

    config = ServerConfig(server="https://photo.example", token="tok")
    payload = upload_package(result.zip_path, config, TaskType.REFERENCE, "标题", client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert payload == {"task_id": 7, "path": "/tasks/7", "url": "https://photo.example/tasks/7"}
    assert seen["auth"] == "Bearer tok" and b'name="task_type"' in seen["body"]


def test_upload_reports_contract_issues(three_shot_video, tmp_path):
    result = build_package(three_shot_video, BuildOptions(out_dir=tmp_path / "pkg"))
    detail = {"message": "分析包内容不符合契约", "issues": ["segments.0：缺少关键帧"]}
    client = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(422, json={"detail": detail})))
    with pytest.raises(UploadError, match="不符合契约：segments.0：缺少关键帧"):
        upload_package(result.zip_path, ServerConfig("https://x", "t"), TaskType.REFERENCE, client=client)


def test_cli_build_without_upload(three_shot_video, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.delenv("ZHISHE_SERVER", raising=False)
    out = tmp_path / "cli_pkg"
    outcome = CliRunner().invoke(app, ["build", str(three_shot_video), "--type", "improve", "--out", str(out)])
    assert outcome.exit_code == 0, outcome.output
    assert json.loads((out / "package.json").read_text(encoding="utf-8"))["task_type"] == "improve"


def test_rotated_video_keeps_correct_upright_orientation(tmp_path, video_factory):
    video = video_factory(
        tmp_path / "rot_stripe.mp4",
        [(30, 30, 30)],
        seconds_per_shot=1,
        audio=False,
        rotation=-90,
        moving=False,
        left_stripe=(240, 20, 20),
    )
    out = tmp_path / "rot_pkg"
    result = build_package(video, BuildOptions(out_dir=out, make_zip=False))
    img = np.asarray(Image.open(out / result.package.segments[0].primary.path))
    assert img.shape[0] > img.shape[1]  # 竖屏
    assert img[:30, :, 0].mean() > 180 and img[-30:, :, 0].mean() < 80  # 左侧红条顺时针90°后应位于顶部


def test_static_video_motion_and_long_shot_multi_keyframes(tmp_path, video_factory):
    video = video_factory(
        tmp_path / "long_static.mp4",
        [(90, 110, 130)],
        seconds_per_shot=10.0,
        fps=15,
        audio=False,
        moving=False,
    )
    out = tmp_path / "long_pkg"
    result = build_package(video, BuildOptions(out_dir=out, make_zip=False))
    seg = result.package.segments[0]
    assert len(seg.keyframes) == 2  # 10s 单镜头分成 2 个槽位
    assert len(result.package.all_keyframes()) == 2
    assert seg.motion is not None and seg.motion.level == "static"
    assert result.package.audio_summary is None


def test_audio_beats_align_with_cuts(tmp_path, video_factory):
    video = video_factory(
        tmp_path / "beats.mp4",
        [(200, 60, 40), (30, 60, 200), (60, 170, 80)],
        seconds_per_shot=2.0,
        audio=True,
        audio_beats=[2.0, 4.0],
    )
    out = tmp_path / "beat_pkg"
    result = build_package(video, BuildOptions(out_dir=out, make_zip=False))
    audio = result.package.audio_summary
    assert audio is not None
    assert audio.beat_count >= 2
    assert audio.cuts_on_beat >= 1
    assert audio.beat_alignment is not None and audio.beat_alignment >= 50.0


@pytest.mark.parametrize("transfer", ["smpte2084", "arib-std-b67"])
def test_hdr_tone_map_produces_monotone_sdr(transfer):
    ramp = np.linspace(0.05, 0.9, 6, dtype=np.float32)
    rgb = np.stack([ramp, ramp, ramp], axis=-1)[None, :, :]
    mapped = tone_map_hdr_array(rgb, transfer)[0, :, 0]
    assert mapped.dtype == np.uint8
    assert mapped[0] < mapped[2] < mapped[-1]
    assert mapped[-1] <= 255 and mapped[0] >= 0
