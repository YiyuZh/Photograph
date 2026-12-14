import json

import pytest

from zhishe_contract import PackageError, load_package_dir, parse_manifest
from zhishe_contract.describe import audio_text, describe_metrics, motion_label, render_summary, warmth_label
from zhishe_contract.samples import sample_package, write_sample_package


def test_round_trip_through_directory(tmp_path):
    written = write_sample_package(tmp_path)
    loaded = load_package_dir(tmp_path)
    assert loaded == written
    assert loaded.rhythm.shot_count == 3
    assert loaded.rhythm.cuts_per_minute == 10.0
    assert loaded.video.color.hdr is True
    assert (tmp_path / "summary.md").read_text(encoding="utf-8").startswith("# 城市夜景参考")


def test_manifest_exposes_computed_fields(tmp_path):
    write_sample_package(tmp_path)
    data = json.loads((tmp_path / "package.json").read_text(encoding="utf-8"))
    assert data["rhythm"]["shot_count"] == 3
    assert data["color"]["warmth_spread"] > 0
    assert data["segments"][0]["duration_sec"] == 4.0


def test_missing_referenced_file_is_reported(tmp_path):
    write_sample_package(tmp_path)
    (tmp_path / "keyframes" / "shot_002_1.jpg").unlink()
    with pytest.raises(PackageError) as excinfo:
        load_package_dir(tmp_path)
    assert excinfo.value.issues == ["找不到 keyframes/shot_002_1.jpg"]


def test_old_contract_version_is_rejected():
    with pytest.raises(PackageError, match="版本不受支持"):
        parse_manifest(json.dumps({"contract_version": "photography-local-package/v1"}))


@pytest.mark.parametrize("bad_path", ["../evil.jpg", "/etc/passwd.jpg", "C:/x.jpg", "keyframes\\a.jpg", "run.exe"])
def test_paths_must_stay_inside_package(bad_path):
    data = json.loads(sample_package().model_dump_json())
    data["segments"][0]["keyframes"][0]["path"] = bad_path
    with pytest.raises(PackageError) as excinfo:
        parse_manifest(json.dumps(data))
    assert any("segments.0.keyframes.0.path" in issue for issue in excinfo.value.issues)


def test_segments_must_be_ordered_and_inside_video():
    data = json.loads(sample_package().model_dump_json())
    data["segments"][1]["index"] = 5
    with pytest.raises(PackageError, match="不符合契约"):
        parse_manifest(json.dumps(data))

    data = json.loads(sample_package().model_dump_json())
    data["video"]["duration_sec"] = 5
    with pytest.raises(PackageError) as excinfo:
        parse_manifest(json.dumps(data))
    assert "超出了视频时长" in excinfo.value.issues[0]


def test_descriptions_are_readable():
    package = sample_package(multi_keyframe=True)
    assert warmth_label(12) == "明显偏暖"
    assert motion_label(package.segments[1].motion) == "缓慢运镜"
    assert len(package.all_keyframes()) == 4
    text = describe_metrics(package.segments[0].primary.metrics)
    assert "亮度 45（正常）" in text and "三区 暗35%/中50%/亮15%" in text and "主色 #1f2a44" in text
    assert "切点踩点率 100%" in audio_text(package.audio_summary, package.rhythm.shot_count)
    summary = render_summary(package)
    assert "HLG（HDR）" in summary and "Apple iPhone 15 Pro" in summary
    assert "声音与踩点" in summary and "HDR 已转 SDR 色调映射" in summary


def test_backward_compatible_with_minimal_v2_manifest():
    data = json.loads(sample_package().model_dump_json())
    data.pop("audio_summary", None)
    data.pop("hdr_tone_mapped", None)
    for seg in data["segments"]:
        seg.pop("motion", None)
        for kf in seg["keyframes"]:
            kf["metrics"].pop("exposure_zones", None)
    loaded = parse_manifest(json.dumps(data))
    assert loaded.audio_summary is None
    assert loaded.hdr_tone_mapped is False
    assert loaded.segments[0].motion is None
    assert loaded.segments[0].primary.metrics.exposure_zones is None
