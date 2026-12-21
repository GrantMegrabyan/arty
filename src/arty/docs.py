import json
import re
import sqlite3
import unicodedata
from http import HTTPStatus
from typing import Any

from arty import events, threads
from arty.access import Caller, Refused, by, moment
from arty.carry import find_edits
from arty.render import blocks

MAX_MARKDOWN = 1024 * 1024
MAX_TITLE = 200
AUTHOR = (
    " LEFT JOIN people ON people.id = versions.person_id"
    " LEFT JOIN agents ON agents.id = versions.agent_id"
)
BY = "versions.agent_id IS NULL, coalesce(people.name, agents.name)"
OPEN = "SELECT count(*) FROM threads WHERE threads.doc_id = docs.id AND resolved_at IS NULL"
WAITING = (
    f"{OPEN} AND (SELECT agent_id FROM comments WHERE thread_id = threads.id"
    " ORDER BY seq DESC LIMIT 1) IS NOT NULL"
)


def valid_id(doc_id: str) -> bool:
    return re.fullmatch("[a-z0-9][a-z0-9-]{0,79}", doc_id) is not None


def valid_title(title: str) -> bool:
    return (
        len(title) <= MAX_TITLE
        and has_text(title)
        and not any(unicodedata.category(char) in ("Cc", "Cs", "Zl", "Zp") for char in title)
    )


def has_text(text: str) -> bool:
    return any(char.isprintable() and not char.isspace() for char in text)


def publish(
    db: sqlite3.Connection, doc_id: str, title: str, markdown: str, base: int, author: Caller
) -> tuple[int, bool, dict[str, list[str]]]:
    known = {}
    before = find_latest(db, doc_id)
    if before and before[0] == base:
        known = {text: blocks(text) for text in (before[2], markdown)}
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = find_latest(db, doc_id)
        latest = row[0] if row else 0
        if row and row[1:] == (title, markdown):
            return latest, False, threads.nothing_moved()
        if base != latest:
            raise Refused(
                HTTPStatus.CONFLICT,
                "conflict",
                f"The latest version is {latest}, and this was made from {base}.",
                {"latest": latest},
            )
        now, search = moment(), f"{title}\n{markdown}".casefold()
        db.execute(
            "INSERT INTO docs (id, title, latest, created_at, updated_at, search)"
            " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET title = excluded.title,"
            " latest = excluded.latest, updated_at = excluded.updated_at, search = excluded.search",
            (doc_id, title, latest + 1, now, now, search),
        )
        edits, moved = {}, threads.nothing_moved()
        if row:
            old, new = (known.get(text) or blocks(text) for text in (row[2], markdown))
            edits = find_edits(old, new, threads.lines(db, doc_id))
            moved = threads.carry_all(db, doc_id, old, new, edits)
        db.execute(
            "INSERT INTO versions"
            " (doc_id, n, title, markdown, person_id, agent_id, created_at, edits)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (doc_id, latest + 1, title, markdown, *author.author, now, json.dumps(edits)),
        )
        events.record(db, "published", now, author, doc_id, version=latest + 1)
    return latest + 1, latest == 0, moved


def find_latest(db: sqlite3.Connection, doc_id: str) -> tuple[int, str, str] | None:
    row: tuple[int, str, str] | None = db.execute(
        "SELECT latest, versions.title, markdown FROM docs"
        " JOIN versions ON doc_id = id AND n = latest WHERE id = ?",
        (doc_id,),
    ).fetchone()
    return row


def find(
    db: sqlite3.Connection, query: str, before: tuple[str, str] | None, limit: int
) -> list[dict[str, object]]:
    words = query.casefold().split()
    wanted = ["instr(search, ?) > 0"] * len(words)
    values: list[object] = [*words]
    if before:
        wanted.append("(updated_at, docs.id) < (?, ?)")
        values += before
    rows = db.execute(
        f"SELECT docs.id, docs.title, latest, updated_at, ({OPEN}), ({WAITING}), {BY} FROM docs"
        f" JOIN versions ON doc_id = docs.id AND n = latest {AUTHOR}"
        f" WHERE {' AND '.join(wanted) or 'TRUE'}"
        " ORDER BY updated_at DESC, docs.id DESC LIMIT ?",
        (*values, limit),
    )
    return [
        {
            "id": doc_id,
            "title": title,
            "version": latest,
            "updated_at": at,
            "by": by(*author),
            "open": open_threads,
            "waiting_for_you": waiting,
        }
        for doc_id, title, latest, at, open_threads, waiting, *author in rows
    ]


def read(db: sqlite3.Connection, doc_id: str, version: int | None) -> dict[str, Any] | None:
    with db:
        db.execute("BEGIN")
        row = db.execute(
            f"SELECT versions.title, n, latest, versions.created_at, markdown, {BY} FROM docs"
            f" JOIN versions ON doc_id = docs.id AND n = coalesce(?, latest) {AUTHOR}"
            " WHERE docs.id = ?",
            (version, doc_id),
        ).fetchone()
        if row is None:
            return None
        title, n, latest, at, markdown, *author = row
        listed = threads.of_doc(db, doc_id, None if n == latest else n)
    return {
        "id": doc_id,
        "title": title,
        "version": n,
        "latest": latest,
        "by": by(*author),
        "at": at,
        "markdown": markdown,
        "threads": listed,
    }


def list_versions(db: sqlite3.Connection, doc_id: str) -> list[dict[str, object]]:
    rows = db.execute(
        f"SELECT n, title, created_at, {BY} FROM versions {AUTHOR}"
        " WHERE doc_id = ? ORDER BY n DESC",
        (doc_id,),
    )
    return [{"n": n, "title": title, "by": by(*author), "at": at} for n, title, at, *author in rows]


def delete(db: sqlite3.Connection, doc_id: str, author: Caller) -> bool:
    with db:
        db.execute("BEGIN IMMEDIATE")
        threads.delete_all(db, doc_id)
        db.execute("DELETE FROM versions WHERE doc_id = ?", (doc_id,))
        deleted = db.execute("DELETE FROM docs WHERE id = ?", (doc_id,)).rowcount == 1
        if deleted:
            events.delete_all(db, doc_id)
            events.record(db, "deleted", moment(), author, doc_id)
        return deleted
