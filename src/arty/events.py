import sqlite3

from arty.access import Caller


def record(
    db: sqlite3.Connection,
    kind: str,
    at: str,
    author: Caller,
    doc_id: str,
    *,
    version: int | None = None,
    thread_id: str | None = None,
    comment_id: str | None = None,
) -> None:
    db.execute(
        "INSERT INTO events"
        " (type, at, person_id, agent_id, doc_id, version, thread_id, comment_id)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (kind, at, *author.author, doc_id, version, thread_id, comment_id),
    )


def delete_all(db: sqlite3.Connection, doc_id: str) -> None:
    db.execute("DELETE FROM events WHERE doc_id = ? AND type <> 'deleted'", (doc_id,))
