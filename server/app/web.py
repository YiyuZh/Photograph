"""页面层的公共部分：模板、登录校验、提示消息、上传体积限制。"""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

from fastapi import Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from markdown_it import MarkdownIt
from markupsafe import Markup
from sqlalchemy.orm import Session

from zhishe_contract import TASK_TYPE_LABELS
from zhishe_contract import describe
from zhishe_contract.describe import fmt_time

from app import __version__
from app.config import Settings
from app.db import get_db
from app.models import STATUS_LABELS, User

APP_DIR = Path(__file__).resolve().parent
_md = MarkdownIt("commonmark", {"html": False, "breaks": True}).enable("table").enable("strikethrough")


class LoginRequired(Exception):
    pass


def settings_of(request: Request) -> Settings:
    return request.app.state.settings


def session_fingerprint(user: User) -> str:
    """改密码后旧会话自动失效。"""
    return hashlib.sha256(user.password_hash.encode()).hexdigest()[:16]


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    uid = request.session.get("uid")
    user = db.get(User, uid) if uid else None
    if user is None or request.session.get("fp") != session_fingerprint(user):
        request.session.clear()
        raise LoginRequired()
    return user


def login_session(request: Request, user: User) -> None:
    request.session.clear()
    request.session.update({"uid": user.id, "fp": session_fingerprint(user)})


def flash(request: Request, message: str, kind: str = "ok") -> None:
    request.session.setdefault("flash", []).append({"kind": kind, "message": message})


def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def safe_next(target: str | None) -> str:
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return "/"


def login_redirect(request: Request) -> RedirectResponse:
    target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    return redirect("/login?next=" + quote(target, safe=""))


# ---------- 模板 ----------


def _localtime(value: datetime | None, fmt: str = "%Y-%m-%d %H:%M", zone=None) -> str:
    if value is None:
        return ""
    return value.astimezone(zone).strftime(fmt) if zone else value.strftime(fmt)


def _filesize(size: int | None) -> str:
    size = float(size or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return ""


def _asset(name: str) -> str:
    """静态文件地址带上内容摘要，改了样式就换地址，不会被浏览器缓存住。"""
    digest = hashlib.sha256((APP_DIR / "static" / name).read_bytes()).hexdigest()[:10]
    return f"/static/{name}?v={digest}"


def _markdown(text: str | None) -> Markup:
    return Markup(_md.render(text or ""))


def _context(request: Request) -> dict[str, Any]:
    messages = request.session.pop("flash", []) if "session" in request.scope else []
    return {
        "flashes": messages,
        "path": request.url.path,
        "version": __version__,
    }


templates = Jinja2Templates(directory=APP_DIR / "templates", context_processors=[_context])
templates.env.filters["markdown"] = _markdown
templates.env.filters["filesize"] = _filesize
templates.env.filters["clock"] = fmt_time
templates.env.globals["APP_NAME"] = "智摄"
templates.env.globals["asset"] = _asset
templates.env.globals["type_labels"] = {kind.value: label for kind, label in TASK_TYPE_LABELS.items()}
templates.env.globals["status_labels"] = STATUS_LABELS
for _name in ("brightness_label", "contrast_label", "saturation_label", "warmth_label", "tint_label", "describe_metrics", "video_facts", "transcript_source"):
    templates.env.globals[_name] = getattr(describe, _name)
templates.env.globals["file_url"] = lambda package, path: f"/tasks/{package.task_id}/files/{package.uuid}/{path}"
templates.env.globals["STATUS_ACTIONS"] = {
    "new": "导入分析包",
    "package": "生成 Prompt",
    "prompt": "回填结果",
    "result": "查看报告",
}


def configure_templates(settings: Settings) -> None:
    zone = settings.zone
    templates.env.filters["localtime"] = lambda value, fmt="%Y-%m-%d %H:%M": _localtime(value, fmt, zone)


def render(request: Request, name: str, status_code: int = 200, **context: Any) -> HTMLResponse:
    return templates.TemplateResponse(request, name, context, status_code=status_code)


# ---------- 中间件 ----------


class SameOriginMiddleware:
    """页面表单只接受本站发起的提交（检查 Origin / Referer），API 走令牌不受影响。"""

    UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["method"] in self.UNSAFE and not scope["path"].startswith("/api/"):
            headers = {key.decode("latin-1"): value.decode("latin-1") for key, value in scope["headers"]}
            source = headers.get("origin") or headers.get("referer")
            if source is not None and urlsplit(source).netloc != headers.get("host", ""):
                response = HTMLResponse("请求来源不一致，请回到页面重新提交。", status_code=403)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


class BodyLimitMiddleware:
    """请求体超过上限时直接拒绝，不让大文件先占满磁盘或内存。"""

    def __init__(self, app, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    def _too_large(self, scope) -> HTMLResponse | JSONResponse:
        message = f"上传内容超过 {self.max_bytes // 1024 // 1024} MB 上限"
        if scope["path"].startswith("/api/"):
            return JSONResponse({"detail": {"message": message, "issues": []}}, status_code=413)
        return HTMLResponse(f"<p>{message}。</p><p><a href=\"javascript:history.back()\">返回</a></p>", status_code=413)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return
        length = dict(scope["headers"]).get(b"content-length")
        if length is not None and length.isdigit() and int(length) > self.max_bytes:
            await self._too_large(scope)(scope, receive, send)
            return
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise HTTPException(413, detail={"message": "上传内容超过上限", "issues": []})
            return message

        await self.app(scope, limited_receive, send)
