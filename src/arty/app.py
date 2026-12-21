import json
import logging
import re
import sqlite3
from collections.abc import Callable, Iterable, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING

from arty import access, db
from arty.access import Caller, Refused, Who

if TYPE_CHECKING:
    from _typeshed.wsgi import StartResponse, WSGIApplication, WSGIEnvironment

log = logging.getLogger(__name__)

API = "/api/v1"
MAX_BODY = 64 * 1024


@dataclass(frozen=True)
class Call:
    db: sqlite3.Connection
    caller: Caller
    cookie: str
    path: dict[str, str]
    body: dict[str, object]
    sign_in: access.SignIn

    def text(self, name: str) -> str:
        value = self.body.get(name)
        if not isinstance(value, str):
            raise invalid(f"{name} must be a string.")
        return value


@dataclass(frozen=True)
class Answer:
    status: HTTPStatus
    body: object = None
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Route:
    method: str
    path: str
    who: Who
    handle: Callable[[Call], Answer]

    def match(self, method: str, path: str) -> dict[str, str] | None:
        pattern = API + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", self.path)
        found = re.fullmatch(pattern, path) if method == self.method else None
        return found.groupdict() if found else None


def sign_in(call: Call) -> Answer:
    cookie = call.sign_in(call.db, call.text("password"))
    return Answer(HTTPStatus.NO_CONTENT, headers=access.set_cookie(cookie))


def sign_out(call: Call) -> Answer:
    access.end_session(call.db, call.cookie)
    return Answer(HTTPStatus.NO_CONTENT, headers=access.set_cookie("", timedelta(0)))


def me(call: Call) -> Answer:
    return Answer(HTTPStatus.OK, {"kind": call.caller.kind, "name": call.caller.name})


def list_tokens(call: Call) -> Answer:
    return Answer(HTTPStatus.OK, {"tokens": access.list_tokens(call.db)})


def make_token(call: Call) -> Answer:
    agent = call.text("agent")
    if not access.valid_name(agent):
        raise invalid(
            f"agent must be 1 to {access.MAX_NAME} printable characters,"
            " with no space at either end."
        )
    return Answer(HTTPStatus.CREATED, access.make_token(call.db, agent))


def revoke_token(call: Call) -> Answer:
    token_id = call.path["id"]
    if not re.fullmatch("[0-9]{1,18}", token_id) or not access.revoke_token(call.db, int(token_id)):
        raise Refused(HTTPStatus.NOT_FOUND, "not_found", "No such token.")
    return Answer(HTTPStatus.NO_CONTENT)


ROUTES: Sequence[Route] = (
    Route("POST", "/session", Who.ANYONE, sign_in),
    Route("DELETE", "/session", Who.OWNER, sign_out),
    Route("GET", "/me", Who.BOTH, me),
    Route("GET", "/tokens", Who.OWNER, list_tokens),
    Route("POST", "/tokens", Who.OWNER, make_token),
    Route("DELETE", "/tokens/{id}", Who.OWNER, revoke_token),
)


def create_app(database: Path, base_url: str) -> "WSGIApplication":
    checker = access.SignIn()

    def app(environ: "WSGIEnvironment", start_response: "StartResponse") -> Iterable[bytes]:
        try:
            answer = respond(environ, database, base_url, checker)
        except Refused as refused:
            answer = Answer(refused.status, error(refused.code, refused.message))
        except sqlite3.Error:
            log.exception("The database cannot be used")
            answer = Answer(
                HTTPStatus.SERVICE_UNAVAILABLE,
                error("unavailable", "The database cannot be used."),
            )
        headers = {"Cache-Control": "no-store", **answer.headers}
        body = b""
        if answer.status != HTTPStatus.NO_CONTENT:
            body = json.dumps(answer.body, separators=(",", ":")).encode()
            headers |= {"Content-Type": "application/json", "Content-Length": str(len(body))}
        start_response(f"{answer.status.value} {answer.status.phrase}", list(headers.items()))
        return [body]

    return app


def respond(
    environ: "WSGIEnvironment", database: Path, base_url: str, checker: access.SignIn
) -> Answer:
    method, path = environ["REQUEST_METHOD"], environ["PATH_INFO"]
    if (method, path) == ("GET", "/health"):
        return health(database)
    for route in ROUTES:
        parts = route.match(method, path)
        if parts is None:
            continue
        with closing(db.connect(database)) as connection:
            caller = access.admit(connection, environ, route.who, base_url)
            cookie, headers = access.session_cookie(environ), {}
            if caller.kind == "person" and access.renew_session(connection, cookie):
                headers = access.set_cookie(cookie)
            body = {} if method == "GET" else read_body(environ)
            answer = route.handle(Call(connection, caller, cookie, parts, body, checker))
            return Answer(answer.status, answer.body, {**headers, **answer.headers})
    raise Refused(HTTPStatus.NOT_FOUND, "not_found", "No such page.")


def health(database: Path) -> Answer:
    with closing(db.connect(database)) as connection:
        connection.execute("SELECT epoch FROM meta").fetchone()
    return Answer(HTTPStatus.OK, {"ok": True})


def read_body(environ: "WSGIEnvironment") -> dict[str, object]:
    length = int(environ.get("CONTENT_LENGTH") or 0)
    if length == 0 and environ["REQUEST_METHOD"] == "DELETE":
        return {}
    media_type = environ.get("CONTENT_TYPE", "").partition(";")[0].strip().lower()
    if media_type != "application/json":
        raise bad_request("Send JSON, with the header Content-Type: application/json.")
    if length > MAX_BODY:
        raise Refused(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "too_large", "This is too large.")
    try:
        body = json.loads(environ["wsgi.input"].read(length))
    except (ValueError, RecursionError):
        raise bad_request("This is not JSON.") from None
    if not isinstance(body, dict):
        raise bad_request("Send a JSON object.")
    return body


def bad_request(message: str) -> Refused:
    return Refused(HTTPStatus.BAD_REQUEST, "bad_request", message)


def invalid(message: str) -> Refused:
    return Refused(HTTPStatus.UNPROCESSABLE_ENTITY, "invalid", message)


def error(code: str, message: str) -> object:
    return {"error": {"code": code, "message": message}}
