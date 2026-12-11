"""整站备份：数据库在线快照 + 每个任务的分析包文件，打成一个 ZIP。"""

from __future__ import annotations

import sqlite3
import zipfile
from pathlib import Path

from app.config import Settings
from app.db import utcnow


def backup_name() -> str:
    return f"zhishe-backup-{utcnow().strftime('%Y%m%d-%H%M%S')}.zip"


def write_backup(settings: Settings, dest: Path) -> Path:
    snapshot = settings.tmp_dir / f"{dest.stem}.db"
    source = sqlite3.connect(settings.data_dir / "zhishe.db")
    target = sqlite3.connect(snapshot)
    try:
        source.backup(target)
    finally:
        source.close()
        target.close()
    try:
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(snapshot, "zhishe.db")
            for path in sorted(settings.tasks_dir.rglob("*")):
                if path.is_file():
                    stored = zipfile.ZIP_STORED if path.suffix.lower() in {".jpg", ".jpeg", ".png"} else zipfile.ZIP_DEFLATED
                    archive.write(path, "tasks/" + path.relative_to(settings.tasks_dir).as_posix(), compress_type=stored)
    finally:
        snapshot.unlink(missing_ok=True)
    return dest
