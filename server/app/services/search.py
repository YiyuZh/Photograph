"""SQLite FTS5（trigram）全文检索：知识库条目和任务都进同一张索引表。"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import KnowledgeItem, Task


def _replace(db: Session, kind: str, ref_id: int, title: str, body: str) -> None:
    db.execute(text("DELETE FROM search_index WHERE kind = :kind AND ref_id = :ref_id"), {"kind": kind, "ref_id": ref_id})
    db.execute(
        text("INSERT INTO search_index (kind, ref_id, title, body) VALUES (:kind, :ref_id, :title, :body)"),
        {"kind": kind, "ref_id": ref_id, "title": title, "body": body},
    )


def remove(db: Session, kind: str, ref_id: int) -> None:
    db.execute(text("DELETE FROM search_index WHERE kind = :kind AND ref_id = :ref_id"), {"kind": kind, "ref_id": ref_id})


def index_knowledge(db: Session, item: KnowledgeItem) -> None:
    _replace(db, "knowledge", item.id, item.title, " ".join([item.category, *item.tags, item.body_md]))


def index_task(db: Session, task: Task) -> None:
    parts = [task.description, *task.tags]
    if task.package:
        parts.append(task.package.data.video.file_name)
    if task.current_result:
        parts.append(task.current_result.raw_text)
    _replace(db, "task", task.id, task.title, " ".join(parts))


def search(db: Session, kind: str, query: str, limit: int = 200) -> list[int]:
    """返回匹配的 ref_id，按相关度排序。3 个字以上走索引，更短的退回逐行匹配。"""
    query = query.strip()
    if not query:
        return []
    if len(query) >= 3:
        phrase = '"' + query.replace('"', '""') + '"'
        rows = db.execute(
            text(
                "SELECT ref_id FROM search_index WHERE search_index MATCH :q AND kind = :kind "
                "ORDER BY bm25(search_index, 0, 0, 3.0, 1.0) LIMIT :limit"
            ),
            {"q": phrase, "kind": kind, "limit": limit},
        )
    else:
        rows = db.execute(
            text(
                "SELECT ref_id FROM search_index WHERE kind = :kind AND (title LIKE :like OR body LIKE :like) LIMIT :limit"
            ),
            {"like": f"%{query}%", "kind": kind, "limit": limit},
        )
    return [int(row[0]) for row in rows]
