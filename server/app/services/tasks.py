from __future__ import annotations

import shutil
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from zhishe_contract import TaskType

from app.db import utcnow
from app.models import Prompt, Result, Task
from app.services import search
from app.services.knowledge import _clean_tags


def create_task(db: Session, title: str, task_type: str, description: str = "") -> Task:
    title = title.strip()
    if not title:
        raise ValueError("任务标题不能为空")
    task = Task(title=title[:200], task_type=TaskType(task_type).value, description=description.strip(), tags=[])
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


def update_task(db: Session, task: Task, title: str, description: str, tags: str | list[str]) -> Task:
    if not title.strip():
        raise ValueError("任务标题不能为空")
    task.title = title.strip()[:200]
    task.description = description.strip()
    task.tags = _clean_tags(tags)
    touch(db, task)
    db.commit()
    return task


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
