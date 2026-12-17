"""Verified SQLite backups with retention (task 020).

Uses SQLite's online backup API, so the copy is consistent even while the API is writing.
Each copy is checked with `PRAGMA integrity_check`; a bad copy is deleted and the backup
fails. Restore is manual (stop the API, copy a backup over the database): an automatic
restore could overwrite newer data.
"""

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy.engine import make_url

from app.core.exceptions import AppError

PREFIX = "career-"


@dataclass(frozen=True)
class BackupResult:
    path: Path
    size_bytes: int
    removed: int  # older backups deleted by retention


class BackupError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__("BACKUP_FAILED", message, 500)


def create_backup(database_url: str, backup_dir: str, keep: int, now: datetime) -> BackupResult:
    source_path = _database_path(database_url)
    target_dir = Path(backup_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{PREFIX}{now:%Y%m%d-%H%M%S}.db"
    _copy(source_path, target)
    _verify(target)
    return BackupResult(target, target.stat().st_size, _prune(target_dir, keep))


def _database_path(database_url: str) -> Path:
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise BackupError("Only a SQLite database file can be backed up.")
    path = Path(url.database)
    if not path.is_file():
        raise BackupError("The database file does not exist.")
    return path


def _copy(source_path: Path, target: Path) -> None:
    source = sqlite3.connect(source_path)
    destination = sqlite3.connect(target)
    try:
        with destination:
            source.backup(destination)
    finally:
        destination.close()
        source.close()


def _verify(target: Path) -> None:
    connection = sqlite3.connect(target)
    try:
        result = connection.execute("PRAGMA integrity_check").fetchone()
    except sqlite3.DatabaseError:  # not a database at all
        result = None
    finally:
        connection.close()
    if result is None or result[0] != "ok":
        target.unlink(missing_ok=True)
        raise BackupError("The backup copy failed its integrity check and was deleted.")


def _prune(target_dir: Path, keep: int) -> int:
    """Keep the newest `keep` backups (names sort by time)."""
    backups = sorted(target_dir.glob(f"{PREFIX}*.db"), reverse=True)
    for old in backups[keep:]:
        old.unlink()
    return max(len(backups) - keep, 0)
