from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.security import authenticate
from app.web import login_session, redirect, render, safe_next, verify_csrf

router = APIRouter()


@router.get("/login")
def login_page(request: Request, next: str = "/"):
    if request.session.get("uid"):
        return redirect(safe_next(next))
    return render(request, "login.html", next=safe_next(next), error=None, username="")


@router.post("/login", dependencies=[Depends(verify_csrf)])
def login(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    next: str = Form("/"),
    db: Session = Depends(get_db),
):
    throttle = request.app.state.throttle
    client = request.client.host if request.client else "unknown"
    if throttle.blocked(client):
        return render(request, "login.html", status_code=429, next=safe_next(next), username=username,
                      error="尝试次数太多，请 10 分钟后再试")
    user = authenticate(db, username.strip(), password)
    if user is None:
        throttle.fail(client)
        return render(request, "login.html", status_code=401, next=safe_next(next), username=username,
                      error="用户名或密码不对")
    throttle.reset(client)
    login_session(request, user)
    return redirect(safe_next(next))


@router.post("/logout", dependencies=[Depends(verify_csrf)])
def logout(request: Request):
    request.session.clear()
    return redirect("/login")
