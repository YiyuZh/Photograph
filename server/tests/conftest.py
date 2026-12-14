from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from zhishe_contract import TaskType
from zhishe_contract.samples import sample_package, write_sample_package, zip_directory

from app.config import Settings
from app.main import create_app

PASSWORD = "correct-horse-battery"
_CSRF_RE = re.compile(r'<meta name="csrf-token" content="([^"]+)"')


def extract_csrf(html: str) -> str:
    match = _CSRF_RE.search(html)
    assert match, "页面缺少 csrf-token meta 标签"
    return match.group(1)


def sync_csrf(client: TestClient, path: str = "/login") -> str:
    token = extract_csrf(client.get(path).text)
    client.headers["X-CSRF-Token"] = token
    return token


def login_client(client: TestClient, username: str = "admin", password: str = PASSWORD, next_url: str = "/"):
    token = sync_csrf(client, "/login")
    response = client.post(
        "/login",
        data={"username": username, "password": password, "next": next_url, "csrf_token": token},
        follow_redirects=False,
    )
    if response.status_code == 303:
        sync_csrf(client, "/settings")
    return response


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        app_env="development",
        admin_username="admin",
        admin_password=PASSWORD,
        secret_key="t" * 48,
        data_dir=tmp_path / "data",
        max_upload_mb=5,
    )


@pytest.fixture
def app(settings: Settings):
    return create_app(settings)


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def auth(client: TestClient) -> TestClient:
    response = login_client(client)
    assert response.status_code == 303
    return client


@pytest.fixture
def make_zip(tmp_path: Path):
    counter = iter(range(1000))

    def build(task_type: TaskType = TaskType.REFERENCE, segment_count: int = 3, mutate=None, **kwargs) -> Path:
        index = next(counter)
        root = tmp_path / f"pkg{index}"
        package = sample_package(task_type, segment_count=segment_count, **kwargs)
        if mutate:
            package = mutate(package)
        write_sample_package(root, package)
        return zip_directory(root, tmp_path / f"pkg{index}.zip")

    return build


def _upload(client: TestClient, url: str, zip_path: Path, data: dict | None = None, **kwargs):
    with zip_path.open("rb") as handle:
        return client.post(url, data=data or {}, files={"file": (zip_path.name, handle, "application/zip")}, **kwargs)


@pytest.fixture
def upload():
    return _upload


@pytest.fixture
def password() -> str:
    return PASSWORD


@pytest.fixture
def login_helper():
    return login_client


@pytest.fixture
def csrf_sync():
    return sync_csrf
