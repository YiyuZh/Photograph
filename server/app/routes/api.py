"""给本地工具用的接口：用令牌上传分析包。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from zhishe_contract import TaskType

from app import __version__
from app.db import get_db
from app.models import ApiToken, Task, User
from app.security import resolve_api_token
from app.services import packages as package_service
from app.services.packages import PackageRejected
from app.web import settings_of

router = APIRouter()


def api_token(request: Request, db: Session = Depends(get_db)) -> ApiToken:
    scheme, _, raw = request.headers.get("authorization", "").partition(" ")
    token = resolve_api_token(db, raw.strip()) if scheme.lower() == "bearer" and raw.strip() else None
    if token is None:
        raise HTTPException(401, detail={"message": "令牌无效或已撤销", "issues": []}, headers={"WWW-Authenticate": "Bearer"})
    return token


@router.get("/healthz", include_in_schema=False)
def healthz(db: Session = Depends(get_db)):
    db.scalar(select(1))
    return {"status": "ok"}


@router.get("/api/me")
def me(token: ApiToken = Depends(api_token), db: Session = Depends(get_db)):
    user = db.scalar(select(User).order_by(User.id))
    return {"username": user.username if user else "", "token": token.name, "version": __version__}


@router.post("/api/packages", status_code=201)
def upload_package(
    request: Request,
    file: UploadFile = File(...),
    task_type: str | None = Form(None),
    title: str = Form(""),
    task_id: int | None = Form(None),
    token: ApiToken = Depends(api_token),
    db: Session = Depends(get_db),
):
    task = None
    if task_id is not None:
        task = db.get(Task, task_id)
        if task is None:
            raise HTTPException(404, detail={"message": f"任务 {task_id} 不存在", "issues": []})
    if task_type is not None and task_type not in TaskType._value2member_map_:
        raise HTTPException(422, detail={"message": "任务类型只能是 reference 或 improve", "issues": []})
    try:
        package = package_service.import_upload(
            db, settings_of(request), file.file, file.filename or "package.zip", task=task, title=title, task_type=task_type
        )
    except PackageRejected as exc:
        return JSONResponse({"detail": exc.as_detail()}, status_code=exc.status_code)
    return {"task_id": package.task_id, "package_id": package.id, "path": f"/tasks/{package.task_id}",
            "notices": package.notices}
