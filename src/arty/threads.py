import json
import re
import secrets
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import astuple, dataclass, replace
from http import HTTPStatus
from typing import Any

from arty import events
from arty.access import Caller, Refused, by, moment, not_found
from arty.carry import Place, carry, find_edits, first_place, shorten
from arty.render import Block, Budget, TooSlow, blocks, shown
from arty.selection import Comparison, Point, Span, Text, WrongSelection, check

MAX_COMMENT = 20 * 1024
MAX_REQUEST_ID = 64
SECONDS_TO_FOLLOW = 10.0
SECONDS_TO_COME_BACK = 5.0
SUMMARY = (
    "threads.id, resolved_at IS NOT NULL, threads.version, line, threads.quote, now_line, now_text,"
    " now_key = quote_key, threads.file, threads.place, threads.x, threads.y,"
    # Whether the file is still what it was, and null if the latest version has none of that name.
    " (SELECT latest_file.hash = threads.file_hash FROM version_files AS latest_file"
    " WHERE latest_file.doc_id = threads.doc_id AND latest_file.name = threads.file"
    " AND n = (SELECT latest FROM docs AS own WHERE own.id = threads.doc_id)),"
    " now_version = (SELECT latest FROM docs AS own WHERE own.id = threads.doc_id),"
    " selections.quote, text_before, text_after,"
    " start_line, start_offset, end_line, end_offset,"
    " now_start_line, now_start_offset, now_end_line, now_end_offset"
)
WITH_SELECTION = "LEFT JOIN selections ON selections.thread_id = threads.id"


@dataclass(frozen=True)
class Spot:
    """Where a comment is in a page or a picture set. A page has places, and a picture x and y."""

    file: str | None = None
    place: str | None = None
    x: float | None = None
    y: float | None = None


WHOLE = Spot()


@dataclass(frozen=True)
class Version:
    n: int
    markdown: str
    files: tuple[str, ...]


class Texts:
    """The text of versions as the page shows it. Each is read once."""

    def __init__(self) -> None:
        self.known: dict[tuple[str, tuple[str, ...]], Text] = {}

    def read(self, markdown: str, files: Iterable[str]) -> Text:
        key = markdown, tuple(files)
        if key not in self.known:
            self.known[key] = Text(shown(*key))
        return self.known[key]


def valid_place(place: str) -> bool:
    """A browser writes everything else in the address after # as %, such as %C3%A4."""
    return re.fullmatch("#[!-~]{0,199}", place) is not None


def start(
    db: sqlite3.Connection,
    doc_id: str,
    version: int,
    line: int | None,
    body: str,
    request_id: str,
    author: Caller,
    spot: Spot = WHOLE,
    selection: tuple[Span, str] | None = None,
) -> tuple[int, dict[str, Any]]:
    texts = Texts()
    while True:
        latest, written, newest = find_texts(db, doc_id, version)
        block = now = chosen = None
        if selection:
            chosen = choose(db, doc_id, version, written, texts, *selection)
            if line is None:
                line = chosen.start.line
        if line is not None:
            old = blocks(written)
            block = next((block for block in old if block.line <= line <= block.end), None)
            if block is None:
                raise Refused(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    "invalid",
                    f"Line {line} of version {version} is in no block of text.",
                )
            if chosen and block.line != chosen.start.line:
                raise wrong_selection(f"The selection does not start in the block of line {line}.")
            now = follow(db, doc_id, version, latest, old, block)
        if chosen:
            latest_place = follow_selection(db, doc_id, version, latest, chosen, texts)
        with db:
            db.execute("BEGIN IMMEDIATE")
            if find_texts(db, doc_id, version) != (latest, written, newest):
                continue
            earlier = find_repeat(db, body, request_id, author)
            place = (doc_id, version, block.line if block else None, *astuple(spot))
            if earlier:
                before = find_place(db, earlier[0]), find_selection(db, earlier[0])
                if earlier[1] or before != (place, chosen):
                    raise used_before()
                return latest, load(db, "id = ?", earlier[0])[0]
            thread_id, file_hash = secrets.token_hex(8), find_file(db, doc_id, version, spot)
            db.execute(
                "INSERT INTO threads (id, doc_id, version, line, person_id, agent_id, created_at,"
                " file, place, x, y, file_hash) VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    *(thread_id, doc_id, version, *author.author, moment()),
                    *(*astuple(spot), file_hash),
                ),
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
            if chosen:
                text = texts.read(written, names_of_files(db, doc_id, version))
                values = (
                    *(thread_id, text.quote(chosen), *text.around(chosen)),
                    *(*chosen.start, *chosen.end),
                    *(latest_place[0], *latest_place[1].start, *latest_place[1].end),
                )
                db.execute(
                    f"INSERT INTO selections VALUES ({', '.join('?' * len(values))})", values
                )
            add_comment(db, doc_id, thread_id, body, request_id, author)
            return latest, load(db, "id = ?", thread_id)[0]


