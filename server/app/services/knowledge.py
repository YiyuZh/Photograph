"""知识库：仓库里的 Markdown 是内置条目（每次启动同步），页面里新增的是自建条目。"""

from __future__ import annotations

import re
from pathlib import Path

import frontmatter
from sqlalchemy import select
from sqlalchemy.orm import Session

from zhishe_contract import TaskType

from app.db import utcnow
from app.models import KnowledgeItem, Task
from app.services import search

CATEGORIES = ["调色", "剪辑", "镜头", "AI 生成", "通用"]
ALL_TYPES = [TaskType.REFERENCE.value, TaskType.IMPROVE.value]


def _clean_tags(tags: list[str] | str | None) -> list[str]:
    if isinstance(tags, str):
        tags = re.split(r"[,，、\s]+", tags)
    seen: list[str] = []
    for tag in tags or []:
        tag = str(tag).strip().lstrip("#")
        if tag and tag not in seen:
            seen.append(tag)
    return seen[:12]


def sync_repo_knowledge(db: Session, root: Path) -> int:
    """把 knowledge 目录下的 *.md 同步进数据库；文件删了，对应的内置条目也删掉。"""
    seen_slugs = set()
    for path in sorted(root.rglob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        post = frontmatter.load(path)
        slug = "repo:" + path.relative_to(root).with_suffix("").as_posix()
        seen_slugs.add(slug)
        title = str(post.get("title") or path.stem)
        item = db.scalar(select(KnowledgeItem).where(KnowledgeItem.slug == slug))
        if item is None:
            item = KnowledgeItem(slug=slug, source="repo")
            db.add(item)
        item.title = title
        item.category = str(post.get("category") or "通用")
        item.tags = _clean_tags(post.get("tags"))
        item.applies_to = [t for t in post.get("applies_to", ALL_TYPES) if t in ALL_TYPES] or ALL_TYPES
        item.priority = int(post.get("priority", 0))
        item.body_md = post.content.strip()
        item.updated_at = utcnow()
        db.flush()
        search.index_knowledge(db, item)
    for item in db.scalars(select(KnowledgeItem).where(KnowledgeItem.source == "repo")):
        if item.slug not in seen_slugs:
            search.remove(db, "knowledge", item.id)
            db.delete(item)
    db.commit()
    return len(seen_slugs)


def list_items(db: Session, query: str = "", category: str = "", tag: str = "") -> list[KnowledgeItem]:
    statement = select(KnowledgeItem)
    if category:
        statement = statement.where(KnowledgeItem.category == category)
    items = list(db.scalars(statement.order_by(KnowledgeItem.priority.desc(), KnowledgeItem.updated_at.desc())))
    if tag:
        items = [item for item in items if tag in item.tags]
    if query:
        order = {ref_id: rank for rank, ref_id in enumerate(search.search(db, "knowledge", query))}
        items = sorted((item for item in items if item.id in order), key=lambda item: order[item.id])
    return items


def all_tags(db: Session) -> list[str]:
    tags: dict[str, int] = {}
    for item in db.scalars(select(KnowledgeItem)):
        for tag in item.tags:
            tags[tag] = tags.get(tag, 0) + 1
    return [tag for tag, _ in sorted(tags.items(), key=lambda pair: (-pair[1], pair[0]))]


def save_user_item(
    db: Session,
    title: str,
    category: str,
    tags: str | list[str],
    body_md: str,
    applies_to: list[str] | None = None,
    item: KnowledgeItem | None = None,
    task_id: int | None = None,
) -> KnowledgeItem:
    title, body_md = title.strip(), body_md.strip()
    if not title or not body_md:
        raise ValueError("标题和内容都要填写")
    if item is None:
        item = KnowledgeItem(slug=f"user:{utcnow().strftime('%Y%m%d%H%M%S%f')}", source="user", task_id=task_id)
        db.add(item)
    elif not item.editable:
        raise ValueError("内置条目请直接修改仓库里的 Markdown 文件")
    item.title = title
    item.category = category if category in CATEGORIES else "通用"
    item.tags = _clean_tags(tags)
    item.applies_to = [t for t in (applies_to or ALL_TYPES) if t in ALL_TYPES] or ALL_TYPES
    item.body_md = body_md
    item.updated_at = utcnow()
    db.flush()
    search.index_knowledge(db, item)
    db.commit()
    return item


def delete_user_item(db: Session, item: KnowledgeItem) -> None:
    if not item.editable:
        raise ValueError("内置条目请直接修改仓库里的 Markdown 文件")
    search.remove(db, "knowledge", item.id)
    db.delete(item)
    db.commit()


def _keywords(task: Task) -> list[str]:
    text = " ".join([task.title, task.description, *task.tags])
    words = re.findall(r"[A-Za-z]{3,}|[一-鿿]{2,}", text)
    grams: set[str] = set()
    for word in words:
        if re.match(r"[A-Za-z]", word):
            grams.add(word.lower())
        else:  # 中文没有分词，取两字片段做粗匹配
            grams.update(word[i : i + 2] for i in range(len(word) - 1))
    return sorted(grams)


def select_for_task(db: Session, task: Task, limit: int = 4) -> list[KnowledgeItem]:
    """挑与任务最相关的几条：适用于当前任务类型，按关键词命中数和优先级排序。"""
    candidates = [item for item in db.scalars(select(KnowledgeItem)) if task.task_type in item.applies_to]
    keywords = _keywords(task)

    def score(item: KnowledgeItem) -> tuple[int, int]:
        haystack = f"{item.title} {' '.join(item.tags)} {item.body_md}".lower()
        return sum(keyword in haystack for keyword in keywords), item.priority

    ranked = sorted(candidates, key=score, reverse=True)
    return ranked[:limit]
