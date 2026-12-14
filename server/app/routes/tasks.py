"""任务主流程：建任务 → 导入分析包 → 生成 Prompt → 回填结果 → 看报告。"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from zhishe_contract import TaskType

from app.db import get_db
from app.models import Package, Prompt, Result, Task
from app.services import knowledge as knowledge_service
from app.services import packages as package_service
from app.services import prompts as prompt_service
from app.services import results as result_service
from app.services import tasks as task_service
from app.services.knowledge import CATEGORIES
from app.services.packages import PackageRejected
from app.services.reports import FIELD_LABELS, SECTIONS, export_markdown, resolve_item_shots
from app.services.settings import get_setting
from app.web import current_user, flash, redirect, render, settings_of, verify_csrf

router = APIRouter(dependencies=[Depends(current_user), Depends(verify_csrf)])

STAGE_PATH = {"new": "", "package": "/prompt", "prompt": "/result", "result": "/report"}
MAX_TEXT_UPLOAD = 1024 * 1024


def get_task(task_id: int, db: Session = Depends(get_db)) -> Task:
    task = db.get(Task, task_id)
    if task is None:
        raise HTTPException(404, "任务不存在")
    return task


def next_url(task: Task) -> str:
    return f"/tasks/{task.id}{STAGE_PATH[task.status]}"


def attachment(content: str | bytes, filename: str, media_type: str) -> Response:
    disposition = f"attachment; filename*=UTF-8''{quote(filename)}"
    return Response(content, media_type=media_type, headers={"Content-Disposition": disposition})


def safe_filename(text: str) -> str:
    cleaned = "".join("_" if ch in '\\/:*?"<>|' else ch for ch in text).strip() or "智摄"
    return cleaned[:60]


# ---------- 首页与列表 ----------


@router.get("/")
def home(request: Request, db: Session = Depends(get_db)):
    counts = dict(db.execute(select(Task.status, func.count()).group_by(Task.status)).all())
    active = list(db.scalars(select(Task).where(Task.status != "result").order_by(Task.updated_at.desc()).limit(8)))
    reports = list(db.scalars(select(Task).where(Task.status == "result").order_by(Task.updated_at.desc()).limit(6)))
    return render(request, "home.html", counts=counts, total=sum(counts.values()), active=active, reports=reports,
                  next_url=next_url)


@router.get("/tasks")
def task_list(request: Request, q: str = "", type: str = "", status: str = "", tag: str = "", db: Session = Depends(get_db)):
    tasks = task_service.list_tasks(db, q, type, status, tag)
    return render(request, "tasks/list.html", tasks=tasks, tags=task_service.all_tags(db), next_url=next_url,
                  filters={"q": q, "type": type, "status": status, "tag": tag})


# ---------- 新建与编辑 ----------


def _parse_int(raw: str) -> int | None:
    raw = raw.strip()
    return int(raw) if raw.isdigit() else None


@router.get("/tasks/new")
def new_task_page(request: Request, type: str = "", db: Session = Depends(get_db)):
    task_type = type if type in TaskType._value2member_map_ else get_setting(db, "default_task_type")
    return render(
        request,
        "tasks/new.html",
        form={"title": "", "task_type": task_type, "description": "", "reference_task_id": ""},
        reference_tasks=task_service.list_reference_tasks(db),
        error=None,
    )


@router.post("/tasks/new")
def create_task(
    request: Request,
    title: str = Form(""),
    task_type: str = Form("reference"),
    description: str = Form(""),
    reference_task_id: str = Form(""),
    file: UploadFile | None = File(None),
    db: Session = Depends(get_db),
):
    ref_id = _parse_int(reference_task_id)
    form = {"title": title, "task_type": task_type, "description": description, "reference_task_id": reference_task_id}
    refs = task_service.list_reference_tasks(db)
    try:
        if file is not None and file.filename:
            package = package_service.import_upload(
                db,
                settings_of(request),
                file.file,
                file.filename,
                title=title,
                task_type=task_type,
                description=description,
                reference_task_id=ref_id,
            )
            flash(request, "任务已创建，分析包已导入")
            return redirect(f"/tasks/{package.task_id}")
        task = task_service.create_task(db, title, task_type, description, reference_task_id=ref_id)
    except PackageRejected as exc:
        return render(
            request, "tasks/new.html", status_code=exc.status_code, form=form, reference_tasks=refs, error=exc.message, issues=exc.issues
        )
    except ValueError as exc:
        return render(request, "tasks/new.html", status_code=422, form=form, reference_tasks=refs, error=str(exc), issues=[])
    flash(request, "任务已创建")
    return redirect(f"/tasks/{task.id}")


@router.get("/tasks/{task_id}/edit")
def edit_task_page(request: Request, task: Task = Depends(get_task), db: Session = Depends(get_db)):
    refs = [t for t in task_service.list_reference_tasks(db) if t.id != task.id]
    return render(request, "tasks/edit.html", task=task, reference_tasks=refs, error=None)


@router.post("/tasks/{task_id}/edit")
def edit_task(
    request: Request,
    title: str = Form(""),
    description: str = Form(""),
    tags: str = Form(""),
    reference_task_id: str = Form(""),
    task: Task = Depends(get_task),
    db: Session = Depends(get_db),
):
    refs = [t for t in task_service.list_reference_tasks(db) if t.id != task.id]
    try:
        task_service.update_task(
            db,
            task,
            title,
            description,
            tags,
            reference_task_id=_parse_int(reference_task_id),
            update_reference=(task.task_type == TaskType.IMPROVE.value),
        )
    except ValueError as exc:
        return render(request, "tasks/edit.html", status_code=422, task=task, reference_tasks=refs, error=str(exc))
    flash(request, "已保存")
    return redirect(f"/tasks/{task.id}")


@router.post("/tasks/{task_id}/delete")
def delete_task(request: Request, task: Task = Depends(get_task), db: Session = Depends(get_db)):
    title = task.title
    task_service.delete_task(db, task, settings_of(request).tasks_dir)
    flash(request, f"已删除任务“{title}”")
    return redirect("/tasks")


# ---------- 分析包 ----------


def chosen_frames(task: Task, package: Package | None = None) -> set[str]:
    """红笔圈出的帧：优先用户手动圈选，其次当前 Prompt 随附的图片，最后按默认规则挑。"""
    pkg = package or task.package
    if pkg is None:
        return set()
    if pkg.selected_frames:
        return set(prompt_service.pick_attachments(pkg.data, pkg.selected_frames))
    if task.current_prompt and task.current_prompt.package_id == pkg.id:
        return set(task.current_prompt.attachments)
    return set(prompt_service.pick_attachments(pkg.data))


def _package_context(task: Task, pkg_id: int | None = None, compare_id: int | None = None) -> dict:
    packages = task.packages
    active = next((p for p in packages if p.id == pkg_id), None) if pkg_id else task.package
    if active is None and packages:
        active = packages[-1]
    compare = None
    package_diff = []
    if active is not None and len(packages) >= 2:
        if compare_id:
            compare = next((p for p in packages if p.id == compare_id and p.id != active.id), None)
        if compare is None:
            idx = packages.index(active)
            compare = packages[idx - 1] if idx > 0 else packages[-1]
        if compare is not None and compare.id != active.id:
            package_diff = task_service.diff_packages(compare, active)
    reference_diff = []
    if active is not None and task.reference_task is not None and task.reference_task.package is not None:
        reference_diff = task_service.diff_packages(task.reference_task.package, active)
    chosen = chosen_frames(task, active)
    return {
        "package": active,
        "is_latest_package": active is task.package,
        "compare_package": compare,
        "package_diff": package_diff,
        "reference_diff": reference_diff,
        "chosen": chosen,
        "is_manual_selection": bool(active and active.selected_frames),
        "all_frames": active.data.all_keyframes() if active else [],
    }


@router.get("/tasks/{task_id}")
def package_page(request: Request, pkg: int | None = None, compare: int | None = None, task: Task = Depends(get_task)):
    ctx = _package_context(task, pkg_id=pkg, compare_id=compare)
    return render(request, "tasks/package.html", task=task, step="package", **ctx)


@router.post("/tasks/{task_id}/frames")
def select_frames(
    payload: dict = Body(...),
    task: Task = Depends(get_task),
    db: Session = Depends(get_db),
):
    pkg = task.package
    if pkg is None:
        raise HTTPException(404, "还没有分析包")
    reset = bool(payload.get("reset"))
    raw_paths = None if reset else [str(p) for p in payload.get("paths", []) if isinstance(p, str)]
    saved = package_service.save_selected_frames(db, pkg, raw_paths)
    effective = [p for p in prompt_service.pick_attachments(pkg.data, saved) if p != pkg.data.contact_sheet]
    return JSONResponse({"selected": effective, "manual": bool(saved), "count": len(effective)})


@router.post("/tasks/{task_id}/package")
def upload_package(request: Request, file: UploadFile = File(...), task: Task = Depends(get_task), db: Session = Depends(get_db)):
    try:
        package_service.import_upload(db, settings_of(request), file.file, file.filename or "package.zip", task=task)
    except PackageRejected as exc:
        ctx = _package_context(task)
        return render(
            request, "tasks/package.html", status_code=exc.status_code, task=task, step="package",
            error=exc.message, issues=exc.issues, **ctx,
        )
    flash(request, "分析包已导入")
    return redirect(f"/tasks/{task.id}")


@router.get("/tasks/{task_id}/files/{package_uuid}/{relative:path}")
def package_file(request: Request, package_uuid: str, relative: str, task: Task = Depends(get_task)):
    package = next((p for p in task.packages if p.uuid == package_uuid), None)
    path = package_service.resolve_file(settings_of(request).tasks_dir, package, relative) if package else None
    if path is None:
        raise HTTPException(404, "文件不存在")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})


@router.get("/tasks/{task_id}/package.zip")
def download_package(request: Request, task: Task = Depends(get_task)):
    package = task.package
    if package is None:
        raise HTTPException(404, "还没有分析包")
    names = ["package.json", "summary.md", *package.data.referenced_files()]
    content = package_service.bundle(settings_of(request).tasks_dir, package, names)
    return attachment(content, f"{safe_filename(task.title)}_分析包.zip", "application/zip")


# ---------- Prompt ----------


@router.get("/tasks/{task_id}/prompt")
def prompt_page(request: Request, task: Task = Depends(get_task), db: Session = Depends(get_db)):
    templates = prompt_service.list_templates(db, task.task_type)
    default = prompt_service.default_template(db, task.type) if templates else None
    all_applicable = knowledge_service.recommend_for_task(db, task, limit=20)
    auto_ids = (
        {item.id for item, _ in all_applicable[:4]}
        if get_setting(db, "knowledge_in_prompt")
        else set()
    )
    checked_ids = set(task.current_prompt.knowledge_ids) if task.current_prompt else auto_ids
    knowledge_choices = [
        {"item": item, "reasons": reasons, "checked": item.id in checked_ids}
        for item, reasons in all_applicable
    ]
    pkg = (
        next((p for p in task.packages if p.id == task.current_prompt.package_id), task.package)
        if task.current_prompt
        else task.package
    )
    frame_lookup = {kf.path: (seg, kf, slot) for seg, kf, slot in pkg.data.all_keyframes()} if pkg else {}
    return render(
        request,
        "tasks/prompt.html",
        task=task,
        step="prompt",
        templates=templates,
        default_key=default.key if default else "",
        prompt=task.current_prompt,
        knowledge_choices=knowledge_choices,
        frame_lookup=frame_lookup,
    )


@router.post("/tasks/{task_id}/prompt")
def generate_prompt(
    request: Request,
    template_key: str = Form(""),
    knowledge_selection_sent: str = Form(""),
    knowledge_ids: list[int] = Form([]),
    task: Task = Depends(get_task),
    db: Session = Depends(get_db),
):
    override_ids = knowledge_ids if knowledge_selection_sent == "1" else None
    try:
        prompt = prompt_service.generate_prompt(db, task, template_key or None, knowledge_ids=override_ids)
    except (ValueError, LookupError) as exc:
        flash(request, str(exc), "error")
        return redirect(f"/tasks/{task.id}/prompt")
    flash(request, f"已生成 Prompt 第 {prompt.version} 版")
    return redirect(f"/tasks/{task.id}/prompt")


def get_prompt(task: Task, prompt_id: int) -> Prompt:
    prompt = next((p for p in task.prompts if p.id == prompt_id), None)
    if prompt is None:
        raise HTTPException(404, "Prompt 不存在")
    return prompt


@router.post("/tasks/{task_id}/prompts/{prompt_id}/current")
def use_prompt(request: Request, prompt_id: int, task: Task = Depends(get_task), db: Session = Depends(get_db)):
    prompt = task_service.set_current_prompt(db, task, get_prompt(task, prompt_id).id)
    flash(request, f"当前使用第 {prompt.version} 版 Prompt")
    return redirect(f"/tasks/{task.id}/prompt")


@router.get("/tasks/{task_id}/prompts/{prompt_id}/prompt.md")
def download_prompt(prompt_id: int, task: Task = Depends(get_task)):
    prompt = get_prompt(task, prompt_id)
    return attachment(prompt.body, f"{safe_filename(task.title)}_prompt_v{prompt.version}.md", "text/markdown; charset=utf-8")


@router.get("/tasks/{task_id}/prompts/{prompt_id}/attachments.zip")
def download_attachments(request: Request, prompt_id: int, task: Task = Depends(get_task)):
    prompt = get_prompt(task, prompt_id)
    package = next((p for p in task.packages if p.id == prompt.package_id), task.package)
    if package is None:
        raise HTTPException(404, "分析包已不存在")
    content = package_service.bundle(settings_of(request).tasks_dir, package, prompt.attachments,
                                     extra={"prompt.md": prompt.body})
    return attachment(content, f"{safe_filename(task.title)}_素材_v{prompt.version}.zip", "application/zip")


# ---------- 回填 ----------


def _decode(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


@router.get("/tasks/{task_id}/result")
def result_page(request: Request, task: Task = Depends(get_task)):
    return render(request, "tasks/result.html", task=task, step="result", form={"raw_text": "", "source_model": "", "note": ""})


@router.post("/tasks/{task_id}/result")
def save_result(
    request: Request,
    raw_text: str = Form(""),
    source_model: str = Form(""),
    note: str = Form(""),
    file: UploadFile | None = File(None),
    task: Task = Depends(get_task),
    db: Session = Depends(get_db),
):
    form = {"raw_text": raw_text, "source_model": source_model, "note": note}
    if file is not None and file.filename:
        content = file.file.read(MAX_TEXT_UPLOAD + 1)
        if len(content) > MAX_TEXT_UPLOAD:
            return render(request, "tasks/result.html", status_code=413, task=task, step="result", form=form,
                          error="文件超过 1 MB，请只保留模型的回答")
        raw_text = _decode(content)
    try:
        result = result_service.save_result(db, task, raw_text, source_model, note)
    except ValueError as exc:
        return render(request, "tasks/result.html", status_code=422, task=task, step="result", form=form, error=str(exc))
    flash(request, f"已保存第 {result.version} 版结果")
    return redirect(f"/tasks/{task.id}/report")


# ---------- 报告 ----------


def get_result(task: Task, result_id: int) -> Result:
    result = next((r for r in task.results if r.id == result_id), None)
    if result is None:
        raise HTTPException(404, "结果不存在")
    return result


def report_header(task: Task, result: Result) -> list[str]:
    lines = []
    package = task.package
    if package is not None:
        video = package.data.video
        lines.append(f"视频：{video.file_name}（{video.resolution}，{video.duration_sec:.1f} 秒）")
    lines.append(f"结果版本：第 {result.version} 版" + (f"，来自 {result.source_model}" if result.source_model else ""))
    return lines


@router.get("/tasks/{task_id}/report")
def report_page(request: Request, v: int | None = None, task: Task = Depends(get_task)):
    result = get_result(task, v) if v else task.current_result
    report_package = task.package
    if result is not None and result.prompt_id:
        prompt = next((p for p in task.prompts if p.id == result.prompt_id), None)
        if prompt and prompt.package_id:
            matched_pkg = next((p for p in task.packages if p.id == prompt.package_id), None)
            if matched_pkg is not None:
                report_package = matched_pkg
    segments = report_package.data.segments if report_package else []
    return render(
        request,
        "tasks/report.html",
        task=task,
        step="report",
        result=result,
        report_package=report_package,
        resolve_shots=lambda item, limit=3: resolve_item_shots(item, segments, limit=limit),
        specs=SECTIONS[task.type],
        labels=FIELD_LABELS,
    )


@router.post("/tasks/{task_id}/results/{result_id}/current")
def use_result(request: Request, result_id: int, task: Task = Depends(get_task), db: Session = Depends(get_db)):
    result = task_service.set_current_result(db, task, get_result(task, result_id).id)
    flash(request, f"报告改用第 {result.version} 版结果")
    return redirect(f"/tasks/{task.id}/report")


def report_text(task: Task, result: Result) -> str:
    return export_markdown(task.title, task.type, task.tags, result.structured, report_header(task, result))


@router.get("/tasks/{task_id}/results/{result_id}/report.md")
def download_report(result_id: int, task: Task = Depends(get_task)):
    result = get_result(task, result_id)
    return attachment(report_text(task, result), f"{safe_filename(task.title)}_报告_v{result.version}.md",
                      "text/markdown; charset=utf-8")


@router.get("/tasks/{task_id}/results/{result_id}/raw.txt")
def raw_result(result_id: int, task: Task = Depends(get_task)):
    return PlainTextResponse(get_result(task, result_id).raw_text)


@router.get("/tasks/{task_id}/report/to-knowledge")
def report_to_knowledge(request: Request, task: Task = Depends(get_task)):
    result = task.current_result
    if result is None:
        return redirect(f"/tasks/{task.id}/result")
    body = report_text(task, result).split("\n", 1)[1].strip()
    form = {
        "title": f"{task.title} · 经验",
        "category": "通用",
        "tags": "、".join(task.tags),
        "body_md": body,
        "applies_to": [task.task_type],
    }
    return render(request, "knowledge/form.html", item=None, form=form, categories=CATEGORIES, task_id=task.id, error=None)
