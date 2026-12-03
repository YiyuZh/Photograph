from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys
from typing import Callable
import zipfile

from fastapi.testclient import TestClient


SERVER_DIR = Path(__file__).resolve().parents[1]
RUNTIME_DIR = SERVER_DIR / "tests_runtime"

if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

if RUNTIME_DIR.exists():
    shutil.rmtree(RUNTIME_DIR)

(RUNTIME_DIR / "storage").mkdir(parents=True, exist_ok=True)
(RUNTIME_DIR / "logs").mkdir(parents=True, exist_ok=True)

os.environ["STORAGE_ROOT"] = str((RUNTIME_DIR / "storage").resolve())
os.environ["LOGS_ROOT"] = str((RUNTIME_DIR / "logs").resolve())
os.environ["KNOWLEDGE_ROOT"] = str((SERVER_DIR / "knowledge").resolve())
os.environ["DEFAULT_PASSWORD"] = "test-password-123"
os.environ["APP_BASE_URL"] = "http://testserver"

from app.main import app  # noqa: E402


def _login(client: TestClient) -> None:
    response = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "test-password-123"},
    )
    assert response.status_code == 200
    assert response.json()["success"] is True


def _create_task(client: TestClient, *, title: str, task_type: str = "reference") -> int:
    response = client.post(
        "/api/tasks",
        json={"task_type": task_type, "title": title, "description": "用于自动化测试"},
    )
    assert response.status_code == 200
    return response.json()["data"]["id"]


def _upload_package(client: TestClient, task_id: int, zip_path: Path, filename: str | None = None):
    with zip_path.open("rb") as handle:
        return client.post(
            f"/api/tasks/{task_id}/package",
            files={"package_file": (filename or zip_path.name, handle, "application/zip")},
        )


