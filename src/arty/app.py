import json
import logging
import re
import sqlite3
from collections.abc import Callable, Iterable, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl

from arty import access, db, docs, feed, pages, threads
from arty.access import Caller, Refused, Who
from arty.render import Limits, render

if TYPE_CHECKING:
    from _typeshed.wsgi import StartResponse, WSGIApplication, WSGIEnvironment

log = logging.getLogger(__name__)

API = "/api/v1"
MAX_BODY = 64 * 1024
MAX_JSON_BYTES_PER_BYTE = 6
MAX_DOCUMENT_BODY = MAX_JSON_BYTES_PER_BYTE * max(docs.MAX_MARKDOWN, pages.MAX_HTML) + MAX_BODY
MAX_COMMENT_BODY = MAX_JSON_BYTES_PER_BYTE * threads.MAX_COMMENT + MAX_BODY
MAX_LIST = 200
MAX_QUERY = 200
POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; "
    "frame-ancestors 'none'; frame-src {base_url}/page/"
)
SITE = Path(__file__).with_name("site")
ASSETS = {
    **{
        f"/site/fonts/{name}": (f"fonts/{name}", "font/woff2")
        for name in ("jbm-2.304-regular.woff2", "jbm-2.304-italic.woff2", "jbm-2.304-bold.woff2")
    },
    "/site/theme.js": ("theme.js", "text/javascript"),
    "/site/tools.js": ("tools.js", "text/javascript"),
    "/site/app.js": ("app.js", "text/javascript"),
    "/site/reader.js": ("reader.js", "text/javascript"),
    "/site/page.js": ("page.js", "text/javascript"),
    "/site/style.css": ("style.css", "text/css"),
}


@dataclass(frozen=True)
class Call:
    db: sqlite3.Connection
    caller: Caller
    cookie: str
    path: dict[str, str]
    body: dict[str, object]
    query: dict[str, str]
    sign_in: access.SignIn
    base_url: str
    keys: pages.Keys

    def text(self, name: str) -> str:
        value = self.body.get(name)
        if not isinstance(value, str):
            raise invalid(f"{name} must be a string.")
        return value

    def sized_text(self, name: str, most: int) -> str:
        value = self.text(name)
        sized(name, value, most)
        return value

    def files(self) -> dict[str, bytes] | None:
        if "files" not in self.body:
            return None
        if "markdown" in self.body:
            raise invalid("Send either markdown or files, not both.")
        files = self.body["files"]
        if not isinstance(files, dict) or list(files) != [pages.INDEX]:
            raise invalid(f"files must have {pages.INDEX} and nothing else.")
        html = files[pages.INDEX]
        if not isinstance(html, str):
            raise invalid(f"{pages.INDEX} must be a string.")
        return {pages.INDEX: sized(pages.INDEX, html, pages.MAX_HTML)}

    def comment(self) -> tuple[str, str]:
        request_id = self.sized_text("request_id", MAX_BODY)
        if not 1 <= len(request_id) <= threads.MAX_REQUEST_ID:
            raise invalid(f"request_id must be 1 to {threads.MAX_REQUEST_ID} characters.")
        body = self.sized_text("body", threads.MAX_COMMENT)
        if not docs.has_text(body):
            raise invalid("body must have something that can be seen.")
        return body, request_id

    def whole_number(self, name: str) -> int:
        value = self.body.get(name)
        if type(value) is not int or value < 0:
            raise invalid(f"{name} must be a whole number, 0 or more.")
        return value

    def query_number(self, name: str) -> int | None:
        value = self.query.get(name)
        if value is None:
            return None
        if not re.fullmatch("[0-9]{1,18}", value) or int(value) == 0:
            raise bad_request(f"{name} must be a whole number, 1 or more.")
        return int(value)

    def with_url(self, doc: dict[str, object]) -> dict[str, object]:
        return {**doc, "url": f"{self.base_url}/d/{doc['id']}"}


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
    max_body: int = MAX_BODY

    def match(self, method: str, path: str) -> dict[str, str] | None:
        pattern = API + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", self.path)
        found = re.fullmatch(pattern, path) if method == self.method else None
        return found.groupdict() if found else None