def choose(
    db: sqlite3.Connection,
    doc_id: str,
    version: int,
    markdown: str,
    texts: Texts,
    span: Span,
    quote: str,
) -> Span:
    try:
        return check(texts.read(markdown, names_of_files(db, doc_id, version)), span, quote)
    except WrongSelection as error:
        raise wrong_selection(str(error)) from None


def wrong_selection(message: str) -> Refused:
    return Refused(HTTPStatus.UNPROCESSABLE_ENTITY, "invalid", message)


def names_of_files(db: sqlite3.Connection, doc_id: str, version: int) -> tuple[str, ...]:
    sql = "SELECT name FROM version_files WHERE doc_id = ? AND n = ? ORDER BY position"
    return tuple(name for (name,) in db.execute(sql, (doc_id, version)))


def find_selection(db: sqlite3.Connection, thread_id: str) -> Span | None:
    sql = (
        "SELECT start_line, start_offset, end_line, end_offset FROM selections WHERE thread_id = ?"
    )
    row = db.execute(sql, (thread_id,)).fetchone()
    return span_of(*row) if row else None


def span_of(line: int, offset: int, end_line: int, end_offset: int) -> Span:
    return Span(Point(line, offset), Point(end_line, end_offset))


def find_file(db: sqlite3.Connection, doc_id: str, version: int, spot: Spot) -> str | None:
    """The hash of the file. The thread keeps it when the files of the version are dropped."""
    if spot.file is None:
        return None
    row = db.execute(
        "SELECT hash, kind FROM version_files JOIN versions USING (doc_id, n)"
        " WHERE doc_id = ? AND n = ? AND name = ?",
        (doc_id, version, spot.file),
    ).fetchone()
    wrong = None
    if row is None:
        wrong = f"Version {version} has no file of that name."
    elif row[1] == "markdown":
        wrong = "In a Markdown document, comment on the line of the picture."
    elif spot.place is not None and not spot.file.endswith(".html"):
        wrong = "Only an HTML file has a place."
    elif spot.x is not None and row[1] != "pictures":
        wrong = "x and y are for the pictures of a picture set."
    if wrong:
        raise Refused(HTTPStatus.UNPROCESSABLE_ENTITY, "invalid", wrong)
    return str(row[0])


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
        f"SELECT doc_id, {SUMMARY} FROM threads {WITH_SELECTION} WHERE {which} ORDER BY seq",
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
    file: str | None,
    place: str | None,
    x: float | None,
    y: float | None,
    same_file: int | None,
    still_there: int | None,
    selected: str | None,
    before: str | None,
    after: str | None,
    *points: int | None,
) -> dict[str, Any]:
    now = state(line, now_line, same)
    if file is not None:
        now = "removed" if same_file is None else "same" if same_file else "changed"
    written_selection = now_selection = None
    if selected is not None:
        start, end, now_start, now_end = (
            {"line": points[i], "offset": points[i + 1]} for i in range(0, 8, 2)
        )
        written_selection = {
            **{"quote": selected, "before": before, "after": after},
            **{"start": start, "end": end},
        }
        now_selection = (
            {"state": "same", "start": now_start, "end": now_end}
            if still_there
            else {"state": "changed", "start": None, "end": None}
        )
    return {
        "id": thread_id,
        "resolved": bool(resolved),
        "written_on": {
            **{"version": version, "line": line, "quote": quote},
            **{"file": file, "place": place, "x": x, "y": y},
            "selection": written_selection,
        },
        "now": {"state": now, "line": now_line, "text": text, "selection": now_selection},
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
    sql = (
        "SELECT now_line, now_start_line, now_end_line"
        f" FROM threads {WITH_SELECTION} WHERE doc_id = ?"
    )
    return {line for row in db.execute(sql, (doc_id,)) for line in row if line is not None}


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


def has_selections(db: sqlite3.Connection, doc_id: str) -> bool:
    sql = "SELECT 1 FROM selections JOIN threads ON id = thread_id WHERE doc_id = ? LIMIT 1"
    return db.execute(sql, (doc_id,)).fetchone() is not None


def follow_selections(
    db: sqlite3.Connection, doc_id: str, new: Version, edits: dict[int, int], texts: Texts
) -> None:
    """Moves each selection to the new version, from the last version that had its words."""
    waiting = defaultdict(list)
    for thread_id, version, *place in db.execute(
        "SELECT thread_id, now_version, now_start_line, now_start_offset, now_end_line,"
        " now_end_offset FROM selections JOIN threads ON id = thread_id"
        " WHERE doc_id = ? ORDER BY now_version DESC, seq",
        (doc_id,),
    ):
        waiting[version].append((thread_id, span_of(*place)))
    with Budget(SECONDS_TO_COME_BACK) as budget:
        for version, selections in waiting.items():
            if version != new.n - 1:
                try:
                    budget.check()
                except TooSlow:
                    return
            step = compare(db, doc_id, version, new, edits, texts)
            for thread_id, span in selections:
                if found := step.follow(span):
                    db.execute(
                        "UPDATE selections SET now_version = ?, now_start_line = ?,"
                        " now_start_offset = ?, now_end_line = ?, now_end_offset = ?"
                        " WHERE thread_id = ?",
                        (new.n, *found.start, *found.end, thread_id),
                    )


def compare(
    db: sqlite3.Connection,
    doc_id: str,
    version: int,
    new: Version,
    edits: dict[int, int],
    texts: Texts,
) -> Comparison:
    """The edits are those from the version just before the new one, and hold for no other."""
    markdown = find_text(db, doc_id, version)
    old = texts.read(markdown, names_of_files(db, doc_id, version))
    known = edits if version == new.n - 1 else {}
    return Comparison(old, texts.read(new.markdown, new.files), known)


def follow_selection(
    db: sqlite3.Connection, doc_id: str, version: int, latest: int, span: Span, texts: Texts
) -> tuple[int, Span]:
    """The last version that has the selected words, and where they are in it."""
    with Budget(SECONDS_TO_FOLLOW) as budget:
        for n in range(version + 1, latest + 1):
            try:
                budget.check()
            except TooSlow:
                break
            markdown = find_text(db, doc_id, n)
            new = Version(n, markdown, names_of_files(db, doc_id, n))
            edits = find_known_edits(db, doc_id, n) or {}
            if found := compare(db, doc_id, version, new, edits, texts).follow(span):
                version, span = n, found
    return version, span


def delete_all(db: sqlite3.Connection, doc_id: str) -> None:
    db.execute(
        "DELETE FROM selections WHERE thread_id IN (SELECT id FROM threads WHERE doc_id = ?)",
        (doc_id,),
    )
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


def find_place(db: sqlite3.Connection, thread_id: str) -> tuple[Any, ...] | None:
    sql = "SELECT doc_id, version, line, file, place, x, y FROM threads WHERE id = ?"
    row: tuple[Any, ...] | None = db.execute(sql, (thread_id,)).fetchone()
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
