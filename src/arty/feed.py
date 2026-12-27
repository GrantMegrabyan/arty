import json
import re
import sqlite3
from http import HTTPStatus
from typing import Any

from arty import threads
from arty.access import Caller, Refused, by

MAX_EVENTS = 100
MAX_BYTES = 1024 * 1024
MAX_QUOTE = 500


def valid_cursor(cursor: str) -> bool:
    return re.fullmatch(r"[0-9a-f]{16}\.[0-9]{1,18}", cursor) is not None


def read(
    db: sqlite3.Connection, after: str | None, caller: Caller, base_url: str
) -> dict[str, object]:
    with db:
        db.execute("BEGIN")
        epoch, last = db.execute(
            "SELECT epoch, coalesce((SELECT max(seq) FROM events), 0) FROM meta"
        ).fetchone()
        seen = 0
        if after == "now":
            seen = last
        elif after is not None:
            cursor_epoch, _, number = after.partition(".")
            seen = int(number)
            if cursor_epoch != epoch or seen > last:
                raise Refused(
                    HTTPStatus.GONE,
                    "gone",
                    "This cursor no longer holds. Start again without after, and skip the comments"
                    " you have handled.",
                )
        found = find(db, seen, caller, base_url)
    size, page = 0, found[:MAX_EVENTS]
    for n, event in enumerate(page):
        size += len(json.dumps(event, separators=(",", ":"))) + 1
        if n and size > MAX_BYTES:
            page = page[:n]
            break
    more = len(page) < len(found)
    return {"events": page, "next": f"{epoch}.{page[-1]['seq'] if more else last}", "more": more}


def find(db: sqlite3.Connection, seen: int, caller: Caller, base_url: str) -> list[dict[str, Any]]:
    _, agent_id = caller.author
    rows = db.execute(
        "SELECT events.seq, type, at, events.agent_id IS NULL, coalesce(people.name, agents.name),"
        " events.doc_id, title, events.version, comments.id, comments.body,"
        f" {threads.SUMMARY} FROM events"
        " LEFT JOIN people ON people.id = events.person_id"
        " LEFT JOIN agents ON agents.id = events.agent_id"
        " LEFT JOIN docs ON docs.id = events.doc_id"
        f" LEFT JOIN threads ON threads.id = events.thread_id {threads.WITH_SELECTION}"
        " LEFT JOIN comments ON comments.id = events.comment_id"
        " WHERE events.seq > ? AND (? IS NULL OR events.agent_id IS NOT ?)"
        " ORDER BY events.seq LIMIT ?",
        (seen, agent_id, agent_id, MAX_EVENTS + 1),
    )
    found = []
    for seq, kind, at, person, name, doc_id, title, version, comment_id, body, *thread in rows:
        author = by(person, name)
        event = {"seq": seq, "type": kind, "at": at, "by": author, "doc": {"id": doc_id}}
        if kind != "deleted":
            event["doc"] |= {"title": title, "url": f"{base_url}/d/{doc_id}"}
        if version is not None:
            event["version"] = version
        if comment_id is not None:
            event["comment"] = {"id": comment_id, "by": author, "at": at, "body": body}
        if thread[0] is not None:
            event["thread"] = summary = threads.summary(*thread)
            for part, text in (("written_on", "quote"), ("now", "text")):
                summary[part][text] = summary[part][text] and summary[part][text][:MAX_QUOTE]
            if selected := summary["written_on"]["selection"]:
                selected["quote"] = selected["quote"][:MAX_QUOTE]
        found.append(event)
    return found
