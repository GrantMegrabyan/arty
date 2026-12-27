import os
import shutil
import sqlite3
import tempfile
from collections.abc import Callable, Sequence
from contextlib import closing
from itertools import count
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
    (
        "CREATE TABLE events (seq INTEGER PRIMARY KEY AUTOINCREMENT, type TEXT NOT NULL,"
        " at TEXT NOT NULL,"
        " person_id INTEGER REFERENCES people (id), agent_id INTEGER REFERENCES agents (id),"
        " doc_id TEXT NOT NULL, version INTEGER, thread_id TEXT, comment_id TEXT,"
        " CHECK ((person_id IS NULL) <> (agent_id IS NULL)))",
        "INSERT INTO events"
        " (type, at, person_id, agent_id, doc_id, version, thread_id, comment_id)"
        " SELECT type, at, person_id, agent_id, doc_id, version, thread_id, comment_id FROM ("
        "SELECT 'published' AS type, created_at AS at, person_id, agent_id, doc_id,"
        " n AS version, NULL AS thread_id, NULL AS comment_id, 1 AS kind, n AS place"
        " FROM versions"
        " UNION ALL SELECT 'comment', comments.created_at, comments.person_id,"
        " comments.agent_id, doc_id, NULL, thread_id, comments.id, 2, comments.seq"
        " FROM comments JOIN threads ON threads.id = thread_id"
        " UNION ALL SELECT 'resolved', resolved_at, (SELECT min(id) FROM people), NULL, doc_id,"
        " NULL, id, NULL, 3, seq FROM threads WHERE resolved_at IS NOT NULL"
        ") ORDER BY at, kind, place",
    ),
    (
        "ALTER TABLE versions ADD COLUMN kind TEXT NOT NULL DEFAULT 'markdown'",
        "CREATE TABLE files (hash TEXT PRIMARY KEY NOT NULL, data BLOB NOT NULL,"
        " created_at TEXT NOT NULL)",
        "CREATE TABLE version_files (doc_id TEXT NOT NULL, n INTEGER NOT NULL,"
        " name TEXT NOT NULL, hash TEXT NOT NULL REFERENCES files (hash),"
        " position INTEGER NOT NULL, PRIMARY KEY (doc_id, n, name),"
        " FOREIGN KEY (doc_id, n) REFERENCES versions (doc_id, n))",
        "CREATE INDEX version_files_by_hash ON version_files (hash)",
    ),
    (
        "CREATE TABLE uploads (hash TEXT NOT NULL REFERENCES files (hash),"
        " person_id INTEGER REFERENCES people (id), agent_id INTEGER REFERENCES agents (id),"
        " created_at TEXT NOT NULL, UNIQUE (hash, person_id), UNIQUE (hash, agent_id),"
        " CHECK ((person_id IS NULL) <> (agent_id IS NULL)))",
        "ALTER TABLE docs ADD COLUMN search_bytes INTEGER NOT NULL DEFAULT 0",
        "UPDATE docs SET search_bytes = length(CAST(search AS BLOB)) WHERE EXISTS"
        " (SELECT 1 FROM versions WHERE doc_id = docs.id AND kind = 'page')",
    ),
    (
        "ALTER TABLE threads ADD COLUMN file TEXT CHECK (file IS NULL OR line IS NULL)",
        "ALTER TABLE threads ADD COLUMN file_hash TEXT"
        " CHECK ((file IS NULL) = (file_hash IS NULL))",
        "ALTER TABLE threads ADD COLUMN place TEXT CHECK (place IS NULL OR file IS NOT NULL)",
        "ALTER TABLE threads ADD COLUMN x REAL"
        " CHECK (x IS NULL OR (file IS NOT NULL AND place IS NULL AND x BETWEEN 0 AND 1))",
        "ALTER TABLE threads ADD COLUMN y REAL"
        " CHECK ((x IS NULL) = (y IS NULL) AND (y IS NULL OR y BETWEEN 0 AND 1))",
    ),
    (
        "CREATE TABLE selections (thread_id TEXT PRIMARY KEY NOT NULL REFERENCES threads (id),"
        " quote TEXT NOT NULL, text_before TEXT NOT NULL, text_after TEXT NOT NULL,"
        " start_line INTEGER NOT NULL, start_offset INTEGER NOT NULL,"
        " end_line INTEGER NOT NULL, end_offset INTEGER NOT NULL,"
        # The last version that still had the words, and where they are in it.
        " now_version INTEGER NOT NULL,"
        " now_start_line INTEGER NOT NULL, now_start_offset INTEGER NOT NULL,"
        " now_end_line INTEGER NOT NULL, now_end_offset INTEGER NOT NULL)",
    ),
)


