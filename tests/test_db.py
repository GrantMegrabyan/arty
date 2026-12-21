import sqlite3
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

import pytest

from arty import db

NEXT: Sequence[db.Migration] = (
    *db.MIGRATIONS,
    ("CREATE TABLE notes (body TEXT NOT NULL)", "INSERT INTO notes VALUES ('new')"),
)


def query(path: Path, sql: str) -> list[tuple[object, ...]]:
    with closing(db.connect(path)) as connection:
        return connection.execute(sql).fetchall()


def schema(path: Path) -> list[tuple[object, ...]]:
    return query(path, "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name")


def number(path: Path) -> int:
    with closing(db.connect(path)) as connection:
        return db.schema_number(connection)


def names(path: Path) -> list[str]:
    return sorted(entry.name for entry in path.iterdir())


def test_new_database(tmp_path: Path) -> None:
    path = tmp_path / "new" / "arty.db"
    db.upgrade(path)
    assert number(path) == len(db.MIGRATIONS)
    [(epoch,)] = query(path, "SELECT epoch FROM meta")
    assert isinstance(epoch, str) and len(epoch) == 16
    assert names(path.parent) == ["arty.db"]


def test_every_database_has_its_own_epoch(tmp_path: Path) -> None:
    db.upgrade(tmp_path / "a.db")
    db.upgrade(tmp_path / "b.db")
    sql = "SELECT epoch FROM meta"
    assert query(tmp_path / "a.db", sql) != query(tmp_path / "b.db", sql)


def test_current_database_is_left_alone(tmp_path: Path) -> None:
    path = tmp_path / "arty.db"
    db.upgrade(path)
    before = path.read_bytes()
    db.upgrade(path)
    assert path.read_bytes() == before
    assert names(tmp_path) == ["arty.db"]


@pytest.mark.parametrize("start", range(1, len(NEXT)))
def test_upgrade_from_each_schema(tmp_path: Path, start: int) -> None:
    path, fresh = tmp_path / "arty.db", tmp_path / "fresh.db"
    db.upgrade(path, NEXT[:start])
    epoch = query(path, "SELECT epoch FROM meta")
    old_schema = schema(path)

    db.upgrade(path, NEXT)
    db.upgrade(fresh, NEXT)

    assert number(path) == len(NEXT)
    assert schema(path) == schema(fresh)
    assert query(path, "SELECT epoch FROM meta") == epoch

    copy = tmp_path / f"arty.db.before-{start}"
    assert names(tmp_path) == ["arty.db", copy.name, "fresh.db"]
    assert number(copy) == start
    assert schema(copy) == old_schema
    assert query(copy, "SELECT epoch FROM meta") == epoch


def test_going_back_to_the_copy(tmp_path: Path) -> None:
    path = tmp_path / "arty.db"
    db.upgrade(path)
    db.upgrade(path, NEXT)
    (tmp_path / f"arty.db.before-{len(db.MIGRATIONS)}").replace(path)
    db.upgrade(path)
    assert number(path) == len(db.MIGRATIONS)


def test_an_older_copy_is_replaced(tmp_path: Path) -> None:
    path, copy = tmp_path / "arty.db", tmp_path / f"arty.db.before-{len(db.MIGRATIONS)}"
    db.upgrade(path)
    copy.write_text("older")
    copy.with_name(f"{copy.name}.unfinished").write_text("cut short")
    db.upgrade(path, NEXT)
    assert number(copy) == len(db.MIGRATIONS)
    assert names(tmp_path) == ["arty.db", copy.name]


def test_failed_upgrade_changes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "arty.db"
    db.upgrade(path)
    before = schema(path), query(path, "SELECT * FROM meta")
    broken = (*NEXT, ("DROP TABLE meta", "not SQL"))
    with pytest.raises(sqlite3.OperationalError):
        db.upgrade(path, broken)
    assert number(path) == len(db.MIGRATIONS)
    assert (schema(path), query(path, "SELECT * FROM meta")) == before


def test_failed_copy_stops_the_upgrade(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(path: Path, target: Path) -> None:
        raise OSError("disk full")

    path = tmp_path / "arty.db"
    db.upgrade(path)
    monkeypatch.setattr(db, "copy", fail)
    with pytest.raises(OSError, match="disk full"):
        db.upgrade(path, NEXT)
    assert number(path) == len(db.MIGRATIONS)


def test_newer_database_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "arty.db"
    db.upgrade(path, NEXT)
    before = path.read_bytes()
    with pytest.raises(db.NewerDatabaseError, match="Run a newer version"):
        db.upgrade(path)
    assert path.read_bytes() == before
    assert names(tmp_path) == ["arty.db"]


def test_connect_does_not_create_a_database(tmp_path: Path) -> None:
    with pytest.raises(sqlite3.OperationalError):
        db.connect(tmp_path / "missing.db")
    assert names(tmp_path) == []
