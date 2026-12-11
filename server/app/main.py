"""应用入口：uvicorn --factory app.main:create_app"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.middleware.sessions import SessionMiddleware

from app import __version__
from app.config import Settings
from app.db import make_engine, make_sessionmaker
from app.migrate import upgrade_database
from app.routes import admin, api, auth, library, tasks
from app.security import LoginThrottle, ensure_admin
from app.services.knowledge import sync_repo_knowledge
from app.services.prompts import sync_repo_templates
from app.web import APP_DIR, BodyLimitMiddleware, LoginRequired, SameOriginMiddleware, configure_templates, login_redirect, render

SESSION_DAYS = 14


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    settings.check()
    settings.ensure_dirs()
    engine = make_engine(settings.database_url)
    upgrade_database(engine)
    sessionmaker = make_sessionmaker(engine)
    with sessionmaker() as db:
        ensure_admin(db, settings.admin_username, settings.admin_password)
        sync_repo_knowledge(db, settings.knowledge_dir)
        sync_repo_templates(db, settings.prompts_dir)
    configure_templates(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        engine.dispose()

    app = FastAPI(title="智摄", version=__version__, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = engine
    app.state.sessionmaker = sessionmaker
    app.state.throttle = LoginThrottle()

    app.add_middleware(SameOriginMiddleware)
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,
        session_cookie="zhishe_session",
        max_age=SESSION_DAYS * 24 * 3600,
        same_site="lax",
        https_only=settings.production,
    )
    app.add_middleware(BodyLimitMiddleware, max_bytes=(settings.max_upload_mb + 2) * 1024 * 1024)
    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    for module in (api, auth, tasks, library, admin):
        app.include_router(module.router)

    @app.exception_handler(LoginRequired)
    async def _login_required(request: Request, _exc: LoginRequired):
        return login_redirect(request)

    @app.exception_handler(HTTPException)
    async def _http_error(request: Request, exc: HTTPException):
        if request.url.path.startswith("/api/") or request.url.path == "/healthz":
            detail = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail), "issues": []}
            return JSONResponse({"detail": detail}, status_code=exc.status_code, headers=exc.headers)
        message = exc.detail if isinstance(exc.detail, str) else (exc.detail or {}).get("message", "出错了")
        return render(request, "error.html", status_code=exc.status_code, code=exc.status_code, message=message)

    @app.exception_handler(RequestValidationError)
    async def _invalid(request: Request, exc: RequestValidationError):
        issues = [f"{'.'.join(str(p) for p in error['loc'][1:])}：{error['msg']}" for error in exc.errors()]
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": {"message": "请求参数不对", "issues": issues}}, status_code=422)
        return render(request, "error.html", status_code=422, code=422, message="提交的内容不完整：" + "；".join(issues))

    return app