def sized(name: str, value: str, most: int) -> bytes:
    try:
        data = value.encode()
    except UnicodeEncodeError:
        raise invalid(f"{name} has half a surrogate pair, which is not a character.") from None
    if len(data) > most:
        raise too_large()
    return data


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
        raise access.not_found("token")
    return Answer(HTTPStatus.NO_CONTENT)


def publish(call: Call) -> Answer:
    doc_id, title = call.path["id"], call.text("title")
    files = call.files()
    markdown = call.sized_text("markdown", docs.MAX_MARKDOWN) if files is None else ""
    base = call.whole_number("base")
    if not docs.valid_id(doc_id):
        raise invalid(
            "The id must be 1 to 80 of a-z, 0-9 and -, starting with a letter or a digit."
        )
    if not docs.valid_title(title):
        raise invalid(
            f"title must be 1 to {docs.MAX_TITLE} characters, on one line"
            " and with something that can be seen."
        )
    version, new, moved = docs.publish(call.db, doc_id, title, markdown, base, call.caller, files)
    status = HTTPStatus.CREATED if new else HTTPStatus.OK
    return Answer(status, call.with_url({"id": doc_id, "version": version, "threads": moved}))


def list_docs(call: Call) -> Answer:
    query, before = call.query.get("q", ""), None
    if len(query) > MAX_QUERY:
        raise bad_request(f"q must be {MAX_QUERY} characters or fewer.")
    limit = call.query_number("limit") or 50
    if limit > MAX_LIST:
        raise bad_request(f"limit must be {MAX_LIST} or less.")
    if "before" in call.query:
        at, _, doc_id = call.query["before"].partition("_")
        if not valid_time(at) or not docs.valid_id(doc_id):
            raise bad_request("before must be the next of an earlier answer.")
        before = at, doc_id
    found = docs.find(call.db, query, before, limit + 1)
    page = found[:limit]
    more = len(found) > limit
    return Answer(
        HTTPStatus.OK,
        {
            "docs": [call.with_url(doc) for doc in page],
            "next": f"{page[-1]['updated_at']}_{page[-1]['id']}" if more else None,
        },
    )


def valid_time(text: str) -> bool:
    try:
        return datetime.strptime(text, access.TIME).strftime(access.TIME) == text
    except ValueError:
        return False


def read_doc(call: Call) -> Answer:
    html = call.query.get("html", "0")
    if html not in ("0", "1", "comments"):
        raise bad_request("html must be 1, 0 or comments.")
    doc = docs.read(call.db, call.path["id"], call.query_number("version"))
    if doc is None:
        raise access.not_found("document")
    output = call.query.get("format", "json")
    if "file" in call.query or (output in ("raw", "download") and doc["kind"] == "page"):
        return read_file(call, doc["version"], output)
    if output in ("raw", "download"):
        headers = {"Content-Type": "text/plain; charset=utf-8"}
        if output == "download":
            headers["Content-Disposition"] = f'attachment; filename="{doc["id"]}.md"'
        return Answer(HTTPStatus.OK, doc["markdown"].encode(), headers)
    if output != "json":
        raise bad_request("format must be json, raw or download.")
    if html == "1":
        doc["html"] = render(doc["markdown"])
    elif html == "comments":
        del doc["markdown"]
    if html != "0":
        render_comments(doc["threads"])
    if doc["kind"] == "page" and call.caller.kind == "person":
        key = call.keys.make(doc["id"], doc["version"], docs.hashes_of(doc))
        doc["page_url"] = f"{call.base_url}/page/{key}/{pages.INDEX}"
    return Answer(HTTPStatus.OK, call.with_url(doc))


def read_file(call: Call, version: int, output: str) -> Answer:
    if output not in ("raw", "download"):
        raise bad_request("file needs format=raw or format=download.")
    doc_id, name = call.path["id"], call.query.get("file", pages.INDEX)
    data = docs.read_file(call.db, doc_id, version, name)
    if data is None:
        raise access.not_found("file")
    headers = {"Content-Type": "text/plain; charset=utf-8"}
    if output == "download":
        headers["Content-Disposition"] = f'attachment; filename="{doc_id}.html"'
    return Answer(HTTPStatus.OK, data, headers)


