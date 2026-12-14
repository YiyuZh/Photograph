"""导入本地工具生成的分析包 ZIP：只解出契约里引用到的文件。"""

from __future__ import annotations

import io
import shutil
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from sqlalchemy.orm import Session

from zhishe_contract import (
    MANIFEST_NAME,
    SUMMARY_NAME,
    AnalysisPackage,
    PackageError,
    TaskType,
    dump_manifest,
    parse_manifest,
)
from zhishe_contract.describe import render_summary

from app.config import Settings
from app.models import Package, Task
from app.services import tasks as task_service

MAX_FILES = 3000
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
IGNORED_PARTS = {"__MACOSX", ".DS_Store", "Thumbs.db"}


class PackageRejected(Exception):
    def __init__(self, message: str, issues: list[str] | None = None, status_code: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.issues = issues or []
        self.status_code = status_code

    def as_detail(self) -> dict:
        return {"message": self.message, "issues": self.issues}


def save_stream(source: BinaryIO, dest: Path, max_bytes: int) -> int:
    """把上传内容分块写到磁盘，超过上限立即停止。"""
    size = 0
    with dest.open("wb") as out:
        while chunk := source.read(1024 * 1024):
            size += len(chunk)
            if size > max_bytes:
                raise PackageRejected(f"分析包超过 {max_bytes // 1024 // 1024} MB 上限", status_code=413)
            out.write(chunk)
    if size == 0:
        raise PackageRejected("上传的文件是空的")
    return size


def _manifest_prefix(names: list[str]) -> str:
    if MANIFEST_NAME in names:
        return ""
    candidates = [name for name in names if PurePosixPath(name).name == MANIFEST_NAME and name.count("/") == 1]
    if len(candidates) == 1:
        return candidates[0][: -len(MANIFEST_NAME)]
    raise PackageRejected("ZIP 里没有 package.json", ["请上传本地工具生成的分析包 ZIP（zhishe-package/2）"])


def _read_archive(archive: zipfile.ZipFile, max_bytes: int) -> tuple[dict[str, zipfile.ZipInfo], str, AnalysisPackage]:
    infos = [
        info
        for info in archive.infolist()
        if not info.is_dir() and not IGNORED_PARTS & set(PurePosixPath(info.filename).parts)
    ]
    if len(infos) > MAX_FILES:
        raise PackageRejected(f"ZIP 里的文件超过 {MAX_FILES} 个")
    if sum(info.file_size for info in infos) > max_bytes * 4:
        raise PackageRejected("ZIP 解压后体积异常")
    by_name = {info.filename: info for info in infos}
    prefix = _manifest_prefix(list(by_name))
    manifest_info = by_name[prefix + MANIFEST_NAME]
    if manifest_info.file_size > MAX_MANIFEST_BYTES:
        raise PackageRejected("package.json 体积异常")
    try:
        data = parse_manifest(archive.read(manifest_info))
    except PackageError as exc:
        raise PackageRejected(exc.message, exc.issues) from exc
    missing = [name for name in data.referenced_files() if prefix + name not in by_name]
    if missing:
        raise PackageRejected("分析包缺少引用的文件", [f"找不到 {name}" for name in missing])
    return by_name, prefix, data


def _open(zip_path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise PackageRejected("不是有效的 ZIP 文件") from exc


def peek(zip_path: Path, max_bytes: int) -> AnalysisPackage:
    """只校验并读出 package.json，用来在建任务前拿到标题和类型。"""
    with _open(zip_path) as archive:
        return _read_archive(archive, max_bytes)[2]


def import_package(db: Session, task: Task, zip_path: Path, original_name: str, tasks_root: Path, max_bytes: int) -> Package:
    with _open(zip_path) as archive:
        by_name, prefix, data = _read_archive(archive, max_bytes)
        wanted = data.referenced_files()

        package_uuid = str(uuid.uuid4())
        dest = task_service.task_dir(tasks_root, task.id) / "packages" / package_uuid
        dest.mkdir(parents=True)
        try:
            for name in wanted:
                target = (dest / name).resolve()
                if not target.is_relative_to(dest.resolve()):
                    raise PackageRejected("分析包里有非法路径", [name])
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(by_name[prefix + name]) as src, target.open("wb") as out:
                    shutil.copyfileobj(src, out)
            transcript = (dest / data.transcript.path).read_text(encoding="utf-8", errors="replace") if data.transcript else None
            summary = render_summary(data, transcript)
            (dest / MANIFEST_NAME).write_text(dump_manifest(data), encoding="utf-8")
            (dest / SUMMARY_NAME).write_text(summary, encoding="utf-8")
        except BaseException:
            shutil.rmtree(dest, ignore_errors=True)
            raise

    notices = list(data.warnings)
    if data.task_type.value != task.task_type:
        notices.append(
            f"分析包标记为“{data.task_type.label}”，当前任务是“{TaskType(task.task_type).label}”，按任务类型生成 Prompt"
        )
    package = Package(
        task_id=task.id,
        uuid=package_uuid,
        original_name=original_name[:255],
        size_bytes=zip_path.stat().st_size,
        manifest=data.model_dump(mode="json"),
        summary_md=summary,
        transcript=transcript,
        notices=notices,
    )
    task.packages.append(package)
    task_service.touch(db, task)
    db.commit()
    return package


def package_dir(tasks_root: Path, package: Package) -> Path:
    return tasks_root / package.relative_dir


def resolve_file(tasks_root: Path, package: Package, relative: str) -> Path | None:
    base = package_dir(tasks_root, package).resolve()
    target = (base / relative).resolve()
    if target.is_relative_to(base) and target.is_file():
        return target
    return None


def bundle(tasks_root: Path, package: Package, names: list[str], extra: dict[str, str] | None = None) -> bytes:
    """把指定文件（和额外的文本文件）打成 ZIP，给“下载素材”用。"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            path = resolve_file(tasks_root, package, name)
            if path is not None:
                archive.write(path, name)
        for name, content in (extra or {}).items():
            archive.writestr(name, content)
    return buffer.getvalue()


def save_selected_frames(db: Session, package: Package, paths: list[str] | None) -> list[str] | None:
    """保存用户在看片台手动圈选的帧；传入 None 或空列表时恢复自动挑帧。"""
    if not paths:
        package.selected_frames = None
        db.commit()
        return None
    valid = {kf.path for _, kf, _ in package.data.all_keyframes()}
    cleaned: list[str] = []
    for path in paths:
        if path in valid and path not in cleaned:
            cleaned.append(path)
    package.selected_frames = cleaned or None
    db.commit()
    return package.selected_frames


def import_upload(
    db: Session,
    settings: Settings,
    source: BinaryIO,
    filename: str,
    task: Task | None = None,
    title: str = "",
    task_type: str | None = None,
    description: str = "",
    reference_task_id: int | None = None,
) -> Package:
    """接收一次上传：落盘、校验、（需要时）建任务、导入。失败时不留下半成品。"""
    max_bytes = settings.max_upload_mb * 1024 * 1024
    staged = settings.tmp_dir / f"upload-{uuid.uuid4().hex}.zip"
    created = False
    try:
        save_stream(source, staged, max_bytes)
        if task is None:
            data = peek(staged, max_bytes)
            task = task_service.create_task(
                db,
                title.strip() or data.title,
                task_type or data.task_type.value,
                description,
                reference_task_id=reference_task_id,
            )
            created = True
        return import_package(db, task, staged, filename or "package.zip", settings.tasks_dir, max_bytes)
    except Exception:
        db.rollback()
        if created and task is not None:
            task_service.delete_task(db, task, settings.tasks_dir)
        raise
    finally:
        staged.unlink(missing_ok=True)
