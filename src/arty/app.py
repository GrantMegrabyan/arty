import json
import logging
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING

from arty import db

if TYPE_CHECKING:
    from _typeshed.wsgi import StartResponse, WSGIApplication, WSGIEnvironment

log = logging.getLogger(__name__)


def create_app(database: Path) -> "WSGIApplication":
    def app(environ: "WSGIEnvironment", start_response: "StartResponse") -> Iterable[bytes]:
        match environ["REQUEST_METHOD"], environ["PATH_INFO"]:
            case "GET", "/health":
                status, answer = health(database)
            case _:
                status, answer = "404 Not Found", error("not_found", "No such page.")
        body = json.dumps(answer, separators=(",", ":")).encode()
        start_response(
            status,
            [("Content-Type", "application/json"), ("Content-Length", str(len(body)))],
        )
        return [body]

    return app


def health(database: Path) -> tuple[str, object]:
    try:
        with closing(db.connect(database)) as connection:
            connection.execute("SELECT epoch FROM meta").fetchone()
    except sqlite3.Error:
        log.exception("The database cannot be read")
        return "503 Service Unavailable", error("unavailable", "The database cannot be read.")
    return "200 OK", {"ok": True}


def error(code: str, message: str) -> object:
    return {"error": {"code": code, "message": message}}