def render_comments(items: list[dict[str, Any]]) -> None:
    limits = Limits()
    for thread in items:
        for comment in thread["comments"]:
            comment["html"] = render(comment["body"], limits)


def list_versions(call: Call) -> Answer:
    versions = docs.list_versions(call.db, call.path["id"])
    if not versions:
        raise access.not_found("document")
    return Answer(HTTPStatus.OK, {"versions": versions})


def delete_doc(call: Call) -> Answer:
    if not docs.delete(call.db, call.path["id"], call.caller):
        raise access.not_found("document")
    return Answer(HTTPStatus.NO_CONTENT)


def start_thread(call: Call) -> Answer:
    body, request_id = call.comment()
    version = call.whole_number("version")
    line = None if call.body.get("line") is None else call.whole_number("line")
    latest, thread = threads.start(
        call.db, call.path["id"], version, line, body, request_id, call.caller
    )
    if call.query.get("html") == "1":
        thread["latest"] = latest
        render_comments([thread])
    return Answer(HTTPStatus.CREATED, thread)


def read_thread(call: Call) -> Answer:
    return Answer(HTTPStatus.OK, threads.read(call.db, call.path["id"]))


def reply(call: Call) -> Answer:
    thread = threads.reply(call.db, call.path["id"], *call.comment(), call.caller)
    if call.query.get("html") == "1":
        render_comments([thread])
    return Answer(HTTPStatus.CREATED, thread)


def resolve(call: Call) -> Answer:
    resolved = call.body.get("resolved")
    if not isinstance(resolved, bool):
        raise invalid("resolved must be true or false.")
    thread = threads.resolve(call.db, call.path["id"], resolved, call.caller)
    if call.query.get("html") == "1":
        render_comments([thread])
    return Answer(HTTPStatus.OK, thread)


def read_events(call: Call) -> Answer:
    after = call.query.get("after")
    if after not in (None, "now") and not feed.valid_cursor(after):
        raise bad_request("after must be now, or the next of an earlier answer.")
    return Answer(HTTPStatus.OK, feed.read(call.db, after, call.caller, call.base_url))


ROUTES: Sequence[Route] = (
    Route("POST", "/session", Who.ANYONE, sign_in),
    Route("DELETE", "/session", Who.OWNER, sign_out),
    Route("GET", "/me", Who.BOTH, me),
    Route("GET", "/tokens", Who.OWNER, list_tokens),
    Route("POST", "/tokens", Who.OWNER, make_token),
    Route("DELETE", "/tokens/{id}", Who.OWNER, revoke_token),
    Route("PUT", "/docs/{id}", Who.BOTH, publish, MAX_DOCUMENT_BODY),
    Route("GET", "/docs", Who.BOTH, list_docs),
    Route("GET", "/docs/{id}", Who.BOTH, read_doc),
    Route("GET", "/docs/{id}/versions", Who.BOTH, list_versions),
    Route("DELETE", "/docs/{id}", Who.OWNER, delete_doc),
    Route("POST", "/docs/{id}/threads", Who.BOTH, start_thread, MAX_COMMENT_BODY),
    Route("GET", "/threads/{id}", Who.BOTH, read_thread),
    Route("POST", "/threads/{id}/comments", Who.BOTH, reply, MAX_COMMENT_BODY),
    Route("PATCH", "/threads/{id}", Who.OWNER, resolve),
    Route("GET", "/events", Who.BOTH, read_events),
)


def create_app(database: Path, base_url: str) -> "WSGIApplication":
    checker, keys = access.SignIn(), pages.Keys()
    policy = POLICY.format(base_url=base_url)

    def app(environ: "WSGIEnvironment", start_response: "StartResponse") -> Iterable[bytes]:
        try:
            answer = respond(environ, database, base_url, checker, keys)
        except Refused as refused:
            answer = Answer(refused.status, error(refused.code, refused.message, refused.details))
        except sqlite3.Error:
            log.exception("The database cannot be used")
            answer = Answer(
                HTTPStatus.SERVICE_UNAVAILABLE,
                error("unavailable", "The database cannot be used."),
            )
        headers = {
            "Content-Security-Policy": policy,
            "Referrer-Policy": "same-origin",
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            **answer.headers,
        }
        body = b""
        if isinstance(answer.body, bytes):
            body = answer.body
            headers["Content-Length"] = str(len(body))
        elif answer.status != HTTPStatus.NO_CONTENT:
            body = json.dumps(answer.body, separators=(",", ":")).encode()
            headers |= {"Content-Type": "application/json", "Content-Length": str(len(body))}
        start_response(f"{answer.status.value} {answer.status.phrase}", list(headers.items()))
        return [body]

    return app


