from __future__ import annotations

import shutil
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from zhishe_contract import TaskType

from app.db import utcnow
from app.models import Package, Prompt, Result, Task
from app.services import search
from app.services.knowledge import _clean_tags


def _resolve_reference_id(db: Session, task_type: str, reference_task_id: int | None, self_id: int | None = None) -> int | None:
    if task_type != TaskType.IMPROVE.value or not reference_task_id:
        return None
    if self_id is not None and reference_task_id == self_id:
        return None
    ref = db.get(Task, reference_task_id)
    if ref is None or ref.task_type != TaskType.REFERENCE.value:
        return None
    return ref.id


def list_reference_tasks(db: Session) -> list[Task]:
    return list(
        db.scalars(select(Task).where(Task.task_type == TaskType.REFERENCE.value).order_by(Task.updated_at.desc()).limit(50))
    )


def create_task(
    db: Session,
    title: str,
    task_type: str,
    description: str = "",
    reference_task_id: int | None = None,
) -> Task:
    title = title.strip()
    if not title:
        raise ValueError("任务标题不能为空")
    kind = TaskType(task_type).value
    ref_id = _resolve_reference_id(db, kind, reference_task_id)
    task = Task(title=title[:200], task_type=kind, description=description.strip(), tags=[], reference_task_id=ref_id)
    db.add(task)
    db.flush()
    search.index_task(db, task)
    db.commit()
    return task


def refresh_status(task: Task) -> None:
    if task.results:
        task.status = "result"
    elif task.prompts:
        task.status = "prompt"
    elif task.packages:
        task.status = "package"
    else:
        task.status = "new"


def touch(db: Session, task: Task) -> None:
    """任务内容变化后统一更新：时间、状态、检索索引。调用方负责 commit。"""
    task.updated_at = utcnow()
    refresh_status(task)
    db.flush()
    search.index_task(db, task)


def update_task(
    db: Session,
    task: Task,
    title: str,
    description: str,
    tags: str | list[str],
    reference_task_id: int | None = None,
    update_reference: bool = False,
) -> Task:
    if not title.strip():
        raise ValueError("任务标题不能为空")
    task.title = title.strip()[:200]
    task.description = description.strip()
    task.tags = _clean_tags(tags)
    if update_reference:
        task.reference_task_id = _resolve_reference_id(db, task.task_type, reference_task_id, self_id=task.id)
    touch(db, task)
    db.commit()
    return task


def diff_packages(baseline: Package, current: Package) -> list[dict[str, str]]:
    """对比两个分析包的节奏、色彩、波动、溢出与音频踩点指标。"""
    a, b = baseline.data, current.data
    rows: list[dict[str, str]] = []

    def add(label: str, old: float, new: float, unit: str = "", digits: int = 1, signed: bool = False) -> None:
        delta = round(new - old, digits)
        fmt = f"{{:{'+' if signed else ''}.{digits}f}}"
        delta_str = f"{delta:+.{digits}f}{unit}" if abs(delta) >= 10 ** (-digits) else "持平"
        rows.append(
            {
                "label": label,
                "old": fmt.format(old) + unit,
                "new": fmt.format(new) + unit,
                "delta": delta_str,
                "changed": "yes" if delta_str != "持平" else "no",
            }
        )

    add("镜头数", a.rhythm.shot_count, b.rhythm.shot_count, " 个", digits=0)
    add("平均时长", a.rhythm.average_sec, b.rhythm.average_sec, "s", digits=1)
    add("切频", a.rhythm.cuts_per_minute, b.rhythm.cuts_per_minute, " 次/分", digits=1)
    add("整体亮度", a.color.brightness, b.color.brightness, "", digits=1)
    add("对比度", a.color.contrast, b.color.contrast, "", digits=1)
    add("饱和度", a.color.saturation, b.color.saturation, "%", digits=1)
    add("冷暖", a.color.warmth, b.color.warmth, "", digits=1, signed=True)
    add("亮度波动", a.color.brightness_spread, b.color.brightness_spread, "", digits=1)
    add("冷暖波动", a.color.warmth_spread, b.color.warmth_spread, "", digits=1)
    add("最高高光溢出", a.color.highlights_clipped_max, b.color.highlights_clipped_max, "%", digits=1)
    add("最高暗部死黑", a.color.shadows_clipped_max, b.color.shadows_clipped_max, "%", digits=1)
    if (
        a.audio_summary is not None
        and b.audio_summary is not None
        and a.audio_summary.beat_alignment is not None
        and b.audio_summary.beat_alignment is not None
    ):
        add("切点踩点率", a.audio_summary.beat_alignment, b.audio_summary.beat_alignment, "%", digits=0)
    return rows


def merge_tags(task: Task, tags: list[str]) -> None:
    task.tags = _clean_tags([*task.tags, *tags])


def list_tasks(db: Session, query: str = "", task_type: str = "", status: str = "", tag: str = "") -> list[Task]:
    statement = select(Task).order_by(Task.updated_at.desc())
    if task_type:
        statement = statement.where(Task.task_type == task_type)
    if status:
        statement = statement.where(Task.status == status)
    tasks = list(db.scalars(statement))
    if tag:
        tasks = [task for task in tasks if tag in task.tags]
    if query:
        order = {ref_id: rank for rank, ref_id in enumerate(search.search(db, "task", query))}
        tasks = sorted((task for task in tasks if task.id in order), key=lambda task: order[task.id])
    return tasks


def all_tags(db: Session) -> list[str]:
    counts: dict[str, int] = {}
    for tags in db.scalars(select(Task.tags)):
        for tag in tags or []:
            counts[tag] = counts.get(tag, 0) + 1
    return [tag for tag, _ in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))]


def task_dir(tasks_root: Path, task_id: int) -> Path:
    return tasks_root / str(task_id)


def delete_task(db: Session, task: Task, tasks_root: Path) -> None:
    search.remove(db, "task", task.id)
    folder = task_dir(tasks_root, task.id)
    db.delete(task)
    db.commit()
    shutil.rmtree(folder, ignore_errors=True)


def delete_older_than(db: Session, days: int, tasks_root: Path) -> int:
    cutoff = utcnow() - timedelta(days=days)
    old = list(db.scalars(select(Task).where(Task.updated_at < cutoff)))
    for task in old:
        delete_task(db, task, tasks_root)
    return len(old)


def set_current_prompt(db: Session, task: Task, prompt_id: int) -> Prompt:
    target = next((prompt for prompt in task.prompts if prompt.id == prompt_id), None)
    if target is None:
        raise LookupError("找不到这个 Prompt 版本")
    for prompt in task.prompts:
        prompt.is_current = prompt is target
    db.commit()
    return target


def set_current_result(db: Session, task: Task, result_id: int) -> Result:
    target = next((result for result in task.results if result.id == result_id), None)
    if target is None:
        raise LookupError("找不到这个回填版本")
    for result in task.results:
        result.is_current = result is target
    touch(db, task)
    db.commit()
    return target
