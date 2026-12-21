import json
import secrets
import sqlite3
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import replace
from http import HTTPStatus
from typing import Any

from arty import events
from arty.access import Caller, Refused, by, moment, not_found
from arty.carry import Place, carry, find_edits, first_place, shorten
from arty.render import Block, Budget, TooSlow, blocks

MAX_COMMENT = 20 * 1024
MAX_REQUEST_ID = 64
SECONDS_TO_FOLLOW = 10.0
SUMMARY = (
    "threads.id, resolved_at IS NOT NULL, threads.version, line, quote, now_line, now_text,"
    " now_key = quote_key"
)


def start(
    db: sqlite3.Connection,
    doc_id: str,
    version: int,
    line: int | None,
    body: str,
    request_id: str,
    author: Caller,
) -> tuple[int, dict[str, Any]]:
    while True:
        latest, written, newest = find_texts(db, doc_id, version)
        block = now = None
        if line is not None:
            old = blocks(written)
            block = next((block for block in old if block.line <= line <= block.end), None)
            if block is None:
                raise Refused(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    "invalid",
                    f"Line {line} of version {version} is in no block of text.",
                )
            now = follow(db, doc_id, version, latest, old, block)
        with db:
            db.execute("BEGIN IMMEDIATE")
            if find_texts(db, doc_id, version) != (latest, written, newest):
                continue
            earlier = find_repeat(db, body, request_id, author)
            place = (doc_id, version, block.line if block else None)
            if earlier:
                if earlier[1] or place != find_place(db, earlier[0]):
                    raise used_before()
                return latest, load(db, "id = ?", earlier[0])[0]
            thread_id = secrets.token_hex(8)
            db.execute(
                "INSERT INTO threads (id, doc_id, version, line, person_id, agent_id, created_at)"
                " VALUES (?, ?, ?, NULL, ?, ?, ?)",
                (thread_id, doc_id, version, *author.author, moment()),
            )
            if block and now:
                db.execute(
                    "UPDATE threads SET line = ?, quote = ?, now_line = ?, now_text = ?,"
                    " now_key = ?, quote_key = ?, now_copy = ? WHERE id = ?",
                    (
                        *(block.line, shorten(block.text), now.line, now.text),
                        *(now.key, now.quote_key, now.copy, thread_id),
                    ),
                )
            add_comment(db, doc_id, thread_id, body, request_id, author)
            return latest, load(db, "id = ?", thread_id)[0]


def reply(
    db: sqlite3.Connection, thread_id: str, body: str, request_id: str, author: Caller
) -> dict[str, Any]:
    with db:
        db.execute("BEGIN IMMEDIATE")
        place = find_place(db, thread_id)
        if not place:
            raise not_found("thread")
        earlier = find_repeat(db, body, request_id, author)
        if earlier and earlier != (thread_id, True):
            raise used_before()
        if not earlier:
            add_comment(db, place[0], thread_id, body, request_id, author)
            set_resolved(db, place[0], thread_id, False, author)
        return load(db, "id = ?", thread_id)[0]


def resolve(
    db: sqlite3.Connection, thread_id: str, resolved: bool, author: Caller
) -> dict[str, Any]:
    with db:
        db.execute("BEGIN IMMEDIATE")
        place = find_place(db, thread_id)
        if not place:
            raise not_found("thread")
        set_resolved(db, place[0], thread_id, resolved, author)
        return load(db, "id = ?", thread_id)[0]


def set_resolved(
    db: sqlite3.Connection, doc_id: str, thread_id: str, resolved: bool, author: Caller
) -> None:
    now = moment()
    changed = db.execute(
        "UPDATE threads SET resolved_at = iif(?, ?, NULL)"
        " WHERE id = ? AND (resolved_at IS NOT NULL) <> ?",
        (resolved, now, thread_id, resolved),
    )
    if changed.rowcount:
        kind = "resolved" if resolved else "reopened"
        events.record(db, kind, now, author, doc_id, thread_id=thread_id)


def read(db: sqlite3.Connection, thread_id: str) -> dict[str, Any]:
    with db:
        db.execute("BEGIN")
        found = load(db, "id = ?", thread_id)
    if not found:
        raise not_found("thread")
    return found[0]


def of_doc(db: sqlite3.Connection, doc_id: str, version: int | None) -> list[dict[str, Any]]:
    if version is None:
        return load(db, "doc_id = ?", doc_id)
    return load(db, "doc_id = ? AND version = ?", doc_id, version)


def load(db: sqlite3.Connection, which: str, *values: object) -> list[dict[str, Any]]:
    comments = defaultdict(list)
    for thread_id, comment_id, body, at, *author in db.execute(
        "SELECT thread_id, comments.id, body, comments.created_at,"
        " comments.agent_id IS NULL, coalesce(people.name, agents.name) FROM comments"
        " LEFT JOIN people ON people.id = comments.person_id"
        " LEFT JOIN agents ON agents.id = comments.agent_id"
        f" WHERE thread_id IN (SELECT id FROM threads WHERE {which}) ORDER BY comments.seq",
        values,
    ):
        comments[thread_id].append({"id": comment_id, "by": by(*author), "at": at, "body": body})
    rows = db.execute(
        f"SELECT doc_id, {SUMMARY} FROM threads WHERE {which} ORDER BY seq",
        values,
    )
    return [
        {**summary(*thread), "doc": doc_id, "comments": comments[thread[0]]}
        for doc_id, *thread in rows
    ]


def summary(
    thread_id: str,
    resolved: int,
    version: int,
    line: int | None,
    quote: str | None,
    now_line: int | None,
    text: str | None,
    same: int | None,
) -> dict[str, Any]:
    return {
        "id": thread_id,
        "resolved": bool(resolved),
        "written_on": {"version": version, "line": line, "quote": quote},
        "now": {"state": state(line, now_line, same), "line": now_line, "text": text},
    }


