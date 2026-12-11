from __future__ import annotations

import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from zhishe_contract import TaskType

from app.config import Settings
from app.main import create_app
from app.models import ApiToken, KnowledgeItem, PromptTemplate, Task
from app.services.reports import JSON_EXAMPLES, parse_result



def db_of(client: TestClient):
    return client.app.state.sessionmaker()


# ---------- 启动与登录 ----------


def test_production_refuses_default_secrets(tmp_path, password):
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        Settings(_env_file=None, app_env="production", data_dir=tmp_path).check()
    strong = Settings(
        _env_file=None, app_env="production", secret_key="s" * 40, admin_password="a-strong-password", data_dir=tmp_path
    )
    strong.check()


def test_startup_syncs_builtin_content(client):
    with db_of(client) as db:
        assert db.scalar(select(PromptTemplate).where(PromptTemplate.key == "reference_default"))
        assert db.scalar(select(PromptTemplate).where(PromptTemplate.key == "improve_default"))
        items = list(db.scalars(select(KnowledgeItem)))
        assert len(items) >= 6 and all(item.source == "repo" for item in items)


def test_pages_require_login(client):
    response = client.get("/tasks", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login?next=%2Ftasks")


def test_login_rejects_wrong_password_and_throttles(client, password):
    for _ in range(8):
        assert client.post("/login", data={"username": "admin", "password": "nope"}).status_code == 401
    blocked = client.post("/login", data={"username": "admin", "password": password})
    assert blocked.status_code == 429


def test_login_redirects_only_to_local_paths(client, password):
    response = client.post(
        "/login", data={"username": "admin", "password": password, "next": "//evil.example/x"}, follow_redirects=False
    )
    assert response.headers["location"] == "/"


def test_cross_site_post_is_rejected(auth):
    response = auth.post("/tasks/new", data={"title": "x", "task_type": "reference"}, headers={"Origin": "https://evil.example"})
    assert response.status_code == 403


def test_every_page_renders(auth, make_zip, upload):
    upload(auth, "/tasks/new", make_zip(), data={"task_type": "reference"})
    for url in ["/", "/tasks", "/tasks/new", "/tasks/1", "/tasks/1/prompt", "/tasks/1/result", "/tasks/1/report",
                "/tasks/1/edit", "/knowledge", "/knowledge/new", "/templates", "/templates/new", "/templates/1", "/settings"]:
        response = auth.get(url)
        assert response.status_code == 200, url
    assert auth.get("/tasks/999").status_code == 404
    assert "任务不存在" in auth.get("/tasks/999").text


# ---------- 分析包 ----------


def test_create_task_with_package(auth, make_zip, upload):
    response = upload(auth, "/tasks/new", make_zip(), data={"task_type": "reference"}, follow_redirects=False)
    assert response.status_code == 303
    page = auth.get(response.headers["location"])
    assert "城市夜景参考" in page.text and "镜头" in page.text
    with db_of(auth) as db:
        task = db.get(Task, 1)
        assert task.status == "package"
        assert task.package.data.rhythm.shot_count == 3
        frame = task.package.data.segments[0].primary.path
    image = auth.get(f"/tasks/1/files/{task.package.uuid}/{frame}")
    assert image.status_code == 200 and image.headers["content-type"] == "image/jpeg"
    assert auth.get(f"/tasks/1/files/{task.package.uuid}/..%2F..%2F..%2Fzhishe.db").status_code == 404


def test_package_type_mismatch_is_noted(auth, make_zip, upload):
    auth.post("/tasks/new", data={"title": "我的视频", "task_type": "improve"})
    upload(auth, "/tasks/1/package", make_zip(TaskType.REFERENCE))
    with db_of(auth) as db:
        assert any("拆解参考视频" in notice for notice in db.get(Task, 1).package.notices)


def test_rejects_bad_packages(auth, make_zip, tmp_path, upload):
    auth.post("/tasks/new", data={"title": "坏包", "task_type": "reference"})

    not_zip = tmp_path / "x.zip"
    not_zip.write_bytes(b"hello")
    response = upload(auth, "/tasks/1/package", not_zip)
    assert response.status_code == 422 and "不是有效的 ZIP" in response.text

    old = tmp_path / "old.zip"
    with zipfile.ZipFile(old, "w") as archive:
        archive.writestr("manifest.json", "{}")
    assert "没有 package.json" in upload(auth, "/tasks/1/package", old).text

    good = make_zip()
    broken = tmp_path / "broken.zip"
    with zipfile.ZipFile(good) as src, zipfile.ZipFile(broken, "w") as dst:
        for info in src.infolist():
            if info.filename != "contact_sheet.jpg":
                dst.writestr(info, src.read(info))
    response = upload(auth, "/tasks/1/package", broken)
    assert "找不到 contact_sheet.jpg" in response.text

    with zipfile.ZipFile(good) as src:
        manifest = json.loads(src.read("package.json"))
    manifest["contract_version"] = "zhishe-package/1"
    stale = tmp_path / "stale.zip"
    with zipfile.ZipFile(stale, "w") as archive:
        archive.writestr("package.json", json.dumps(manifest))
    assert "版本不受支持" in upload(auth, "/tasks/1/package", stale).text

    with db_of(auth) as db:
        assert db.get(Task, 1).packages == []


def test_upload_size_limit(auth, tmp_path, upload):
    big = tmp_path / "big.zip"
    big.write_bytes(b"0" * (8 * 1024 * 1024))
    auth.post("/tasks/new", data={"title": "大文件", "task_type": "reference"})
    assert upload(auth, "/tasks/1/package", big).status_code == 413


def test_zip_with_folder_prefix_is_accepted(auth, make_zip, tmp_path, upload):
    flat = make_zip()
    nested = tmp_path / "nested.zip"
    with zipfile.ZipFile(flat) as src, zipfile.ZipFile(nested, "w") as dst:
        for info in src.infolist():
            dst.writestr("城市夜景_分析包/" + info.filename, src.read(info))
        dst.writestr("__MACOSX/._package.json", b"junk")
    response = upload(auth, "/tasks/new", nested, data={"task_type": "reference"}, follow_redirects=False)
    assert response.status_code == 303


# ---------- Prompt ----------


def test_generate_prompt_and_attachments(auth, make_zip, upload):
    upload(auth, "/tasks/new", make_zip(segment_count=12), data={"task_type": "reference", "description": "想学夜景调色"})
    response = auth.post("/tasks/1/prompt", data={}, follow_redirects=False)
    assert response.status_code == 303
    with db_of(auth) as db:
        task = db.get(Task, 1)
        prompt = task.current_prompt
        assert task.status == "prompt"
        assert prompt.version == 1 and prompt.template_key == "reference_default"
        assert len(prompt.attachments) == 9  # 联系表 + 8 张代表帧
        assert "想学夜景调色" in prompt.body
        assert "```json" in prompt.body and "## 片段拆解" in prompt.body
        assert "{{" not in prompt.body and "\n\n\n" not in prompt.body
        prompt_id = prompt.id
    bundle = auth.get(f"/tasks/1/prompts/{prompt_id}/attachments.zip")
    names = zipfile.ZipFile(io.BytesIO(bundle.content)).namelist()
    assert "prompt.md" in names and "contact_sheet.jpg" in names and len(names) == 10
    page = auth.get("/tasks/1/prompt")
    assert "复制 Prompt" in page.text and "mark-circle" in page.text

    auth.post("/tasks/1/prompt", data={})
    with db_of(auth) as db:
        assert [p.version for p in db.get(Task, 1).prompts] == [1, 2]
    auth.post(f"/tasks/1/prompts/{prompt_id}/current")
    with db_of(auth) as db:
        assert db.get(Task, 1).current_prompt.version == 1


def test_prompt_needs_package(auth):
    auth.post("/tasks/new", data={"title": "空任务", "task_type": "improve"})
    auth.post("/tasks/1/prompt", data={})
    with db_of(auth) as db:
        assert db.get(Task, 1).prompts == []


def test_custom_template(auth, make_zip, upload):
    body = "请分析《{{ task.title }}》，共 {{ segments|length }} 段。\n{{ output_format }}"
    preview = auth.post("/templates/new", data={"action": "preview", "name": "简版", "task_type": "improve", "body": body})
    assert "请分析《示例任务" in preview.text
    bad = auth.post("/templates/new", data={"name": "坏的", "task_type": "improve", "body": "{{ nope }}"})
    assert bad.status_code == 422 and "模板渲染失败" in bad.text
    sandbox = auth.post("/templates/new", data={"name": "越权", "task_type": "improve", "body": "{{ ''.__class__.__mro__ }}"})
    assert sandbox.status_code == 422

    saved = auth.post("/templates/new", data={"name": "简版", "task_type": "improve", "body": body, "follow_ups": "- 再细一点\n"},
                      follow_redirects=False)
    assert saved.status_code == 303
    with db_of(auth) as db:
        template = db.scalar(select(PromptTemplate).where(PromptTemplate.source == "user"))
        assert template.follow_ups == ["再细一点"]
    auth.post(f"/templates/{template.id}/default")

    upload(auth, "/tasks/new", make_zip(TaskType.IMPROVE), data={"task_type": "improve"})
    auth.post("/tasks/1/prompt", data={})
    with db_of(auth) as db:
        assert db.get(Task, 1).current_prompt.body.startswith("请分析《城市夜景参考》，共 3 段。")

    builtin = auth.post("/templates/1", data={"name": "改内置", "task_type": "reference", "body": "x"}, follow_redirects=False)
    assert builtin.headers["location"] == "/templates/new?copy=1"


# ---------- 回填与报告 ----------


def _answer(task_type: TaskType) -> str:
    payload = json.dumps(JSON_EXAMPLES[task_type], ensure_ascii=False, indent=2)
    return f"## 总体判断\n这是正文。\n\n```json\n{payload}\n```"


def test_fillback_json_to_report(auth, make_zip, upload):
    upload(auth, "/tasks/new", make_zip(TaskType.IMPROVE), data={"task_type": "improve"})
    auth.post("/tasks/1/prompt", data={})
    response = auth.post("/tasks/1/result", data={"raw_text": _answer(TaskType.IMPROVE), "source_model": "ChatGPT"},
                         follow_redirects=False)
    assert response.headers["location"] == "/tasks/1/report"
    with db_of(auth) as db:
        task = db.get(Task, 1)
        result = task.current_result
        assert task.status == "result" and result.parse_method == "json"
        assert "概括这支视频的标签" in task.tags
        result_id = result.id
    report = auth.get("/tasks/1/report")
    assert "必须改" in report.text and "mark-cross" in report.text and "怎么改" in report.text
    exported = auth.get(f"/tasks/1/results/{result_id}/report.md").text
    assert exported.startswith("# 城市夜景参考") and "## 必须改" in exported and "```json" not in exported


def test_fillback_headings_and_file_upload(auth):
    auth.post("/tasks/new", data={"title": "参考片", "task_type": "reference"})
    text = "# 1. 总体结论\n很好看。\n\n**风格标签**：夜景、赛博朋克、慢门\n\n## 调色推测\n偏青橙。\n\n## 片段拆解\n- 0:00-0:03 开场"
    response = auth.post("/tasks/1/result", data={"raw_text": ""}, files={"file": ("answer.md", text.encode("gb18030"), "text/markdown")},
                         follow_redirects=False)
    assert response.status_code == 303
    with db_of(auth) as db:
        result = db.get(Task, 1).current_result
        assert result.parse_method == "headings"
        assert set(result.structured["sections"]) >= {"summary", "style_tags", "color", "segments"}
        assert {"夜景", "赛博朋克", "慢门"} <= set(db.get(Task, 1).tags)


def test_fillback_rejects_empty(auth):
    auth.post("/tasks/new", data={"title": "空", "task_type": "reference"})
    assert auth.post("/tasks/1/result", data={"raw_text": "   "}).status_code == 422


def test_parse_result_variants():
    raw = parse_result("随便聊聊，没有结构。", TaskType.REFERENCE)
    assert raw["method"] == "raw" and raw["sections"] == {}
    broken_json = '回答\n```json\n{"summary": "好", "must_fix": [{"problem": "太长",}], "editing": ["剪短"]\n```'
    repaired = parse_result(broken_json, TaskType.IMPROVE)
    assert repaired["method"] == "json" and repaired["sections"]["must_fix"][0]["problem"] == "太长"
    assert parse_result(_answer(TaskType.REFERENCE), TaskType.REFERENCE)["detected_type"] == "reference"


def test_report_to_knowledge_and_search(auth, make_zip, upload):
    upload(auth, "/tasks/new", make_zip(), data={"task_type": "reference"})
    auth.post("/tasks/1/result", data={"raw_text": _answer(TaskType.REFERENCE)})
    form = auth.get("/tasks/1/report/to-knowledge")
    assert "城市夜景参考 · 经验" in form.text
    saved = auth.post("/knowledge/new", data={"title": "夜景青橙调色", "category": "调色", "tags": "夜景、青橙",
                                              "body_md": "高光偏橙，阴影偏青。", "applies_to": ["reference"], "task_id": "1"},
                      follow_redirects=False)
    assert saved.status_code == 303
    assert "夜景青橙调色" in auth.get("/knowledge?q=青橙").text
    assert "夜景青橙调色" in auth.get("/knowledge?q=阴影偏青").text
    assert "夜景青橙调色" not in auth.get("/knowledge?q=完全无关的词").text
    assert "城市夜景参考" in auth.get("/tasks?q=城市夜景").text
    assert "城市夜景参考" in auth.get("/tasks?tag=标签1").text


def test_builtin_knowledge_is_read_only(auth):
    with db_of(auth) as db:
        item = db.scalar(select(KnowledgeItem).where(KnowledgeItem.source == "repo"))
    auth.post(f"/knowledge/{item.id}/delete")
    with db_of(auth) as db:
        assert db.get(KnowledgeItem, item.id) is not None


# ---------- API 与设置 ----------


def test_api_token_upload(auth, make_zip, upload):
    page = auth.post("/settings/tokens", data={"name": "书房电脑"})
    token = page.text.split("--token ")[1].split("<")[0].strip()
    assert token.startswith("zs_")
    api = TestClient(auth.app)
    assert api.get("/api/me").status_code == 401
    headers = {"Authorization": f"Bearer {token}"}
    assert api.get("/api/me", headers=headers).json()["username"] == "admin"

    response = upload(api, "/api/packages", make_zip(), data={"task_type": "reference", "title": "API 上传"}, headers=headers)
    assert response.status_code == 201
    assert response.json()["path"] == "/tasks/1"
    again = upload(api, "/api/packages", make_zip(), data={"task_id": "1"}, headers=headers)
    assert again.status_code == 201
    with db_of(auth) as db:
        task = db.get(Task, 1)
        assert task.title == "API 上传" and len(task.packages) == 2

    bad = upload(api, "/api/packages", make_zip(mutate=lambda p: p.model_copy(update={"contact_sheet": "missing.jpg"})),
                 headers=headers)
    assert bad.status_code == 422 and bad.json()["detail"]["issues"]
    with db_of(auth) as db:
        assert db.scalar(select(Task).where(Task.id == 2)) is None

    with db_of(auth) as db:
        token_id = db.scalar(select(ApiToken.id))
    auth.post(f"/settings/tokens/{token_id}/revoke")
    assert api.get("/api/me", headers=headers).status_code == 401


def test_change_password_logs_out_other_sessions(auth, app, password):
    other = TestClient(app)
    other.post("/login", data={"username": "admin", "password": password})
    assert other.get("/settings").status_code == 200
    weak = auth.post("/settings/password", data={"current": password, "new": "short", "confirm": "short"})
    assert weak.status_code == 422
    auth.post("/settings/password", data={"current": password, "new": "a-much-better-pass", "confirm": "a-much-better-pass"})
    assert auth.get("/settings").status_code == 200
    assert other.get("/settings", follow_redirects=False).status_code == 303


def test_backup_and_cleanup(auth, make_zip, settings, upload):
    upload(auth, "/tasks/new", make_zip(), data={"task_type": "reference"})
    backup = auth.get("/settings/backup.zip")
    names = zipfile.ZipFile(io.BytesIO(backup.content)).namelist()
    assert "zhishe.db" in names and any(name.startswith("tasks/1/packages/") for name in names)
    assert not list(settings.tmp_dir.glob("*.db"))

    auth.post("/settings/cleanup", data={"days": "30"})
    with db_of(auth) as db:
        assert db.get(Task, 1) is not None
    auth.post("/tasks/1/delete")
    with db_of(auth) as db:
        assert db.get(Task, 1) is None
    assert not (settings.tasks_dir / "1").exists()


def test_restart_keeps_data(settings, make_zip, upload, password):
    with TestClient(create_app(settings)) as first:
        first.post("/login", data={"username": "admin", "password": password})
        upload(first, "/tasks/new", make_zip(), data={"task_type": "reference"})
    with TestClient(create_app(settings)) as second:
        second.post("/login", data={"username": "admin", "password": password})
        assert "城市夜景参考" in second.get("/tasks").text
