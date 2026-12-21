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
    (
        "CREATE TABLE docs (id TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL,"
        " latest INTEGER NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,"
        " search TEXT NOT NULL)",
        "CREATE INDEX docs_by_update ON docs (updated_at, id)",
        "CREATE TABLE versions (doc_id TEXT NOT NULL REFERENCES docs (id), n INTEGER NOT NULL,"
        " title TEXT NOT NULL, markdown TEXT NOT NULL,"
        " person_id INTEGER REFERENCES people (id), agent_id INTEGER REFERENCES agents (id),"
        " created_at TEXT NOT NULL, PRIMARY KEY (doc_id, n),"
        " CHECK ((person_id IS NULL) <> (agent_id IS NULL)))",
    ),
    (
        "ALTER TABLE versions ADD COLUMN edits TEXT",
        "CREATE TABLE threads (seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE,"
        " doc_id TEXT NOT NULL REFERENCES docs (id),"
        " person_id INTEGER REFERENCES people (id), agent_id INTEGER REFERENCES agents (id),"
        " created_at TEXT NOT NULL, resolved_at TEXT,"
        " version INTEGER NOT NULL, line INTEGER, quote TEXT, quote_key TEXT,"
        " now_line INTEGER, now_text TEXT, now_key TEXT, now_copy INTEGER NOT NULL DEFAULT 0,"
        " FOREIGN KEY (doc_id, version) REFERENCES versions (doc_id, n),"
        " CHECK ((person_id IS NULL) <> (agent_id IS NULL)),"
        " CHECK ((line IS NULL) = (quote IS NULL) AND (line IS NULL) = (now_text IS NULL)"
        " AND (line IS NULL) = (quote_key IS NULL) AND (line IS NULL) = (now_key IS NULL)"
        " AND (now_line IS NULL OR line IS NOT NULL)))",
        "CREATE INDEX threads_by_doc ON threads (doc_id, version)",
        "CREATE TABLE comments (seq INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE,"
        " thread_id TEXT NOT NULL REFERENCES threads (id),"
        " person_id INTEGER REFERENCES people (id), agent_id INTEGER REFERENCES agents (id),"
        " body TEXT NOT NULL, created_at TEXT NOT NULL, request_id TEXT NOT NULL,"
        " UNIQUE (person_id, request_id), UNIQUE (agent_id, request_id),"
        " CHECK ((person_id IS NULL) <> (agent_id IS NULL)))",
        "CREATE INDEX comments_by_thread ON comments (thread_id)",
    ),
)


class NewerDatabaseError(Exception):
    pass


def connect(path: Path, create: bool = False) -> sqlite3.Connection:
    mode = "rwc" if create else "rw"
    db = sqlite3.connect(f"{path.absolute().as_uri()}?mode={mode}", uri=True, isolation_level=None)
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA secure_delete = ON")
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
