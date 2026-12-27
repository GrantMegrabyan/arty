"""Writes the database that a release adds to tests/released, as SQL.

uv run python tests/release_data.py > tests/released/VERSION-SCHEMA.sql
"""

import sys
import tempfile
from base64 import b64decode
from collections.abc import Callable
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from conftest import PASSWORD, Api, Client, set_owner

from arty import access, db

NOW = "2026-01-31T14:30:00Z"
FIRST = """# Cache design

Reads go through the cache.

Entries expire after one hour, counted from the last write.

We use a second cache.

The size is fixed.
"""
SECOND = FIRST.replace("one hour", "one day").replace("We use a second cache.\n\n", "")
PAGE = "<!doctype html><title>Settings</title><script src=js/app.js></script><h1>Settings</h1><p>"
PICTURE = b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")

DRAWING = '<svg xmlns="http://www.w3.org/2000/svg" width="2" height="2"/>'
BIRDS = "They sing before sunrise.\n\nListen for ten minutes.\n"
LATER = "# Birds\n\nThey sing often before sunrise.\n\nListen for one hour.\n"
REPORT = "# Report\n\n![Before](before.gif)\n"


def write(agent: Api, owner: Api, upload: Callable[[bytes], object]) -> None:
    def start(doc: str, line: int | None, body: str, **spot: object) -> str:
        comment = {"version": 1, "line": line, "body": body, "request_id": body, **spot}
        return str(owner("POST", f"/docs/{doc}/threads", comment)[1]["id"])

    agent.publish("cache-design", FIRST, 0, "Cache design")
    start("cache-design", 3, "Good.")
    changed = start("cache-design", 5, "Why an hour?")
    start("cache-design", 7, "Which one?")
    start("cache-design", None, "Thank you.")
    done = start("cache-design", 9, "Done.")
    agent.publish("cache-design", SECOND, 1, "Cache design")
    answer = {"body": "It is a day now.", "request_id": "answer"}
    agent("POST", f"/threads/{changed}/comments", answer)
    owner("PATCH", f"/threads/{done}", {"resolved": True})

    for base, text in enumerate(("One", "Two")):
        files = {"index.html": PAGE + text, "js/app.js": "1", "dot.gif": upload(PICTURE)}
        page = {"title": "Settings page", "files": files, "base": base}
        assert agent("PUT", "/docs/settings-page", page)[0] in (200, 201)
        if not base:
            start("settings-page", None, "Larger, please.")
            start("settings-page", None, "Too wide.", file="index.html", place="#settings")

    files = {"before.gif": upload(PICTURE), "after.svg": DRAWING}
    pictures = {"title": "Before and after", "files": files, "base": 0}
    assert agent("PUT", "/docs/before-after", pictures)[0] == 201
    start("before-after", None, "This edge.", file="before.gif", x=0.25, y=0.5)
    start("before-after", None, "Good drawing.", file="after.svg")
    report = {"title": "Report", "markdown": REPORT, "files": files, "base": 0}
    assert agent("PUT", "/docs/report", report)[0] == 201

    agent.publish("birds", BIRDS, 0, "Birds")
    for line, at, quote in ((1, 10, "before sunrise"), (3, 11, "ten minutes")):
        start_at, end_at = ({"line": line, "offset": n} for n in (at, at + len(quote)))
        selection = {"quote": quote, "start": start_at, "end": end_at}
        start("birds", line, f"On {quote}.", selection=selection)
    agent.publish("birds", LATER, 1, "Birds")


def main() -> None:
    access.SECONDS_PER_PASSWORD = 0.0
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "arty.db"
        db.upgrade(path)
        set_owner(path, PASSWORD)
        client = Client(path)
        cookie = client.sign_in()
        token = f"Bearer {client.token(cookie)}"

        def upload(data: bytes) -> object:
            file_hash = sha256(data).hexdigest()
            media = "application/octet-stream"
            sent = client.request(
                "PUT", f"/files/{file_hash}", data, authorization=token, content_type=media
            )
            assert sent[0] == 204
            return {"sha256": file_hash}

        write(Api(client, authorization=token), Api(client, cookie=cookie), upload)
        with closing(db.connect(path)) as connection:
            for sql in (
                "DELETE FROM sessions",
                "DELETE FROM tokens",
                "UPDATE people SET password_hash = 'none'",
                *(f"UPDATE {t} SET created_at = '{NOW}'" for t in ("versions", "threads")),
                *(f"UPDATE {t} SET created_at = '{NOW}'" for t in ("comments", "files")),
                f"UPDATE docs SET created_at = '{NOW}', updated_at = '{NOW}'",
                f"UPDATE threads SET resolved_at = '{NOW}' WHERE resolved_at IS NOT NULL",
                f"UPDATE events SET at = '{NOW}'",
            ):
                connection.execute(sql)
            sys.stdout.writelines(f"{line}\n" for line in connection.iterdump())
            print(f"PRAGMA user_version={db.schema_number(connection)};")


if __name__ == "__main__":
    main()