def _build_variant_zip(
    tmp_path: Path,
    *,
    removed_paths: tuple[str, ...] = (),
    json_mutations: dict[str, Callable[[dict], dict]] | None = None,
) -> Path:
    sample_zip = SERVER_DIR / "sample_data" / "minimal_analysis_package.zip"
    extract_dir = tmp_path / "analysis_package"
    with zipfile.ZipFile(sample_zip) as archive:
        archive.extractall(extract_dir)

    for relative_path in removed_paths:
        target = extract_dir / relative_path
        if target.exists():
            target.unlink()

    for relative_path, mutate in (json_mutations or {}).items():
        target = extract_dir / relative_path
        payload = json.loads(target.read_text(encoding="utf-8"))
        updated = mutate(payload)
        target.write_text(json.dumps(updated, ensure_ascii=False, indent=2), encoding="utf-8")

    variant_name = "variant_" + "_".join(path.replace("/", "_") for path in removed_paths or ("full",))
    variant_zip = tmp_path / f"{variant_name}.zip"
    with zipfile.ZipFile(variant_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for file_path in sorted(extract_dir.rglob("*")):
            if file_path.is_file():
                archive.write(file_path, file_path.relative_to(extract_dir))
    return variant_zip


def _assert_contains_all(text: str, markers: list[str]) -> None:
    for marker in markers:
        assert marker in text


def test_full_workflow():
    sample_zip = SERVER_DIR / "sample_data" / "minimal_analysis_package.zip"
    with TestClient(app) as client:
        _login(client)
        task_id = _create_task(client, title="测试拆解任务主链路")

        package_response = _upload_package(client, task_id, sample_zip, "minimal_analysis_package.zip")
        assert package_response.status_code == 200
        package_data = package_response.json()["data"]
        assert package_data["segment_count"] == 3
        assert package_data["diagnostics"]["can_generate_prompt"] is True
        assert package_data["diagnostics"]["optional_checks"]["transcript"]["present"] is True
        assert package_data["diagnostics"]["contract_validation"]["status"] == "warning"

        prompt_response = client.post(f"/api/tasks/{task_id}/prompts")
        assert prompt_response.status_code == 200
        prompt_data = prompt_response.json()["data"]
        assert "总体风格判断" in prompt_data["prompt_text"]
        assert prompt_data["template_name"]
        first_prompt_id = prompt_data["id"]

        second_prompt_response = client.post(f"/api/tasks/{task_id}/prompts")
        assert second_prompt_response.status_code == 200
        second_prompt_id = second_prompt_response.json()["data"]["id"]
        assert second_prompt_id != first_prompt_id

        set_prompt_response = client.post(f"/api/tasks/{task_id}/prompts/{first_prompt_id}/set-current")
        assert set_prompt_response.status_code == 200
        assert set_prompt_response.json()["data"]["id"] == first_prompt_id

        result_response = client.post(
            f"/api/tasks/{task_id}/results",
            json={
                "source_model": "ChatGPT",
                "source_note": "第一版拆解结果",
                "content_text": "# 总体结论\n这是一支节奏清晰的城市感参考视频。\n\n# 风格标签\n城市夜景、人物背影、快慢结合。\n\n# 调色推测\n整体偏暖，阴影略带青色。\n\n# 剪辑结构分析\n开场快建环境，中段推进，结尾收束。\n\n# 片段拆解\n每段都围绕人物与环境关系展开。\n\n# 疑似 AI 生成片段提示\n暂无明显证据。\n\n# 仿拍方案\n先拍环境镜头，再拍人物推进，最后补特写。",
            },
        )
        assert result_response.status_code == 200
        first_result_id = result_response.json()["data"]["id"]
        assert result_response.json()["data"]["source_note"] == "第一版拆解结果"

        second_result_response = client.post(
            f"/api/tasks/{task_id}/results",
            json={
                "source_model": "DeepSeek",
                "source_note": "第二版修订",
                "content_text": "# 总体结论\n第二版结果。\n\n# 风格标签\n城市夜景。\n\n# 调色推测\n暖色。\n\n# 剪辑结构分析\n三段式。\n\n# 片段拆解\n按节奏推进。\n\n# 疑似 AI 生成片段提示\n暂无。\n\n# 仿拍方案\n控制镜头长度。",
            },
        )
        assert second_result_response.status_code == 200
        second_result_id = second_result_response.json()["data"]["id"]

        set_result_response = client.post(f"/api/tasks/{task_id}/results/{first_result_id}/set-current")
        assert set_result_response.status_code == 200
        assert set_result_response.json()["data"]["id"] == first_result_id

        report_response = client.post(f"/api/tasks/{task_id}/report")
        assert report_response.status_code == 200
        report_data = report_response.json()["data"]
        assert report_data["summary"]
        assert report_data["result_id"] == first_result_id
        assert report_data["result_source_model"] == "ChatGPT"
        assert report_data["result_source_type"] == "paste"
        first_report_id = report_data["id"]

        set_result_response_back = client.post(f"/api/tasks/{task_id}/results/{second_result_id}/set-current")
        assert set_result_response_back.status_code == 200

        second_report_response = client.post(f"/api/tasks/{task_id}/report")
        assert second_report_response.status_code == 200
        second_report_data = second_report_response.json()["data"]
        second_report_id = second_report_data["id"]
        assert second_report_id != first_report_id
        assert second_report_data["result_id"] == second_result_id
        assert second_report_data["result_source_model"] == "DeepSeek"

        set_report_response = client.post(f"/api/tasks/{task_id}/reports/{first_report_id}/set-current")
        assert set_report_response.status_code == 200
        assert set_report_response.json()["data"]["id"] == first_report_id

        history_response = client.get("/api/tasks")
        assert history_response.status_code == 200
        assert len(history_response.json()["data"]) >= 1

        knowledge_response = client.get("/api/knowledge-items")
        assert knowledge_response.status_code == 200
        assert len(knowledge_response.json()["data"]) >= 5


def test_login_page_uses_relative_stylesheet():
    with TestClient(app) as client:
        response = client.get("/login")
        assert response.status_code == 200
        assert '/static/styles.css?v=' in response.text
        assert 'http://testserver/static/styles.css' not in response.text


def test_package_without_transcript_degrades_but_prompt_still_works(tmp_path: Path):
    variant_zip = _build_variant_zip(tmp_path, removed_paths=("transcript.txt",))
    with TestClient(app) as client:
        _login(client)
        task_id = _create_task(client, title="测试缺 transcript")

        package_response = _upload_package(client, task_id, variant_zip, "missing_transcript.zip")
        assert package_response.status_code == 200
        package_data = package_response.json()["data"]
        assert package_data["diagnostics"]["optional_checks"]["transcript"]["present"] is False
        assert package_data["diagnostics"]["can_generate_prompt"] is True

        prompt_response = client.post(f"/api/tasks/{task_id}/prompts")
        assert prompt_response.status_code == 200
        assert prompt_response.json()["data"]["prompt_text"]


def test_package_without_segments_degrades_but_prompt_still_works(tmp_path: Path):
    variant_zip = _build_variant_zip(tmp_path, removed_paths=("segments.json",))
    with TestClient(app) as client:
        _login(client)
        task_id = _create_task(client, title="测试缺 segments")

        package_response = _upload_package(client, task_id, variant_zip, "missing_segments.zip")
        assert package_response.status_code == 200
        package_data = package_response.json()["data"]
        assert package_data["diagnostics"]["optional_checks"]["segments"]["present"] is False
        assert package_data["diagnostics"]["can_generate_prompt"] is True

        prompt_response = client.post(f"/api/tasks/{task_id}/prompts")
        assert prompt_response.status_code == 200
        assert prompt_response.json()["data"]["prompt_text"]


def test_invalid_contract_returns_structured_api_error(tmp_path: Path):
    variant_zip = _build_variant_zip(
        tmp_path,
        json_mutations={
            "metadata.json": lambda payload: {**payload, "segment_count": 99},
        },
    )
    with TestClient(app) as client:
        _login(client)
        task_id = _create_task(client, title="测试契约错误")

        response = _upload_package(client, task_id, variant_zip, "invalid_contract.zip")
        assert response.status_code == 422
        payload = response.json()["detail"]
        assert payload["code"] == "PACKAGE_CONTRACT_INVALID"
        assert payload["title"] == "分析包没有通过本地预处理包契约校验"
        assert any("metadata.segment_count" in issue for issue in payload["issues"])


def test_package_precheck_api_returns_summary_without_creating_task():
    sample_zip = SERVER_DIR / "sample_data" / "minimal_analysis_package.zip"
    with TestClient(app) as client:
        _login(client)
        before_count = len(client.get("/api/tasks").json()["data"])

        with sample_zip.open("rb") as handle:
            response = client.post(
                "/api/packages/precheck",
                files={"package_file": ("minimal_analysis_package.zip", handle, "application/zip")},
            )

        assert response.status_code == 200
        payload = response.json()["data"]
        assert payload["package_name"]
        assert payload["diagnostics"]["can_import"] is True
        assert payload["diagnostics"]["contract_validation"]["status"] == "warning"

        after_count = len(client.get("/api/tasks").json()["data"])
        assert after_count == before_count


def test_upload_failure_page_shows_structured_package_error(tmp_path: Path):
    variant_zip = _build_variant_zip(
        tmp_path,
        json_mutations={
            "metadata.json": lambda payload: {**payload, "segment_count": 99},
        },
    )
    with TestClient(app) as client:
        _login(client)
        task_id = _create_task(client, title="测试页面失败提示")

        with variant_zip.open("rb") as handle:
            response = client.post(
                f"/tasks/{task_id}/package",
                files={"package_file": ("invalid_contract.zip", handle, "application/zip")},
            )
        assert response.status_code == 200
        _assert_contains_all(
            response.text,
            [
                "PACKAGE_CONTRACT_INVALID",
                "分析包没有通过本地预处理包契约校验",
                "优先这样修",
                "metadata.segment_count",
            ],
        )


def test_new_task_submit_invalid_package_stays_on_form_without_creating_task(tmp_path: Path):
    variant_zip = _build_variant_zip(
        tmp_path,
        json_mutations={
            "metadata.json": lambda payload: {**payload, "segment_count": 99},
        },
    )
    with TestClient(app) as client:
        _login(client)
        before_count = len(client.get("/api/tasks").json()["data"])

        with variant_zip.open("rb") as handle:
            response = client.post(
                "/tasks/new",
                data={
                    "task_type": "reference",
                    "title": "precheck failure task",
                    "description": "keep this description",
                },
                files={"package_file": ("invalid_contract.zip", handle, "application/zip")},
            )

        assert response.status_code == 200
        _assert_contains_all(
            response.text,
            [
                "New Analysis",
                "PACKAGE_CONTRACT_INVALID",
                'value="precheck failure task"',
                "keep this description",
            ],
        )

        after_count = len(client.get("/api/tasks").json()["data"])
        assert after_count == before_count


def test_page_regression_main_workflow_pages():
    sample_zip = SERVER_DIR / "sample_data" / "minimal_analysis_package.zip"
    with TestClient(app) as client:
        login_page = client.get("/login")
        assert login_page.status_code == 200
        _assert_contains_all(login_page.text, ["auth-panel", 'name="username"', 'name="password"'])

        _login(client)
        task_id = _create_task(client, title="测试页面级回归")
        package_response = _upload_package(client, task_id, sample_zip, "minimal_analysis_package.zip")
        assert package_response.status_code == 200
        client.post(f"/api/tasks/{task_id}/prompts")
        client.post(
            f"/api/tasks/{task_id}/results",
            json={
                "source_model": "ChatGPT",
                "source_note": "页面测试样本",
                "content_text": "# 总体结论\n页面测试样本。\n\n# 风格标签\n样本。\n\n# 调色推测\n样本。\n\n# 剪辑结构分析\n样本。\n\n# 片段拆解\n样本。\n\n# 疑似 AI 生成片段提示\n样本。\n\n# 仿拍方案\n样本。",
            },
        )
        client.post(f"/api/tasks/{task_id}/report")

        new_task_page = client.get("/tasks/new")
        assert new_task_page.status_code == 200
        _assert_contains_all(
            new_task_page.text,
            ["New Analysis", 'name="package_file"', "当前契约严格检查", "task_manifest.json"],
        )

        detail_page = client.get(f"/tasks/{task_id}")
        assert detail_page.status_code == 200
        _assert_contains_all(
            detail_page.text,
            [f"Task #{task_id}", "导入诊断", "本地预处理包契约校验", "文件索引"],
        )

        prompt_page = client.get(f"/tasks/{task_id}/prompt")
        assert prompt_page.status_code == 200
        _assert_contains_all(
            prompt_page.text,
            ["Prompt Workbench", "当前系统 Prompt", "本轮生成依据", "知识库引用"],
        )

        fillback_page = client.get(f"/tasks/{task_id}/fillback")
        assert fillback_page.status_code == 200
        _assert_contains_all(
            fillback_page.text,
            ["Result Backfill", "上传结果文件", "建议回填结构", "结果历史"],
        )

        report_page = client.get(f"/tasks/{task_id}/report")
        assert report_page.status_code == 200
        _assert_contains_all(
            report_page.text,
            ["Final Report", "报告来源", "报告历史", "原始分析内容"],
        )
