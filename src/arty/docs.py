import re
import sqlite3
import unicodedata
from http import HTTPStatus

from arty.access import Caller, Refused, moment

MAX_MARKDOWN = 1024 * 1024
MAX_TITLE = 200
AUTHOR = (
    " LEFT JOIN people ON people.id = versions.person_id"
    " LEFT JOIN agents ON agents.id = versions.agent_id"
)
BY = "versions.agent_id IS NULL, coalesce(people.name, agents.name)"


def valid_id(doc_id: str) -> bool:
    return re.fullmatch("[a-z0-9][a-z0-9-]{0,79}", doc_id) is not None


def valid_title(title: str) -> bool:
    return (
        len(title) <= MAX_TITLE
        and any(char.isprintable() and not char.isspace() for char in title)
        and not any(unicodedata.category(char) in ("Cc", "Cs", "Zl", "Zp") for char in title)
    )


def publish(
    db: sqlite3.Connection, doc_id: str, title: str, markdown: str, base: int, author: Caller
) -> tuple[int, bool]:
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT latest, versions.title, markdown FROM docs"
            " JOIN versions ON doc_id = id AND n = latest WHERE id = ?",
            (doc_id,),
        ).fetchone()
        latest = row[0] if row else 0
        if row and row[1:] == (title, markdown):
            return latest, False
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
        db.execute(
            "INSERT INTO versions (doc_id, n, title, markdown, person_id, agent_id, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                doc_id,
                latest + 1,
                title,
                markdown,
                author.id if author.kind == "person" else None,
                author.id if author.kind == "agent" else None,
                now,
            ),
        )
    return latest + 1, latest == 0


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
        f"SELECT docs.id, docs.title, latest, updated_at, {BY} FROM docs"
        f" JOIN versions ON doc_id = docs.id AND n = latest {AUTHOR}"
        f" WHERE {' AND '.join(wanted) or 'TRUE'}"
        " ORDER BY updated_at DESC, docs.id DESC LIMIT ?",
        (*values, limit),
    )
    return [
        {"id": doc_id, "title": title, "version": latest, "updated_at": at, "by": by(*author)}
        for doc_id, title, latest, at, *author in rows
    ]


def read(db: sqlite3.Connection, doc_id: str, version: int | None) -> dict[str, object] | None:
    row = db.execute(
        f"SELECT versions.title, n, latest, versions.created_at, markdown, {BY} FROM docs"
        f" JOIN versions ON doc_id = docs.id AND n = coalesce(?, latest) {AUTHOR}"
        " WHERE docs.id = ?",
        (version, doc_id),
    ).fetchone()
    if row is None:
        return None
    title, n, latest, at, markdown, *author = row
    return {
        "id": doc_id,
        "title": title,
        "version": n,
        "latest": latest,
        "by": by(*author),
        "at": at,
        "markdown": markdown,
    }


def list_versions(db: sqlite3.Connection, doc_id: str) -> list[dict[str, object]]:
    rows = db.execute(
        f"SELECT n, title, created_at, {BY} FROM versions {AUTHOR}"
        " WHERE doc_id = ? ORDER BY n DESC",
        (doc_id,),
    )
    return [{"n": n, "title": title, "by": by(*author), "at": at} for n, title, at, *author in rows]


def delete(db: sqlite3.Connection, doc_id: str) -> bool:
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM versions WHERE doc_id = ?", (doc_id,))
        return db.execute("DELETE FROM docs WHERE id = ?", (doc_id,)).rowcount == 1


def by(person: int, name: str) -> dict[str, object]:
    return {"kind": "person" if person else "agent", "name": name}
