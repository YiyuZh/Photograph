"""Prompt 模板与生成。模板是 Jinja2 文本：仓库里的为内置模板，页面里可以新建自定义模板。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import frontmatter
from jinja2 import StrictUndefined, TemplateError
from jinja2.sandbox import SandboxedEnvironment
from sqlalchemy import select
from sqlalchemy.orm import Session

from zhishe_contract import AnalysisPackage, TaskType
from zhishe_contract.describe import METRIC_NOTE, audio_text, color_text, rhythm_text, segment_lines, video_facts
from zhishe_contract.samples import sample_package

from app.db import utcnow
from app.models import KnowledgeItem, Prompt, PromptTemplate, Task
from app.services import knowledge as knowledge_service
from app.services import tasks as task_service
from app.services.reports import output_format
from app.services.settings import get_setting

_env = SandboxedEnvironment(undefined=StrictUndefined, keep_trailing_newline=True, autoescape=False)
MAX_ATTACHED_KEYFRAMES = 8
MAX_TRANSCRIPT_CHARS = 3000

TEMPLATE_VARIABLES = {
    "task.title": "任务标题",
    "task.description": "任务说明",
    "task_type": "任务类型（拆解参考视频 / 优化我的视频）",
    "video_facts": "视频基础信息，列表",
    "rhythm": "镜头节奏统计",
    "color": "整体色彩测量",
    "audio": "音轨响度与踩点统计，没有音轨时为空",
    "metric_note": "指标含义说明",
    "segments": "逐镜头的时间、画面指标与运镜幅度，列表",
    "transcript": "字幕/口播文本，没有时为空",
    "reference": "关联的参考视频对标基准（优化任务可选），含 title/rhythm/color/summary 等",
    "knowledge": "引用的知识条目，列表，每项有 title 和 body",
    "attachments": "建议随 Prompt 上传的图片文件名，列表",
    "output_format": "要求模型使用的单遍结构化 Markdown 输出格式",
}


class TemplateInvalid(ValueError):
    pass


# ---------- 模板 ----------


def sync_repo_templates(db: Session, root: Path) -> int:
    seen = set()
    for path in sorted(root.glob("*.md")):
        post = frontmatter.load(path)
        key = str(post.get("key") or path.stem)
        seen.add(key)
        template = db.scalar(select(PromptTemplate).where(PromptTemplate.key == key))
        if template is None:
            template = PromptTemplate(key=key, source="repo")
            db.add(template)
        template.task_type = TaskType(post["task_type"]).value
        template.name = str(post.get("name") or key)
        template.description = str(post.get("description") or "")
        template.follow_ups = [str(item) for item in post.get("follow_ups", [])]
        template.body = post.content.strip() + "\n"
        template.updated_at = utcnow()
    for template in db.scalars(select(PromptTemplate).where(PromptTemplate.source == "repo")):
        if template.key not in seen:
            db.delete(template)
    db.commit()
    return len(seen)


def list_templates(db: Session, task_type: str | None = None) -> list[PromptTemplate]:
    statement = select(PromptTemplate).order_by(PromptTemplate.task_type, PromptTemplate.source, PromptTemplate.name)
    if task_type:
        statement = statement.where(PromptTemplate.task_type == task_type)
    return list(db.scalars(statement))


def default_template(db: Session, task_type: TaskType) -> PromptTemplate:
    key = get_setting(db, f"default_template_{task_type.value}")
    template = db.scalar(select(PromptTemplate).where(PromptTemplate.key == key)) if key else None
    if template is None or template.task_type != task_type.value:
        template = db.scalar(
            select(PromptTemplate).where(PromptTemplate.task_type == task_type.value).order_by(PromptTemplate.source, PromptTemplate.id)
        )
    if template is None:
        raise LookupError(f"没有可用的{task_type.label}模板")
    return template


def _render(body: str, context: dict[str, Any]) -> str:
    try:
        text = _env.from_string(body).render(**context)
    except TemplateError as exc:
        raise TemplateInvalid(f"模板渲染失败：{exc}") from exc
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def save_user_template(
    db: Session,
    name: str,
    task_type: str,
    body: str,
    description: str = "",
    follow_ups: str = "",
    template: PromptTemplate | None = None,
) -> PromptTemplate:
    name, body = name.strip(), body.strip()
    if not name or not body:
        raise TemplateInvalid("名称和模板内容都要填写")
    kind = TaskType(task_type)
    preview_template(body, kind.value)
    if template is None:
        template = PromptTemplate(key=f"custom_{utcnow().strftime('%Y%m%d%H%M%S')}", source="user")
        db.add(template)
    elif not template.editable:
        raise TemplateInvalid("内置模板请复制一份再修改")
    template.name = name
    template.task_type = kind.value
    template.description = description.strip()
    template.body = body + "\n"
    template.follow_ups = [line.strip(" -") for line in follow_ups.splitlines() if line.strip(" -")]
    template.updated_at = utcnow()
    db.commit()
    return template


def preview_template(body: str, task_type: str) -> str:
    """用内置示例分析包渲染一遍，既是预览也是校验。"""
    kind = TaskType(task_type)
    sample = sample_package(kind, with_transcript=True)
    task = Task(title="示例任务：" + sample.title, description="这是用示例分析包生成的预览", task_type=kind.value, tags=[])
    sample_items = [KnowledgeItem(title="示例知识条目", body_md="这里会放入与任务相关的知识库内容。")]
    return _render(body, _context(task, sample, "[0:00.5 - 0:02.0] 示例口播文字", sample_items, pick_attachments(sample)))


# ---------- 生成 ----------


def pick_attachments(package: AnalysisPackage, selected_frames: list[str] | None = None) -> list[str]:
    """联系表 + 关键帧：若用户在看片台手动圈选了帧则按圈选发送，否则从全部关键帧（含长镜头子帧）均匀抽样最多 8 张。"""
    all_paths = [kf.path for _, kf, _ in package.all_keyframes()]
    valid_set = set(all_paths)
    if selected_frames:
        chosen = []
        for path in selected_frames:
            if path in valid_set and path not in chosen:
                chosen.append(path)
        if chosen:
            return [package.contact_sheet, *chosen]
    picked = list(all_paths)
    if len(picked) > MAX_ATTACHED_KEYFRAMES:
        step = (len(picked) - 1) / (MAX_ATTACHED_KEYFRAMES - 1)
        picked = [picked[round(i * step)] for i in range(MAX_ATTACHED_KEYFRAMES)]
    return [package.contact_sheet, *picked]


def _reference_context(task: Task) -> dict[str, Any] | None:
    ref = task.reference_task
    if ref is None:
        return None
    ctx: dict[str, Any] = {
        "title": ref.title,
        "tags": list(ref.tags),
        "rhythm": "",
        "color": "",
        "audio": "",
        "summary": "",
        "color_style": "",
        "structure": "",
    }
    if ref.package is not None:
        data = ref.package.data
        ctx["rhythm"] = rhythm_text(data.rhythm)
        ctx["color"] = color_text(data.color)
        ctx["audio"] = audio_text(data.audio_summary, data.rhythm.shot_count)
    if ref.current_result is not None:
        sections = ref.current_result.structured.get("sections", {})
        if isinstance(sections.get("summary"), str):
            ctx["summary"] = _compact(sections["summary"], 400)
        color_sec = sections.get("color")
        if isinstance(color_sec, dict) and color_sec.get("style"):
            ctx["color_style"] = str(color_sec["style"])
        elif isinstance(color_sec, str):
            ctx["color_style"] = _compact(color_sec, 240)
        if isinstance(sections.get("structure"), str):
            ctx["structure"] = _compact(sections["structure"], 320)
    return ctx


def _trim_transcript(text: str | None) -> str:
    if not text:
        return ""
    text = text.strip()
    if len(text) <= MAX_TRANSCRIPT_CHARS:
        return text
    return text[:MAX_TRANSCRIPT_CHARS].rsplit("\n", 1)[0] + "\n……（后略，完整内容见 transcript.txt）"


def _context(task: Task, package: AnalysisPackage, transcript: str, items: list[KnowledgeItem], attachments: list[str]) -> dict[str, Any]:
    return {
        "task": {"title": task.title, "description": task.description or ""},
        "task_type": TaskType(task.task_type).label,
        "video_facts": video_facts(package.video),
        "rhythm": rhythm_text(package.rhythm),
        "color": color_text(package.color),
        "audio": audio_text(package.audio_summary, package.rhythm.shot_count),
        "metric_note": METRIC_NOTE,
        "segments": segment_lines(package, limit=40),
        "transcript": _trim_transcript(transcript),
        "reference": _reference_context(task),
        "knowledge": [{"title": item.title, "body": _compact(item.body_md)} for item in items],
        "attachments": [Path(name).name for name in attachments],
        "output_format": output_format(TaskType(task.task_type)),
    }


def _compact(markdown: str, limit: int = 600) -> str:
    text = re.sub(r"\n{3,}", "\n\n", markdown.strip())
    return text if len(text) <= limit else text[:limit].rstrip() + "……"


def generate_prompt(
    db: Session,
    task: Task,
    template_key: str | None = None,
    knowledge_ids: list[int] | None = None,
) -> Prompt:
    package_row = task.package
    if package_row is None:
        raise ValueError("先导入分析包，再生成 Prompt")
    if template_key:
        template = db.scalar(select(PromptTemplate).where(PromptTemplate.key == template_key))
        if template is None or template.task_type != task.task_type:
            raise ValueError("模板不存在或与任务类型不符")
    else:
        template = default_template(db, task.type)
    if knowledge_ids is not None:
        selected_map = {
            item.id: item
            for item in db.scalars(select(KnowledgeItem).where(KnowledgeItem.id.in_(knowledge_ids)))
        }
        items = [selected_map[kid] for kid in knowledge_ids if kid in selected_map]
    else:
        items = knowledge_service.select_for_task(db, task) if get_setting(db, "knowledge_in_prompt") else []
    attachments = pick_attachments(package_row.data, package_row.selected_frames)
    body = _render(template.body, _context(task, package_row.data, package_row.transcript or "", items, attachments))

    for prompt in task.prompts:
        prompt.is_current = False
    prompt = Prompt(
        task_id=task.id,
        package_id=package_row.id,
        version=max((p.version for p in task.prompts), default=0) + 1,
        template_key=template.key,
        template_name=template.name,
        body=body,
        attachments=attachments,
        follow_ups=list(template.follow_ups),
        knowledge_ids=[item.id for item in items],
        is_current=True,
    )
    task.prompts.append(prompt)
    task_service.touch(db, task)
    db.commit()
    return prompt
