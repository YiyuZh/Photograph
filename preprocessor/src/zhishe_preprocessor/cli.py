"""命令行入口：``zhishe start`` 交互式，``zhishe build`` 一行命令。"""

from __future__ import annotations

import webbrowser
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.prompt import Confirm, Prompt
from rich.table import Table

from zhishe_contract import TaskType
from zhishe_contract.describe import audio_text, color_text, rhythm_text, transcript_source

from zhishe_preprocessor import __version__
from zhishe_preprocessor.pipeline import BuildOptions, BuildResult, build_package
from zhishe_preprocessor.probe import probe_video
from zhishe_preprocessor.transcript import whisper_available
from zhishe_preprocessor.upload import (
    ServerConfig,
    UploadError,
    check_connection,
    clear_config,
    load_config,
    save_config,
    upload_package,
)

app = typer.Typer(add_completion=False, help="智摄本地预处理工具", rich_markup_mode="rich")
console = Console()

VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mts", ".m2ts"}


def _clean_path(raw: str) -> Path:
    return Path(raw.strip().strip('"').strip("'").strip()).expanduser()


def _run_build(video: Path, options: BuildOptions) -> BuildResult:
    with console.status("准备中…") as status:
        result = build_package(video, options, progress=lambda message: status.update(message + "…"))
    package = result.package
    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_row("视频", f"{package.video.file_name}（{package.video.duration_sec:.1f}s，{package.video.resolution}）")
    table.add_row("节奏", rhythm_text(package.rhythm))
    table.add_row("色彩", color_text(package.color))
    if package.audio_summary is not None:
        table.add_row("声音", audio_text(package.audio_summary, package.rhythm.shot_count))
    table.add_row("字幕", transcript_source(package.transcript.source) if package.transcript else "无")
    table.add_row("输出", str(result.out_dir))
    if result.zip_path:
        size_mb = result.zip_path.stat().st_size / 1024 / 1024
        table.add_row("ZIP", f"{result.zip_path}（{size_mb:.1f} MB）")
    console.print(table)
    for warning in result.warnings:
        console.print(f"[yellow]· {warning}[/yellow]")
    return result


def _upload(result: BuildResult, config: ServerConfig, task_id: int | None, open_browser: bool) -> None:
    assert result.zip_path is not None
    try:
        with console.status(f"上传到 {config.server}…"):
            payload = upload_package(result.zip_path, config, result.package.task_type, result.package.title, task_id)
    except (UploadError, OSError) as exc:
        console.print(f"[red]上传没有成功：{exc}[/red]\n分析包已保存在本地，可以在网页里手动上传 ZIP。")
        raise typer.Exit(1) from exc
    console.print(f"[green]已上传到任务 #{payload['task_id']}[/green] {payload['url']}")
    if open_browser:
        webbrowser.open(payload["url"])


@app.command()
def build(
    video: Annotated[Path, typer.Argument(help="视频文件", exists=True, dir_okay=False)],
    task_type: Annotated[TaskType, typer.Option("--type", "-t", help="reference=拆解参考视频，improve=优化我的视频")] = TaskType.REFERENCE,
    title: Annotated[str | None, typer.Option(help="任务标题，默认用文件名")] = None,
    out: Annotated[Path | None, typer.Option(help="输出目录，默认在视频旁边")] = None,
    sensitivity: Annotated[str, typer.Option(help="镜头切分敏感度：low / standard / high")] = "standard",
    transcript: Annotated[Path | None, typer.Option(help="导入字幕文件（txt/srt/vtt）", exists=True, dir_okay=False)] = None,
    transcribe: Annotated[bool, typer.Option(help="用 faster-whisper 本地转写")] = False,
    whisper_model: Annotated[str, typer.Option(help="转写模型：tiny / base / small / medium / large-v3")] = "small",
    upload: Annotated[bool | None, typer.Option(help="生成后上传到服务器；默认已登录就上传")] = None,
    task: Annotated[int | None, typer.Option(help="上传到已有任务的编号，默认新建任务")] = None,
    open_browser: Annotated[bool, typer.Option("--open/--no-open", help="上传后打开浏览器")] = True,
) -> None:
    """把视频整理成分析包。"""
    options = BuildOptions(
        task_type=task_type,
        title=title,
        out_dir=out,
        sensitivity=sensitivity,
        transcript_file=transcript,
        transcribe=transcribe,
        whisper_model=whisper_model,
    )
    result = _run_build(video, options)
    config = load_config()
    if upload is None:
        upload = config is not None
    if upload:
        if config is None:
            console.print("[red]还没有登录服务器，先运行 zhishe login[/red]")
            raise typer.Exit(1)
        _upload(result, config, task, open_browser)


@app.command()
def start(video: Annotated[str | None, typer.Argument(help="视频文件，可以直接拖到启动器上")] = None) -> None:
    """一步步提问的交互模式。"""
    console.print(f"[bold]智摄本地预处理[/bold] v{__version__}\n")
    while True:
        raw = video or Prompt.ask("把视频文件拖进这个窗口，然后回车")
        path = _clean_path(raw)
        if path.is_file() and path.suffix.lower() in VIDEO_SUFFIXES:
            break
        console.print(f"[red]不是可用的视频文件：{path}[/red]")
        video = None
    choice = Prompt.ask("这是哪种视频？ [1] 拆解参考视频  [2] 优化我的视频", choices=["1", "2"], default="1")
    options = BuildOptions(task_type=TaskType.REFERENCE if choice == "1" else TaskType.IMPROVE, title=path.stem)
    subtitle = Prompt.ask("有字幕文件就拖进来，没有直接回车", default="", show_default=False)
    if subtitle.strip():
        options.transcript_file = _clean_path(subtitle)
    elif whisper_available():
        options.transcribe = Confirm.ask("用本地模型转写口播吗？", default=False)
    result = _run_build(path, options)
    config = load_config()
    if config and Confirm.ask(f"上传到 {config.server}？", default=True):
        _upload(result, config, None, open_browser=True)


@app.command()
def probe(video: Annotated[Path, typer.Argument(exists=True, dir_okay=False)]) -> None:
    """只看视频信息，不生成分析包。"""
    console.print_json(probe_video(video).model_dump_json())


@app.command()
def login(
    server: Annotated[str, typer.Argument(help="服务器地址，例如 https://photo.zenithy.art")],
    token: Annotated[str, typer.Option(prompt="访问令牌（网页“设置”里生成）", hide_input=True)],
) -> None:
    """保存服务器地址和访问令牌。"""
    config = ServerConfig(server=server.rstrip("/"), token=token.strip())
    try:
        username = check_connection(config)
    except Exception as exc:  # noqa: BLE001 - 把连接错误原样告诉用户
        console.print(f"[red]连接失败：{exc}[/red]")
        raise typer.Exit(1) from exc
    path = save_config(config.server, config.token)
    console.print(f"[green]已登录 {config.server}（{username}）[/green]，配置保存在 {path}")


@app.command()
def logout() -> None:
    """删除本机保存的服务器令牌。"""
    clear_config()
    console.print("已退出")


if __name__ == "__main__":
    app()
