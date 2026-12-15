import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.services.backup_service import BackupError, create_backup

NOW = datetime(2026, 12, 15, 21, 0, tzinfo=UTC)


def _database(path: Path) -> str:
    connection = sqlite3.connect(path)
    with connection:
        connection.execute("CREATE TABLE notes (body TEXT)")
        connection.execute("INSERT INTO notes VALUES ('kept')")
    connection.close()
    return f"sqlite:///{path.as_posix()}"


def test_the_copy_is_complete_and_verified(tmp_path: Path) -> None:
    url = _database(tmp_path / "career.db")

    result = create_backup(url, str(tmp_path / "backups"), keep=8, now=NOW)

    assert result.path.name == "career-20261215-210000.db"
    assert result.size_bytes > 0 and result.removed == 0
    copy = sqlite3.connect(result.path)
    assert copy.execute("SELECT body FROM notes").fetchall() == [("kept",)]
    copy.close()


def test_retention_keeps_the_newest(tmp_path: Path) -> None:
    url = _database(tmp_path / "career.db")
    backups = tmp_path / "backups"

    removed = [
        create_backup(url, str(backups), keep=2, now=NOW + timedelta(days=day)).removed
        for day in range(4)
    ]

    assert removed == [0, 0, 1, 1]
    assert sorted(p.name for p in backups.iterdir()) == [
        "career-20261217-210000.db",
        "career-20261218-210000.db",
    ]


def test_a_corrupt_copy_is_deleted_and_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = _database(tmp_path / "career.db")
    backups = tmp_path / "backups"

    def corrupt(source_path: Path, target: Path) -> None:
        target.write_bytes(b"not a database" * 100)

    monkeypatch.setattr("app.services.backup_service._copy", corrupt)

    with pytest.raises(BackupError):
        create_backup(url, str(backups), keep=8, now=NOW)

    assert list(backups.iterdir()) == []


@pytest.mark.parametrize(
    "url", ["sqlite://", "sqlite:///:memory:", "postgresql://u@h/db", "sqlite:///missing.db"]
)
def test_only_an_existing_sqlite_file(url: str, tmp_path: Path) -> None:
    with pytest.raises(BackupError):
        create_backup(url, str(tmp_path), keep=8, now=NOW)