def state(line: int | None, now_line: int | None, same: int | None) -> str:
    if line is None:
        return "document"
    if now_line is None:
        return "removed"
    return "same" if same else "changed"


def nothing_moved() -> dict[str, list[str]]:
    return {"kept": [], "changed": [], "removed": []}


def lines(db: sqlite3.Connection, doc_id: str) -> set[int]:
    sql = "SELECT now_line FROM threads WHERE doc_id = ? AND now_line IS NOT NULL"
    return {line for (line,) in db.execute(sql, (doc_id,))}


def carry_all(
    db: sqlite3.Connection,
    doc_id: str,
    old: Sequence[Block],
    new: Sequence[Block],
    edits: dict[int, int],
) -> dict[str, list[str]]:
    rows = db.execute(
        "SELECT id, now_line, now_text, now_key, quote_key, now_copy FROM threads"
        " WHERE doc_id = ? AND line IS NOT NULL ORDER BY seq",
        (doc_id,),
    ).fetchall()
    places = [Place(*place) for _, *place in rows]
    moved = nothing_moved()
    for (thread_id, *_), was, now in zip(rows, places, carry(places, old, new, edits), strict=True):
        db.execute(
            "UPDATE threads SET now_line = ?, now_text = ?, now_key = ?, now_copy = ? WHERE id = ?",
            (now.line, now.text, now.key, now.copy, thread_id),
        )
        if now.line is None:
            if was.line is not None:
                moved["removed"].append(thread_id)
        else:
            same = was.line is None or was.key == now.key
            moved["kept" if same else "changed"].append(thread_id)
    return moved


def delete_all(db: sqlite3.Connection, doc_id: str) -> None:
    db.execute(
        "DELETE FROM comments WHERE thread_id IN (SELECT id FROM threads WHERE doc_id = ?)",
        (doc_id,),
    )
    db.execute("DELETE FROM threads WHERE doc_id = ?", (doc_id,))


def find_texts(db: sqlite3.Connection, doc_id: str, version: int) -> tuple[int, str, str]:
    row = db.execute("SELECT latest FROM docs WHERE id = ?", (doc_id,)).fetchone()
    if row is None:
        raise not_found("document")
    latest: int = row[0]
    if not 1 <= version <= latest:
        raise Refused(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "invalid",
            f"There is no version {version}. The latest is {latest}.",
        )
    return latest, find_text(db, doc_id, version), find_text(db, doc_id, latest)


def find_text(db: sqlite3.Connection, doc_id: str, version: int) -> str:
    sql = "SELECT markdown FROM versions WHERE doc_id = ? AND n = ?"
    row = db.execute(sql, (doc_id, version)).fetchone()
    return str(row[0]) if row else ""


def follow(
    db: sqlite3.Connection,
    doc_id: str,
    version: int,
    latest: int,
    old: Sequence[Block],
    block: Block,
) -> Place:
    earlier = db.execute(
        "SELECT now_line, now_text, now_key, quote_key, now_copy FROM threads"
        " WHERE doc_id = ? AND version = ? AND line = ?",
        (doc_id, version, block.line),
    ).fetchone()
    if earlier:
        return Place(*earlier)
    place, n, text = first_place(block), version, find_text(db, doc_id, version)
    with Budget(SECONDS_TO_FOLLOW) as budget:
        while n < latest:
            try:
                budget.check()
            except TooSlow:
                return replace(place, line=None)
            n += 1
            markdown = find_text(db, doc_id, n)
            if markdown != text:
                new, text = blocks(markdown), markdown
                edits = find_known_edits(db, doc_id, n)
                if edits is None:
                    edits = find_edits(old, new, {place.line} if place.line else set())
                [place] = carry([place], old, new, edits)
                old = new
    return place


def find_known_edits(db: sqlite3.Connection, doc_id: str, version: int) -> dict[int, int] | None:
    sql = "SELECT edits FROM versions WHERE doc_id = ? AND n = ? AND edits IS NOT NULL"
    row = db.execute(sql, (doc_id, version)).fetchone()
    return {int(line): new for line, new in json.loads(row[0]).items()} if row else None


def find_place(db: sqlite3.Connection, thread_id: str) -> tuple[str, int, int | None] | None:
    sql = "SELECT doc_id, version, line FROM threads WHERE id = ?"
    row: tuple[str, int, int | None] | None = db.execute(sql, (thread_id,)).fetchone()
    return row


def find_repeat(
    db: sqlite3.Connection, body: str, request_id: str, author: Caller
) -> tuple[str, bool] | None:
    row = db.execute(
        "SELECT thread_id, body, EXISTS (SELECT 1 FROM comments AS earlier"
        " WHERE earlier.thread_id = comments.thread_id AND earlier.seq < comments.seq)"
        " FROM comments WHERE person_id IS ? AND agent_id IS ? AND request_id = ?",
        (*author.author, request_id),
    ).fetchone()
    if row is None:
        return None
    if row[1] != body:
        raise used_before()
    return row[0], bool(row[2])


def add_comment(
    db: sqlite3.Connection,
    doc_id: str,
    thread_id: str,
    body: str,
    request_id: str,
    author: Caller,
) -> None:
    comment_id, now = secrets.token_hex(8), moment()
    db.execute(
        "INSERT INTO comments (id, thread_id, person_id, agent_id, body, created_at, request_id)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (comment_id, thread_id, *author.author, body, now, request_id),
    )
    events.record(db, "comment", now, author, doc_id, thread_id=thread_id, comment_id=comment_id)


def used_before() -> Refused:
    return Refused(HTTPStatus.CONFLICT, "conflict", "This request_id was used for another comment.")
