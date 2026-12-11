from __future__ import annotations

import hashlib
import secrets
import time
from collections import defaultdict, deque

from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import utcnow
from app.models import ApiToken, User

password_hash = PasswordHash.recommended()
TOKEN_PREFIX = "zs_"


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return password_hash.verify(password, hashed)


def ensure_admin(db: Session, username: str, password: str) -> User:
    """第一次启动时按环境变量创建唯一的账号，之后密码以页面修改为准。"""
    user = db.scalar(select(User).order_by(User.id))
    if user is None:
        user = User(username=username, password_hash=hash_password(password))
        db.add(user)
        db.commit()
    return user


def authenticate(db: Session, username: str, password: str) -> User | None:
    user = db.scalar(select(User).where(User.username == username))
    if user and verify_password(password, user.password_hash):
        return user
    return None


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_api_token(db: Session, name: str) -> tuple[ApiToken, str]:
    raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
    token = ApiToken(name=name.strip() or "本地工具", prefix=raw[:10], token_hash=_digest(raw))
    db.add(token)
    db.commit()
    return token, raw


def resolve_api_token(db: Session, raw: str) -> ApiToken | None:
    token = db.scalar(select(ApiToken).where(ApiToken.token_hash == _digest(raw), ApiToken.revoked_at.is_(None)))
    if token is not None:
        token.last_used_at = utcnow()
        db.commit()
    return token


class LoginThrottle:
    """同一来源 10 分钟内失败 8 次后暂停登录。"""

    def __init__(self, limit: int = 8, window_sec: int = 600) -> None:
        self.limit, self.window = limit, window_sec
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _recent(self, key: str) -> deque[float]:
        failures = self._failures[key]
        while failures and failures[0] < time.monotonic() - self.window:
            failures.popleft()
        return failures

    def blocked(self, key: str) -> bool:
        return len(self._recent(key)) >= self.limit

    def fail(self, key: str) -> None:
        self._recent(key).append(time.monotonic())

    def reset(self, key: str) -> None:
        self._failures.pop(key, None)

