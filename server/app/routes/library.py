"""知识库与 Prompt 模板管理。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy.orm import Session

from zhishe_contract import TaskType

from app.models import KnowledgeItem, PromptTemplate
from app.services import knowledge as knowledge_service
from app.services import prompts as prompt_service
from app.services.knowledge import ALL_TYPES, CATEGORIES
from app.services.prompts import TEMPLATE_VARIABLES, TemplateInvalid
from app.services.settings import get_setting, update_settings
from app.db import get_db
from app.web import current_user, flash, redirect, render, verify_csrf

router = APIRouter(dependencies=[Depends(current_user), Depends(verify_csrf)])


# ---------- 知识库 ----------


def get_item(item_id: int, db: Session = Depends(get_db)) -> KnowledgeItem:
    item = db.get(KnowledgeItem, item_id)
    if item is None:
        raise HTTPException(404, "条目不存在")
    return item


def item_form(item: KnowledgeItem | None = None) -> dict:
    if item is None:
        return {"title": "", "category": "通用", "tags": "", "body_md": "", "applies_to": ALL_TYPES}
    return {"title": item.title, "category": item.category, "tags": "、".join(item.tags), "body_md": item.body_md,
            "applies_to": item.applies_to}


@router.get("/knowledge")
def knowledge_list(request: Request, q: str = "", category: str = "", tag: str = "", db: Session = Depends(get_db)):
    items = knowledge_service.list_items(db, q, category, tag)
    return render(request, "knowledge/list.html", items=items, categories=CATEGORIES, tags=knowledge_service.all_tags(db),
                  filters={"q": q, "category": category, "tag": tag})


@router.get("/knowledge/new")
def new_item_page(request: Request):
    return render(request, "knowledge/form.html", item=None, form=item_form(), categories=CATEGORIES, task_id=None, error=None)


@router.post("/knowledge/new")
def create_item(
    request: Request,
    title: str = Form(""),
    category: str = Form("通用"),
    tags: str = Form(""),
    body_md: str = Form(""),
    applies_to: list[str] = Form([]),
    task_id: int | None = Form(None),
    db: Session = Depends(get_db),
):
    form = {"title": title, "category": category, "tags": tags, "body_md": body_md, "applies_to": applies_to}
    try:
        item = knowledge_service.save_user_item(db, title, category, tags, body_md, applies_to, task_id=task_id)
    except ValueError as exc:
        return render(request, "knowledge/form.html", status_code=422, item=None, form=form, categories=CATEGORIES,
                      task_id=task_id, error=str(exc))
    flash(request, "已加入知识库")
    return redirect(f"/knowledge/{item.id}")


@router.get("/knowledge/{item_id}")
def item_page(request: Request, item: KnowledgeItem = Depends(get_item)):
    return render(request, "knowledge/item.html", item=item)


@router.get("/knowledge/{item_id}/edit")
def edit_item_page(request: Request, item: KnowledgeItem = Depends(get_item)):
    if not item.editable:
        return redirect(f"/knowledge/{item.id}")
    return render(request, "knowledge/form.html", item=item, form=item_form(item), categories=CATEGORIES, task_id=None, error=None)


@router.post("/knowledge/{item_id}/edit")
def edit_item(
    request: Request,
    title: str = Form(""),
    category: str = Form("通用"),
    tags: str = Form(""),
    body_md: str = Form(""),
    applies_to: list[str] = Form([]),
    item: KnowledgeItem = Depends(get_item),
    db: Session = Depends(get_db),
):
    form = {"title": title, "category": category, "tags": tags, "body_md": body_md, "applies_to": applies_to}
    try:
        knowledge_service.save_user_item(db, title, category, tags, body_md, applies_to, item=item)
    except ValueError as exc:
        return render(request, "knowledge/form.html", status_code=422, item=item, form=form, categories=CATEGORIES,
                      task_id=None, error=str(exc))
    flash(request, "已保存")
    return redirect(f"/knowledge/{item.id}")


@router.post("/knowledge/{item_id}/delete")
def delete_item(request: Request, item: KnowledgeItem = Depends(get_item), db: Session = Depends(get_db)):
    try:
        knowledge_service.delete_user_item(db, item)
    except ValueError as exc:
        flash(request, str(exc), "error")
        return redirect(f"/knowledge/{item.id}")
    flash(request, f"已删除“{item.title}”")
    return redirect("/knowledge")


# ---------- Prompt 模板 ----------


def get_template(template_id: int, db: Session = Depends(get_db)) -> PromptTemplate:
    template = db.get(PromptTemplate, template_id)
    if template is None:
        raise HTTPException(404, "模板不存在")
    return template


def template_form(template: PromptTemplate | None = None, copy: bool = False) -> dict:
    if template is None:
        return {"name": "", "task_type": TaskType.REFERENCE.value, "description": "", "body": "", "follow_ups": ""}
    return {
        "name": template.name + ("（副本）" if copy else ""),
        "task_type": template.task_type,
        "description": template.description,
        "body": template.body,
        "follow_ups": "\n".join(template.follow_ups),
    }


def _defaults(db: Session) -> set[str]:
    return {get_setting(db, f"default_template_{kind.value}") for kind in TaskType}


@router.get("/templates")
def template_list(request: Request, db: Session = Depends(get_db)):
    groups = [(kind, prompt_service.list_templates(db, kind.value)) for kind in TaskType]
    return render(request, "templates/list.html", groups=groups, defaults=_defaults(db))


def _template_editor(request: Request, template, form, error=None, preview=None, status_code=200):
    return render(request, "templates/form.html", status_code=status_code, template=template, form=form, error=error,
                  preview=preview, variables=TEMPLATE_VARIABLES)


@router.get("/templates/new")
def new_template_page(request: Request, copy: int | None = None, db: Session = Depends(get_db)):
    source = db.get(PromptTemplate, copy) if copy else None
    return _template_editor(request, None, template_form(source, copy=True) if source else template_form())


def _save_or_preview(request, db, template, action, name, task_type, description, body, follow_ups):
    form = {"name": name, "task_type": task_type, "description": description, "body": body, "follow_ups": follow_ups}
    try:
        if action == "preview":
            return _template_editor(request, template, form, preview=prompt_service.preview_template(body, task_type))
        saved = prompt_service.save_user_template(db, name, task_type, body, description, follow_ups, template)
    except (TemplateInvalid, ValueError) as exc:
        return _template_editor(request, template, form, error=str(exc), status_code=422)
    flash(request, "模板已保存")
    return redirect(f"/templates/{saved.id}")


@router.post("/templates/new")
def create_template(
    request: Request,
    action: str = Form("save"),
    name: str = Form(""),
    task_type: str = Form("reference"),
    description: str = Form(""),
    body: str = Form(""),
    follow_ups: str = Form(""),
    db: Session = Depends(get_db),
):
    return _save_or_preview(request, db, None, action, name, task_type, description, body, follow_ups)


@router.get("/templates/{template_id}")
def template_page(request: Request, template: PromptTemplate = Depends(get_template), db: Session = Depends(get_db)):
    if template.editable:
        return _template_editor(request, template, template_form(template))
    return render(request, "templates/view.html", template=template, is_default=template.key in _defaults(db),
                  preview=prompt_service.preview_template(template.body, template.task_type))


@router.post("/templates/{template_id}")
def update_template(
    request: Request,
    action: str = Form("save"),
    name: str = Form(""),
    task_type: str = Form("reference"),
    description: str = Form(""),
    body: str = Form(""),
    follow_ups: str = Form(""),
    template: PromptTemplate = Depends(get_template),
    db: Session = Depends(get_db),
):
    if not template.editable:
        return redirect(f"/templates/new?copy={template.id}")
    return _save_or_preview(request, db, template, action, name, task_type, description, body, follow_ups)


@router.post("/templates/{template_id}/default")
def make_default(request: Request, template: PromptTemplate = Depends(get_template), db: Session = Depends(get_db)):
    update_settings(db, {f"default_template_{template.task_type}": template.key})
    flash(request, f"“{template.name}”已设为{TaskType(template.task_type).label}的默认模板")
    return redirect("/templates")


@router.post("/templates/{template_id}/delete")
def delete_template(request: Request, template: PromptTemplate = Depends(get_template), db: Session = Depends(get_db)):
    if not template.editable:
        flash(request, "内置模板不能删除", "error")
        return redirect(f"/templates/{template.id}")
    if template.key in _defaults(db):
        update_settings(db, {f"default_template_{template.task_type}": f"{template.task_type}_default"})
    db.delete(template)
    db.commit()
    flash(request, f"已删除模板“{template.name}”")
    return redirect("/templates")
