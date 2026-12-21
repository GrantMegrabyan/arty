import sqlite3
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

type Migration = Sequence[str]

MIGRATIONS: Sequence[Migration] = (
    (
        "CREATE TABLE meta (id INTEGER PRIMARY KEY CHECK (id = 1), epoch TEXT NOT NULL)",
        "INSERT INTO meta (id, epoch) VALUES (1, lower(hex(randomblob(8))))",
    ),
    (
        "CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT NOT NULL,"
        " password_hash TEXT NOT NULL)",
        "CREATE TABLE sessions (hash TEXT PRIMARY KEY NOT NULL,"
        " person_id INTEGER NOT NULL REFERENCES people (id),"
        " created_at TEXT NOT NULL, last_used_at TEXT NOT NULL)",
        "CREATE TABLE agents (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE)",
        "CREATE TABLE tokens (id INTEGER PRIMARY KEY,"
        " agent_id INTEGER NOT NULL REFERENCES agents (id), hash TEXT NOT NULL UNIQUE,"
        " created_at TEXT NOT NULL, last_used_at TEXT, revoked_at TEXT)",
    ),
)


class NewerDatabaseError(Exception):
    pass


def connect(path: Path, create: bool = False) -> sqlite3.Connection:
    mode = "rwc" if create else "rw"
    db = sqlite3.connect(f"{path.absolute().as_uri()}?mode={mode}", uri=True, isolation_level=None)
    db.execute("PRAGMA foreign_keys = ON")
    return db


def schema_number(db: sqlite3.Connection) -> int:
    return int(db.execute("PRAGMA user_version").fetchone()[0])


def upgrade(path: Path, migrations: Sequence[Migration] = MIGRATIONS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path, create=True)) as db:
        db.execute("BEGIN IMMEDIATE")
        current, wanted = schema_number(db), len(migrations)
        if current > wanted:
            raise NewerDatabaseError(
                f"{path} has schema {current}, and this version of arty knows only"
                f" up to {wanted}. Run a newer version."
            )
        if current < wanted:
            if current > 0:
                copy(path, path.with_name(f"{path.name}.before-{current}"))
            for migration in migrations[current:]:
                for statement in migration:
                    db.execute(statement)
            db.execute(f"PRAGMA user_version = {wanted}")
        db.execute("COMMIT")


def copy(path: Path, target: Path) -> None:
    unfinished = target.with_name(f"{target.name}.unfinished")
    unfinished.unlink(missing_ok=True)
    with (
        closing(connect(path)) as source,
        closing(connect(unfinished, create=True)) as copied,
    ):
        source.backup(copied)
    unfinished.replace(target)
