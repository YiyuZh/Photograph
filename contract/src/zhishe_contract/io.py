"""读写分析包目录。"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from zhishe_contract.models import MANIFEST_NAME, AnalysisPackage


class PackageError(Exception):
    """分析包不符合契约。``issues`` 是逐条可读的问题。"""

    def __init__(self, message: str, issues: list[str] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.issues = issues or []


def _format_validation_error(exc: ValidationError) -> list[str]:
    issues = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"])
        message = error["msg"].removeprefix("Value error, ")
        issues.append(f"{location}：{message}" if location else message)
    return issues


def parse_manifest(raw: bytes | str) -> AnalysisPackage:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise PackageError("package.json 不是合法的 JSON", [str(exc)]) from exc
    if not isinstance(data, dict):
        raise PackageError("package.json 顶层必须是对象")
    version = data.get("contract_version")
    if version != AnalysisPackage.model_fields["contract_version"].default:
        raise PackageError(
            "分析包版本不受支持",
            [f"收到 {version!r}，需要 zhishe-package/2，请用新版本地工具重新生成"],
        )
    try:
        return AnalysisPackage.model_validate(data)
    except ValidationError as exc:
        raise PackageError("package.json 内容不符合契约", _format_validation_error(exc)) from exc


def load_package_dir(root: Path) -> AnalysisPackage:
    """读取并校验一个已解压的分析包目录，包括引用文件是否存在。"""
    manifest_path = root / MANIFEST_NAME
    if not manifest_path.is_file():
        raise PackageError("缺少 package.json", ["分析包根目录下没有 package.json"])
    package = parse_manifest(manifest_path.read_bytes())
    missing = [name for name in package.referenced_files() if not (root / name).is_file()]
    if missing:
        raise PackageError("分析包缺少引用的文件", [f"找不到 {name}" for name in missing])
    return package


def dump_manifest(package: AnalysisPackage) -> str:
    return package.model_dump_json(indent=2, exclude_none=False)


def write_manifest(package: AnalysisPackage, root: Path) -> Path:
    path = root / MANIFEST_NAME
    path.write_text(dump_manifest(package), encoding="utf-8")
    return path
