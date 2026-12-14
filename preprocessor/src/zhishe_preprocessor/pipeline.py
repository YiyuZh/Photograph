"""把一个视频整理成分析包：探测 → 切镜头 → 选代表帧 → 联系表 → 字幕 → package.json → ZIP。"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from PIL import Image

from zhishe_contract import (
    CONTACT_SHEET_NAME,
    KEYFRAME_DIR,
    MANIFEST_NAME,
    SUMMARY_NAME,
    TRANSCRIPT_NAME,
    AnalysisPackage,
    Generator,
    Keyframe,
    Segment,
    TaskType,
    Transcript,
    write_manifest,
)
from zhishe_contract.describe import render_summary
from zhishe_contract.samples import zip_directory

from zhishe_preprocessor import __version__
from zhishe_preprocessor.audio import analyze_audio
from zhishe_preprocessor.contact_sheet import build_contact_sheet
from zhishe_preprocessor.frames import measure_motion, plan_candidates, select_keyframes
from zhishe_preprocessor.probe import probe_video
from zhishe_preprocessor.scenes import detect_shots
from zhishe_preprocessor.transcript import import_transcript, transcribe, whisper_available

Progress = Callable[[str], None]


@dataclass
class BuildOptions:
    task_type: TaskType = TaskType.REFERENCE
    title: str | None = None
    out_dir: Path | None = None
    sensitivity: str = "standard"
    min_shot_sec: float = 0.5
    max_width: int = 1280
    transcript_file: Path | None = None
    transcribe: bool = False
    whisper_model: str = "small"
    language: str | None = "zh"
    make_zip: bool = True


@dataclass
class BuildResult:
    package: AnalysisPackage
    out_dir: Path
    zip_path: Path | None
    warnings: list[str] = field(default_factory=list)


def default_out_dir(video: Path) -> Path:
    return video.with_name(f"{video.stem}_分析包")


def _prepare_out_dir(out_dir: Path) -> None:
    if out_dir.exists() and any(out_dir.iterdir()):
        if not (out_dir / MANIFEST_NAME).exists():
            raise FileExistsError(f"{out_dir} 已存在且不是分析包目录，请换一个输出目录")
        for name in (MANIFEST_NAME, SUMMARY_NAME, CONTACT_SHEET_NAME, TRANSCRIPT_NAME):
            (out_dir / name).unlink(missing_ok=True)
        shutil.rmtree(out_dir / KEYFRAME_DIR, ignore_errors=True)
    (out_dir / KEYFRAME_DIR).mkdir(parents=True, exist_ok=True)


def build_package(video: Path, options: BuildOptions | None = None, progress: Progress | None = None) -> BuildResult:
    options = options or BuildOptions()
    report = progress or (lambda _message: None)
    video = video.resolve()
    if not video.is_file():
        raise FileNotFoundError(f"找不到视频：{video}")
    out_dir = (options.out_dir or default_out_dir(video)).resolve()
    _prepare_out_dir(out_dir)
    warnings: list[str] = []

    report("读取视频信息")
    info = probe_video(video)
    hdr_tone_mapped = False
    if info.color.hdr:
        hdr_tone_mapped = True
        warnings.append("HDR 素材已自动做色调映射（转 SDR Rec.709）后抽帧与测色，结果供参考，实际调色请以原片监看为准")

    report("切分镜头")
    shots = detect_shots(video, info.duration_sec, options.sensitivity, options.min_shot_sec)

    report(f"挑选代表帧（{len(shots)} 个镜头）")
    best = select_keyframes(
        video, plan_candidates(shots), options.max_width, info.rotation, transfer=info.color.transfer
    )

    report("估算运镜幅度")
    motions = measure_motion(video, shots, info.rotation)

    segments: list[Segment] = []
    tiles: list[tuple[Path, int, float, int | None]] = []
    for shot_index, shot in enumerate(shots):
        keyframes = []
        for slot in sorted(slot for (index, slot) in best if index == shot_index):
            candidate = best[(shot_index, slot)]
            assert candidate.image is not None and candidate.metrics is not None
            relative = f"{KEYFRAME_DIR}/shot_{shot_index + 1:03d}_{slot + 1}.jpg"
            Image.fromarray(candidate.image).save(out_dir / relative, "JPEG", quality=88, optimize=True)
            candidate.image = None
            keyframes.append(Keyframe(path=relative, time_sec=candidate.time_sec, metrics=candidate.metrics))
        if not keyframes:
            warnings.append(f"镜头 {shot_index + 1} 没能解码出画面，已跳过")
            continue
        seg_num = len(segments) + 1
        segments.append(
            Segment(
                index=seg_num,
                start_sec=shot.start_sec,
                end_sec=shot.end_sec,
                detection=shot.detection,  # type: ignore[arg-type]
                keyframes=keyframes,
                motion=motions.get(shot_index),
            )
        )
        multi = len(keyframes) > 1
        for kf_idx, kf in enumerate(keyframes, start=1):
            tiles.append((out_dir / kf.path, seg_num, kf.time_sec, kf_idx if multi else None))

    report("生成联系表")
    build_contact_sheet(tiles, out_dir / CONTACT_SHEET_NAME, portrait=info.display_height > info.display_width)

    audio_summary = None
    if info.audio is not None:
        report("分析音轨响度与踩点")
        audio_summary = analyze_audio(video, [segment.start_sec for segment in segments[1:]])

    transcript, transcript_text = _transcript(video, info.audio is not None, options, warnings, report)
    if transcript_text:
        (out_dir / TRANSCRIPT_NAME).write_text(transcript_text + "\n", encoding="utf-8")

    package = AnalysisPackage(
        task_type=options.task_type,
        title=options.title or video.stem,
        generator=Generator(
            tool="zhishe-preprocessor",
            version=__version__,
            created_at=datetime.now().astimezone().isoformat(timespec="seconds"),
            settings={
                "sensitivity": options.sensitivity,
                "min_shot_sec": options.min_shot_sec,
                "max_width": options.max_width,
                "whisper_model": options.whisper_model if options.transcribe else None,
            },
        ),
        video=info,
        segments=segments,
        transcript=transcript,
        audio_summary=audio_summary,
        hdr_tone_mapped=hdr_tone_mapped,
        warnings=warnings,
    )
    write_manifest(package, out_dir)
    (out_dir / SUMMARY_NAME).write_text(render_summary(package, transcript_text), encoding="utf-8")

    zip_path = None
    if options.make_zip:
        report("打包 ZIP")
        zip_path = zip_directory(out_dir, out_dir.with_suffix(".zip"))
    return BuildResult(package=package, out_dir=out_dir, zip_path=zip_path, warnings=warnings)


def _transcript(
    video: Path, has_audio: bool, options: BuildOptions, warnings: list[str], report: Progress
) -> tuple[Transcript | None, str | None]:
    if options.transcript_file:
        report("导入字幕")
        text = import_transcript(options.transcript_file)
        return (Transcript(source="import", language=options.language), text) if text else (None, None)
    if not options.transcribe:
        return None, None
    if not has_audio:
        warnings.append("视频没有音轨，跳过了转写")
        return None, None
    if not whisper_available():
        warnings.append("没有安装转写组件，跳过了转写（安装方法见 preprocessor/README.md）")
        return None, None
    report(f"本地转写（whisper {options.whisper_model}）")
    text, language = transcribe(video, options.whisper_model, options.language)
    if not text:
        warnings.append("转写没有识别出语音")
        return None, None
    return Transcript(source=f"whisper:{options.whisper_model}", language=language), text
