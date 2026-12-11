from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import Result, Task
from app.services import tasks as task_service
from app.services.reports import parse_result

MAX_RESULT_CHARS = 200_000


def save_result(db: Session, task: Task, raw_text: str, source_model: str = "", note: str = "") -> Result:
    raw_text = raw_text.replace("\r\n", "\n").strip()
    if not raw_text:
        raise ValueError("回填内容是空的")
    if len(raw_text) > MAX_RESULT_CHARS:
        raise ValueError("回填内容太长了，请只粘贴模型的回答")
    parsed = parse_result(raw_text, task.type)
    for result in task.results:
        result.is_current = False
    prompt = task.current_prompt
    result = Result(
        task_id=task.id,
        prompt_id=prompt.id if prompt else None,
        version=max((r.version for r in task.results), default=0) + 1,
        source_model=source_model.strip()[:64],
        note=note.strip(),
        raw_text=raw_text,
        structured={"sections": parsed["sections"], "markdown": parsed["markdown"]},
        parse_method=parsed["method"],
        detected_type=parsed["detected_type"],
        is_current=True,
    )
    task.results.append(result)
    task_service.merge_tags(task, parsed["tags"])
    task_service.touch(db, task)
    db.commit()
    return result
