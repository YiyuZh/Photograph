from __future__ import annotations

from functools import cached_property
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_DIR = Path(__file__).resolve().parent.parent
DEV_SECRET = "dev-only-secret-key-not-for-production"
WEAK_PASSWORDS = {"admin", "password", "change-this-password", "123456"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=SERVER_DIR / ".env", env_file_encoding="utf-8", extra="ignore", populate_by_name=True
    )

    app_env: Literal["development", "production"] = "development"
    secret_key: str = DEV_SECRET
    admin_username: str = Field("admin", validation_alias=AliasChoices("ADMIN_USERNAME", "DEFAULT_USERNAME"))
    admin_password: str = Field("admin", validation_alias=AliasChoices("ADMIN_PASSWORD", "DEFAULT_PASSWORD"))
    data_dir: Path = SERVER_DIR / "data"
    knowledge_dir: Path = SERVER_DIR / "knowledge"
    prompts_dir: Path = SERVER_DIR / "prompts"
    max_upload_mb: int = Field(100, validation_alias=AliasChoices("MAX_UPLOAD_MB", "MAX_PACKAGE_UPLOAD_MB"))
    time_zone: str = "Asia/Shanghai"

    @property
    def production(self) -> bool:
        return self.app_env == "production"

    @property
    def database_url(self) -> str:
        return f"sqlite:///{(self.data_dir / 'zhishe.db').as_posix()}"

    @property
    def tasks_dir(self) -> Path:
        return self.data_dir / "tasks"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @cached_property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.time_zone)

    def check(self) -> None:
        """生产环境拒绝使用默认密钥和弱密码启动。"""
        if not self.production:
            return
        problems = []
        if self.secret_key == DEV_SECRET or len(self.secret_key) < 32:
            problems.append("SECRET_KEY 需要设置为至少 32 位的随机字符串")
        if self.admin_password in WEAK_PASSWORDS or len(self.admin_password) < 10:
            problems.append("ADMIN_PASSWORD 需要设置为至少 10 位的强密码")
        if problems:
            raise RuntimeError("生产环境配置不完整：" + "；".join(problems))

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.tasks_dir, self.tmp_dir):
            path.mkdir(parents=True, exist_ok=True)
