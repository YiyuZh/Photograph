"""设置：偏好、密码、本地工具令牌、备份与清理。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy import select
from starlette.background import BackgroundTask
from sqlalchemy.orm import Session

from zhishe_contract import TaskType

from app.db import get_db, utcnow
from app.models import ApiToken, User
from app.security import create_api_token, hash_password, verify_password
from app.services import backup as backup_service
from app.services import tasks as task_service
from app.services.settings import all_settings, update_settings
from app.web import current_user, flash, login_session, redirect, render, settings_of, verify_csrf

router = APIRouter(dependencies=[Depends(current_user), Depends(verify_csrf)])
MIN_PASSWORD = 10


def _page(request: Request, db: Session, status_code: int = 200, **extra):
    tokens = list(db.scalars(select(ApiToken).order_by(ApiToken.revoked_at.is_not(None), ApiToken.created_at.desc())))
    return render(request, "settings.html", status_code=status_code, prefs=all_settings(db), tokens=tokens,
                  server_url=str(request.base_url).rstrip("/"), **extra)


@router.get("/settings")
def settings_page(request: Request, db: Session = Depends(get_db)):
    return _page(request, db)


@router.post("/settings/preferences")
def save_preferences(
    request: Request,
    default_task_type: str = Form("reference"),
    knowledge_in_prompt: bool = Form(False),
    db: Session = Depends(get_db),
):
    update_settings(db, {"default_task_type": TaskType(default_task_type).value, "knowledge_in_prompt": knowledge_in_prompt})
    flash(request, "偏好已保存")
    return redirect("/settings")


@router.post("/settings/password")
def change_password(
    request: Request,
    current: str = Form(""),
    new: str = Form(""),
    confirm: str = Form(""),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    error = None
    if not verify_password(current, user.password_hash):
        error = "当前密码不对"
    elif len(new) < MIN_PASSWORD:
        error = f"新密码至少 {MIN_PASSWORD} 位"
    elif new != confirm:
        error = "两次输入的新密码不一致"
    if error:
        return _page(request, db, status_code=422, password_error=error)
    user.password_hash = hash_password(new)
    db.commit()
    login_session(request, user)
    flash(request, "密码已修改，其他设备需要重新登录")
    return redirect("/settings")


@router.post("/settings/tokens")
def new_token(request: Request, name: str = Form(""), db: Session = Depends(get_db)):
    token, raw = create_api_token(db, name)
    return _page(request, db, new_token=raw, new_token_name=token.name)


@router.post("/settings/tokens/{token_id}/revoke")
def revoke_token(request: Request, token_id: int, db: Session = Depends(get_db)):
    token = db.get(ApiToken, token_id)
    if token is None:
        raise HTTPException(404, "令牌不存在")
    token.revoked_at = token.revoked_at or utcnow()
    db.commit()
    flash(request, f"已撤销令牌“{token.name}”")
    return redirect("/settings")


@router.get("/settings/backup.zip")
def download_backup(request: Request):
    settings = settings_of(request)
    name = backup_service.backup_name()
    path = backup_service.write_backup(settings, settings.tmp_dir / name)
    return FileResponse(path, filename=name, media_type="application/zip",
                        background=BackgroundTask(path.unlink, missing_ok=True))


@router.post("/settings/cleanup")
def cleanup(request: Request, days: int = Form(...), db: Session = Depends(get_db)):
    if days < 1:
        flash(request, "天数至少为 1", "error")
        return redirect("/settings")
    removed = task_service.delete_older_than(db, days, settings_of(request).tasks_dir)
    flash(request, f"已删除 {removed} 个超过 {days} 天未更新的任务" if removed else f"没有超过 {days} 天未更新的任务")
    return redirect("/settings")
