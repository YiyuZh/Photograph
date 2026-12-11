"""把分析包直接上传到智摄服务器。服务器地址和令牌保存在用户目录。"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

import httpx

from zhishe_contract import TaskType


def config_path() -> Path:
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "zhishe" / "config.json"


@dataclass
class ServerConfig:
    server: str
    token: str


def load_config() -> ServerConfig | None:
    server, token = os.environ.get("ZHISHE_SERVER"), os.environ.get("ZHISHE_TOKEN")
    if not (server and token):
        path = config_path()
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            server, token = server or data.get("server"), token or data.get("token")
    if server and token:
        return ServerConfig(server=server.rstrip("/"), token=token)
    return None


def save_config(server: str, token: str) -> Path:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"server": server.rstrip("/"), "token": token}, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def clear_config() -> None:
    config_path().unlink(missing_ok=True)


class UploadError(Exception):
    pass


def check_connection(config: ServerConfig, client: httpx.Client | None = None) -> str:
    with client or httpx.Client(timeout=15) as http:
        response = http.get(f"{config.server}/api/me", headers={"Authorization": f"Bearer {config.token}"})
    if response.status_code == 401:
        raise UploadError("令牌无效或已撤销，请在网页“设置”里重新生成")
    response.raise_for_status()
    return response.json()["username"]


def upload_package(
    zip_path: Path,
    config: ServerConfig,
    task_type: TaskType,
    title: str | None = None,
    task_id: int | None = None,
    client: httpx.Client | None = None,
) -> dict:
    data = {"task_type": task_type.value}
    if title:
        data["title"] = title
    if task_id:
        data["task_id"] = str(task_id)
    with client or httpx.Client(timeout=httpx.Timeout(30, write=300)) as http, zip_path.open("rb") as handle:
        response = http.post(
            f"{config.server}/api/packages",
            headers={"Authorization": f"Bearer {config.token}"},
            data=data,
            files={"file": (zip_path.name, handle, "application/zip")},
        )
    if response.status_code == 401:
        raise UploadError("令牌无效或已撤销，请在网页“设置”里重新生成")
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = response.text[:200]
        if isinstance(detail, dict):
            issues = "；".join(detail.get("issues", []))
            raise UploadError(f"{detail.get('message', '上传失败')}{'：' + issues if issues else ''}")
        raise UploadError(f"上传失败（HTTP {response.status_code}）：{detail}")
    payload = response.json()
    payload["url"] = f"{config.server}{payload['path']}"
    return payload