def respond(
    environ: "WSGIEnvironment",
    database: Path,
    base_url: str,
    checker: access.SignIn,
    keys: pages.Keys,
) -> Answer:
    method, path = environ["REQUEST_METHOD"], environ["PATH_INFO"]
    if method == "GET":
        asset = ASSETS.get(path)
        if path in ("/", "/settings") or (path.startswith("/d/") and docs.valid_id(path[3:])):
            asset = ("index.html", "text/html")
        if asset:
            name, media = asset
            return Answer(
                HTTPStatus.OK,
                (SITE / name).read_bytes(),
                {"Content-Type": media, "Cache-Control": "public, max-age=31536000, immutable"}
                if media == "font/woff2"
                else {"Content-Type": media + "; charset=utf-8"},
            )
        if path.startswith("/page/"):
            return page(environ, database, base_url, keys)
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
            body = {} if method == "GET" else read_body(environ, route.max_body)
            query = read_query(environ)
            call = Call(connection, caller, cookie, parts, body, query, checker, base_url, keys)
            answer = route.handle(call)
            return Answer(answer.status, answer.body, {**headers, **answer.headers})
    raise access.not_found("page")


def page(environ: "WSGIEnvironment", database: Path, base_url: str, keys: pages.Keys) -> Answer:
    key, _, name = environ["PATH_INFO"].removeprefix("/page/").partition("/")
    opened = environ.get("HTTP_SEC_FETCH_DEST")
    if opened == "document" and (linked := pages.named_in(key)):
        doc_id, version = linked
        address = f"{base_url}/d/{doc_id}?version={version}"
        return Answer(HTTPStatus.SEE_OTHER, b"", {"Location": address})
    if opened != "iframe":
        raise Refused(HTTPStatus.FORBIDDEN, "forbidden", "A page is shown only inside arty.")
    if key == "check" and name in pages.CHECKS:
        return Answer(HTTPStatus.OK, *pages.check(name, base_url))
    named = pages.named_in(key)
    if named is None:
        raise access.not_found("page")
    with closing(db.connect(database)) as connection:
        # One transaction, so that nobody can replace the page between the check and the reading.
        connection.execute("BEGIN")
        if not keys.opens(key, docs.find_files(connection, *named)):
            raise access.not_found("page")
        data = docs.read_file(connection, *named, name)
    if data is None:
        raise access.not_found("page")
    html = pages.with_storage(data.decode())
    return Answer(HTTPStatus.OK, html, pages.headers(base_url, key))


def health(database: Path) -> Answer:
    with closing(db.connect(database)) as connection:
        connection.execute("SELECT epoch FROM meta").fetchone()
    return Answer(HTTPStatus.OK, {"ok": True})


def read_query(environ: "WSGIEnvironment") -> dict[str, str]:
    try:
        return dict(parse_qsl(environ.get("QUERY_STRING", ""), errors="strict"))
    except ValueError:
        raise bad_request("The part of the address after ? is not valid.") from None


def read_body(environ: "WSGIEnvironment", max_body: int) -> dict[str, object]:
    length = int(environ.get("CONTENT_LENGTH") or 0)
    if length == 0 and environ["REQUEST_METHOD"] == "DELETE":
        return {}
    media_type = environ.get("CONTENT_TYPE", "").partition(";")[0].strip().lower()
    if media_type != "application/json":
        raise bad_request("Send JSON, with the header Content-Type: application/json.")
    if length > max_body:
        raise too_large()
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


def too_large() -> Refused:
    return Refused(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "too_large", "This is too large.")


def error(code: str, message: str, details: dict[str, object] | None = None) -> object:
    return {"error": {"code": code, "message": message, **(details or {})}}