class NewerDatabaseError(Exception):
    pass


class BadDatabaseError(Exception):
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
            raise too_new(path, current, wanted)
        if current < wanted:
            if current > 0:
                copy(path, path.with_name(f"{path.name}.before-{current}"))
            for migration in migrations[current:]:
                for statement in migration:
                    db.execute(statement)
            db.execute(f"PRAGMA user_version = {wanted}")
        db.execute("COMMIT")


def too_new(path: Path, current: int, wanted: int) -> NewerDatabaseError:
    return NewerDatabaseError(
        f"{path} has schema {current}, and this version of arty knows only"
        f" up to {wanted}. Run a newer version."
    )


def copy(path: Path, target: Path) -> None:
    unfinished = target.with_name(f"{target.name}.unfinished")
    unfinished.unlink(missing_ok=True)
    copy_through(unfinished, path, target)


def copy_checked(path: Path, target: Path, finish: Callable[[sqlite3.Connection], None]) -> None:
    file, unfinished = tempfile.mkstemp(".unfinished", f"{target.name}.", target.absolute().parent)
    os.close(file)
    copy_through(Path(unfinished), path, target, finish)


def copy_through(
    unfinished: Path,
    path: Path,
    target: Path,
    finish: Callable[[sqlite3.Connection], None] | None = None,
) -> None:
    try:
        with (
            closing(connect(path)) as source,
            closing(connect(unfinished, create=True)) as copied,
        ):
            source.backup(copied)
            if finish:
                finish(copied)
        unfinished.replace(target)
    finally:
        unfinished.unlink(missing_ok=True)


def backup(path: Path, target: Path) -> None:
    own = {file.resolve() for file in (*with_journals(path), *with_journals(path.resolve()))}
    if target.resolve() in own or (target.exists() and path.exists() and target.samefile(path)):
        raise BadDatabaseError(f"{target} is a file of the database itself. Name another file.")
    for file in with_journals(target)[1:]:
        if file.exists():
            raise BadDatabaseError(
                f"{file} belongs to an earlier {target.name}, and would damage the new one."
                " Name another file."
            )
    copy_checked(path, target, lambda copied: check(copied, path))


def restore(source: Path, path: Path) -> Path | None:
    kept = None

    def finish(copied: sqlite3.Connection) -> None:
        nonlocal kept
        check(copied, source)
        copied.execute("UPDATE meta SET epoch = lower(hex(randomblob(8)))")
        kept = keep(path)

    path.parent.mkdir(parents=True, exist_ok=True)
    copy_checked(source, path, finish)
    return kept


def check(db: sqlite3.Connection, path: Path) -> None:
    try:
        current = schema_number(db)
        if current > len(MIGRATIONS):
            raise too_new(path, current, len(MIGRATIONS))
        if (
            current < 1
            or schema(db) != schema_after(MIGRATIONS[:current])
            or db.execute("SELECT epoch FROM meta").fetchone() is None
        ):
            raise BadDatabaseError(f"{path} is not a database of arty.")
        sound = db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        if not sound or db.execute("PRAGMA foreign_key_check").fetchone():
            raise BadDatabaseError(f"{path} is damaged.")
    except sqlite3.DatabaseError as error:
        raise BadDatabaseError(f"{path} is damaged or not a database of arty: {error}.") from error


def schema(db: sqlite3.Connection) -> set[tuple[str, str, str]]:
    sql = "SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite!_%' ESCAPE '!'"
    return set(db.execute(sql))


def schema_after(migrations: Sequence[Migration]) -> set[tuple[str, str, str]]:
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
        for migration in migrations:
            for statement in migration:
                db.execute(statement)
        return schema(db)


def keep(path: Path) -> Path | None:
    if path.exists():
        roll_back_unfinished_writes(path)
    names = (path.with_name(f"{path.name}.before-restore-{n}") for n in count(1))
    kept = next(name for name in names if not any(file.exists() for file in with_journals(name)))
    if path.exists():
        with path.open("rb") as current, kept.open("xb") as saved:
            shutil.copyfileobj(current, saved)
            saved.flush()
            os.fsync(saved.fileno())
    for file, saved_file in zip(with_journals(path), with_journals(kept), strict=True):
        if file != path and file.exists():
            file.replace(saved_file)
    return next((file for file in with_journals(kept) if file.exists()), None)


def with_journals(path: Path) -> list[Path]:
    return [path.with_name(path.name + suffix) for suffix in ("", "-journal", "-wal", "-shm")]


def roll_back_unfinished_writes(path: Path) -> None:
    try:
        with closing(connect(path)) as db:
            db.execute("BEGIN EXCLUSIVE")
            db.execute("COMMIT")
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError:
        pass
