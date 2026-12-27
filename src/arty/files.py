import hashlib
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from http import HTTPStatus

from arty.access import Caller, Refused, moment

INDEX = "index.html"
MAX_NAME = 200
MAX_TEXT = 1024 * 1024
MAX_FILE = 5 * 1024 * 1024
MAX_FILES = 100
MAX_VERSION = 30 * 1024 * 1024
MAX_ALL = 1024 * 1024 * 1024
ROW = 4096
ENTRY = 1024
UNUSED_LIFE = timedelta(days=1)


@dataclass(frozen=True)
class Type:
    media: str
    wanted_as: str
    text: bool = True


TYPES = {
    "html": Type("text/html; charset=utf-8", "iframe"),
    "css": Type("text/css; charset=utf-8", "style"),
    "js": Type("text/javascript; charset=utf-8", "script"),
    "json": Type("application/json; charset=utf-8", "json"),
    "svg": Type("image/svg+xml; charset=utf-8", "image"),
    "png": Type("image/png", "image", text=False),
    "jpg": Type("image/jpeg", "image", text=False),
    "webp": Type("image/webp", "image", text=False),
    "gif": Type("image/gif", "image", text=False),
    "woff2": Type("font/woff2", "font", text=False),
}
SEEN = (
    "SELECT EXISTS (SELECT 1 FROM version_files WHERE hash = ?1) OR EXISTS"
    " (SELECT 1 FROM uploads WHERE hash = ?1 AND person_id IS ?2 AND agent_id IS ?3)"
)
# What the files take in the database, with their names and the text for the search.
USED = (
    f"SELECT (SELECT coalesce(sum(length(data) + {ROW}), 0) FROM files)"
    f" + {ENTRY} * ((SELECT count(*) FROM version_files) + (SELECT count(*) FROM uploads))"
    " + (SELECT coalesce(sum(search_bytes), 0) FROM docs)"
)


def type_of(name: str) -> Type | None:
    return TYPES.get(name.rpartition(".")[2]) if "." in name else None


def is_picture(name: str) -> bool:
    kind = type_of(name)
    return kind is not None and kind.wanted_as == "image"


def valid_name(name: str) -> bool:
    return (
        len(name) <= MAX_NAME
        and set(name) <= set("abcdefghijklmnopqrstuvwxyz0123456789._-/")
        and not {"", ".", ".."} & set(name.split("/"))
        and type_of(name) is not None
    )


def valid_hash(text: object) -> bool:
    return isinstance(text, str) and len(text) == 64 and set(text) <= set("0123456789abcdef")


def matches(data: bytes, file_hash: str) -> bool:
    return digest(data) == file_hash


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def upload(db: sqlite3.Connection, file_hash: str, data: bytes, caller: Caller) -> None:
    with db:
        db.execute("BEGIN IMMEDIATE")
        remove_expired(db)
        before = used(db)
        store(db, file_hash, data)
        forget(db, [file_hash], caller)
        db.execute(
            "INSERT INTO uploads (hash, person_id, agent_id, created_at) VALUES (?, ?, ?, ?)",
            (file_hash, *caller.author, moment()),
        )
        check_room(db, before)


def store(db: sqlite3.Connection, file_hash: str, data: bytes) -> None:
    db.execute(
        "INSERT INTO files (hash, data, created_at) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
        (file_hash, data, moment()),
    )


def take(
    db: sqlite3.Connection, files: Mapping[str, bytes | str], hashes: dict[str, str], caller: Caller
) -> list[str]:
    """Stores what was sent as text, finds what was named by hash, and returns the HTML."""
    missing = [
        name
        for name, file in files.items()
        if isinstance(file, str) and not db.execute(SEEN, (file, *caller.author)).fetchone()[0]
    ]
    if missing:
        # The same answer for a file of somebody else, so that a hash tells nothing about it.
        raise Refused(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "invalid",
            "Upload the missing files first, each with PUT /files/{sha256}.",
            {"missing": missing},
        )
    for name, file in files.items():
        if isinstance(file, bytes):
            store(db, hashes[name], file)
    size = sum(
        db.execute("SELECT length(data) FROM files WHERE hash = ?", (file_hash,)).fetchone()[0]
        for file_hash in hashes.values()
    )
    if size > MAX_VERSION:
        raise Refused(
            HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "too_large", "These files are too large together."
        )
    forget(db, list(hashes.values()), caller)
    return [read_html(db, name, hashes[name]) for name in files if name.endswith(".html")]


def read_html(db: sqlite3.Connection, name: str, file_hash: str) -> str:
    [data] = db.execute("SELECT data FROM files WHERE hash = ?", (file_hash,)).fetchone()
    try:
        return bytes(data).decode()
    except UnicodeDecodeError:
        raise Refused(
            HTTPStatus.UNPROCESSABLE_ENTITY, "invalid", f"{name} must be UTF-8."
        ) from None


def used(db: sqlite3.Connection) -> int:
    return int(db.execute(USED).fetchone()[0])


def check_room(db: sqlite3.Connection, before: int) -> None:
    after = used(db)
    if after > MAX_ALL and after > before:
        raise Refused(
            HTTPStatus.INSUFFICIENT_STORAGE,
            "full",
            "There is no room for more files. The owner can drop those of old versions.",
        )


def forget(db: sqlite3.Connection, hashes: list[str], caller: Caller) -> None:
    db.executemany(
        "DELETE FROM uploads WHERE hash = ? AND person_id IS ? AND agent_id IS ?",
        [(file_hash, *caller.author) for file_hash in hashes],
    )


def sweep(db: sqlite3.Connection) -> None:
    with db:
        db.execute("BEGIN IMMEDIATE")
        remove_expired(db)


def remove_expired(db: sqlite3.Connection) -> None:
    ended = (moment(UNUSED_LIFE),)
    hashes = db.execute("SELECT hash FROM uploads WHERE created_at <= ?", ended).fetchall()
    if hashes:
        db.execute("DELETE FROM uploads WHERE created_at <= ?", ended)
        remove_unused(db, hashes)


def remove_unused(db: sqlite3.Connection, hashes: list[tuple[str]]) -> None:
    db.executemany(
        "DELETE FROM files WHERE hash = ?1"
        " AND NOT EXISTS (SELECT 1 FROM version_files WHERE hash = ?1)"
        " AND NOT EXISTS (SELECT 1 FROM uploads WHERE hash = ?1)",
        hashes,
    )
