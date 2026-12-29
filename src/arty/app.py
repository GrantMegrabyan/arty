import json
import logging
import re
import sqlite3
from collections.abc import Callable, Iterable, Sequence
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qsl

from arty import access, db, docs, feed, files, pages, threads
from arty.access import Caller, Refused, Who
from arty.render import Limits, render
from arty.selection import MAX_SELECTION, Point, Span

if TYPE_CHECKING:
    from _typeshed.wsgi import StartResponse, WSGIApplication, WSGIEnvironment

log = logging.getLogger(__name__)

API = "/api/v1"
MAX_BODY = 64 * 1024
MAX_JSON_BYTES_PER_BYTE = 6
MAX_DOCUMENT_BODY = MAX_JSON_BYTES_PER_BYTE * max(docs.MAX_MARKDOWN, files.MAX_TEXT) + MAX_BODY
MAX_COMMENT_BODY = MAX_JSON_BYTES_PER_BYTE * threads.MAX_COMMENT + MAX_BODY
MAX_QUOTE_BYTES = 8 * MAX_SELECTION
MAX_THREAD_BODY = MAX_JSON_BYTES_PER_BYTE * MAX_QUOTE_BYTES + MAX_COMMENT_BODY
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
    "/site/highlight.js": ("highlight.js", "text/javascript"),
    "/site/page.js": ("page.js", "text/javascript"),
    "/site/pictures.js": ("pictures.js", "text/javascript"),
    "/site/style.css": ("style.css", "text/css"),
}


@dataclass(frozen=True)
class Call:
    db: sqlite3.Connection
    caller: Caller
    cookie: str
    unasked_cookie: str
    path: dict[str, str]
    body: dict[str, object]
    data: bytes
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

    def files(self) -> dict[str, bytes | str] | None:
        if "files" not in self.body:
            return None
        named = self.body["files"]
        if not isinstance(named, dict):
            raise invalid("files must be an object with the files by their names.")
        beside_markdown, only_pictures = "markdown" in self.body, all(map(files.is_picture, named))
        if beside_markdown and not only_pictures:
            raise invalid("Beside markdown, files can only have pictures.")
        if not beside_markdown and files.INDEX not in named and not (named and only_pictures):
            raise invalid(f"files must have {files.INDEX}, or only pictures.")
        if len(named) > files.MAX_FILES:
            raise invalid(f"files must have {files.MAX_FILES} files or fewer.")
        return {name: sent_file(name, file) for name, file in named.items()}

    def comment(self) -> tuple[str, str]:
        request_id = self.sized_text("request_id", MAX_BODY)
        if not 1 <= len(request_id) <= threads.MAX_REQUEST_ID:
            raise invalid(f"request_id must be 1 to {threads.MAX_REQUEST_ID} characters.")
        body = self.sized_text("body", threads.MAX_COMMENT)
        if not docs.has_text(body):
            raise invalid("body must have something that can be seen.")
        return body, request_id

    def spot(self) -> threads.Spot:
        file, place, x, y = (self.body.get(name) for name in ("file", "place", "x", "y"))
        if file is None:
            if (place, x, y) != (None, None, None):
                raise invalid("place, x and y need the file they are in.")
            return threads.WHOLE
        if self.body.get("line") is not None:
            raise invalid("Send either line or file.")
        if not isinstance(file, str) or not files.valid_name(file):
            raise invalid("file must be the name of a file of this version.")
        if place is not None and not (isinstance(place, str) and threads.valid_place(place)):
            raise invalid(
                "place must be the part of the address from # on, up to 200 characters"
                " and as a browser writes it, such as #settings."
            )
        if place is not None and (x, y) != (None, None):
            raise invalid("Send either place, or x and y.")
        if (x, y) == (None, None):
            return threads.Spot(file, place)
        return threads.Spot(file, None, fraction("x", x), fraction("y", y))

    def selection(self) -> tuple[Span, str] | None:
        sent = self.body.get("selection")
        if sent is None:
            return None
        if self.body.get("file") is not None:
            raise invalid("Send either selection or file.")
        if not isinstance(sent, dict):
            raise invalid("selection must be an object with quote, start and end.")
        quote = sent.get("quote")
        if not isinstance(quote, str):
            raise invalid("The quote of the selection must be a string.")
        sized("quote", quote, MAX_QUOTE_BYTES)
        return Span(point("start", sent.get("start")), point("end", sent.get("end"))), quote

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
    cookies: tuple[str, ...] = ()


@dataclass(frozen=True)
class Route:
    method: str
    path: str
    who: Who
    handle: Callable[[Call], Answer]
    max_body: int = MAX_BODY
    media_type: str = "application/json"

    def match(self, method: str, path: str) -> dict[str, str] | None:
        pattern = API + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", self.path)
        found = re.fullmatch(pattern, path) if method == self.method else None
        return found.groupdict() if found else None


def point(name: str, value: object) -> Point:
    line, offset = (
        (value.get("line"), value.get("offset")) if isinstance(value, dict) else (None, None)
    )
    if type(line) is not int or type(offset) is not int or line < 1 or offset < 0:
        raise invalid(f"The {name} of the selection must have a line and an offset in it.")
    return Point(line, offset)


def fraction(name: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1:
        raise invalid(f"{name} must be a number from 0 to 1, and x and y go together.")
    return float(value)


def sized(name: str, value: str, most: int) -> bytes:
    try:
        data = value.encode()
    except UnicodeEncodeError:
        raise invalid(f"{name} has half a surrogate pair, which is not a character.") from None
    if len(data) > most:
        raise too_large()
    return data


def sent_file(name: str, file: object) -> bytes | str:
    if not files.valid_name(name):
        raise invalid(
            f"A file's name must be 1 to {files.MAX_NAME} of a-z, 0-9, ., _ and -, with / for"
            f" folders, and end in one of {', '.join(files.TYPES)}."
        )
    if isinstance(file, dict) and list(file) == ["sha256"] and files.valid_hash(file["sha256"]):
        return str(file["sha256"])
    kind = files.type_of(name)
    if not isinstance(file, str) or not kind or not kind.text:
        text = "its text or " if kind and kind.text else ""
        raise invalid(f'{name} must be {text}{{"sha256": "…"}} with the hash of an upload.')
    return sized(name, file, files.MAX_TEXT)


def upload(call: Call) -> Answer:
    file_hash = call.path["sha256"]
    if not files.valid_hash(file_hash):
        raise invalid("The address must end in the SHA-256 of the file, as 64 of 0-9 and a-f.")
    if not files.matches(call.data, file_hash):
        raise invalid("The file does not have this SHA-256.")
    files.upload(call.db, file_hash, call.data, call.caller)
    return Answer(HTTPStatus.NO_CONTENT)


def sign_in(call: Call) -> Answer:
    cookie = call.sign_in(call.db, call.text("password"))
    return Answer(HTTPStatus.NO_CONTENT, cookies=(access.set_cookie(cookie),))


def sign_out(call: Call) -> Answer:
    access.end_session(call.db, call.cookie)
    return Answer(HTTPStatus.NO_CONTENT, cookies=(access.set_cookie("", timedelta(0)),))


def stop_asking(call: Call) -> Answer:
    return Answer(HTTPStatus.NO_CONTENT, cookies=(access.set_unasked(call.db),))


def ask_again(call: Call) -> Answer:
    return Answer(HTTPStatus.NO_CONTENT, cookies=(access.set_unasked(call.db, False),))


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
    sent = call.files()
    only_files = sent is not None and "markdown" not in call.body
    markdown = None if only_files else call.sized_text("markdown", docs.MAX_MARKDOWN)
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
    version, new, moved = docs.publish(call.db, doc_id, title, markdown, base, call.caller, sent)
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
    if "file" in call.query or (output in ("raw", "download") and doc["kind"] != "markdown"):
        return read_file(call, doc["version"], output, doc["kind"])
    if output in ("raw", "download"):
        headers = {"Content-Type": "text/plain; charset=utf-8"}
        if output == "download":
            headers["Content-Disposition"] = f'attachment; filename="{doc["id"]}.md"'
        return Answer(HTTPStatus.OK, doc["markdown"].encode(), headers)
    if output != "json":
        raise bad_request("format must be json, raw or download.")
    if html == "1":
        pictures = {
            name: pages.picture_address(doc["id"], doc["version"], file["sha256"], name)
            for name, file in doc.get("files", {}).items()
        }
        doc["html"] = render(doc["markdown"], pictures=pictures)
    elif html == "comments":
        del doc["markdown"]
    if html != "0":
        render_comments(doc["threads"])
    cookies: tuple[str, ...] = ()
    if doc["kind"] == "page" and doc["files"] and call.caller.kind == "person":
        key = call.keys.make(doc["id"], doc["version"], docs.hashes_of(doc))
        doc["page_url"] = f"{call.base_url}/page/{key}/{files.INDEX}"
        doc["page_unasked"] = access.is_unasked(call.db, call.unasked_cookie)
        if doc["page_unasked"]:
            cookies = (access.set_unasked(call.db),)
    return Answer(HTTPStatus.OK, call.with_url(doc), cookies=cookies)


def read_file(call: Call, version: int, output: str, kind_of_doc: str) -> Answer:
    if output not in ("raw", "download"):
        raise bad_request("file needs format=raw or format=download.")
    if "file" not in call.query and kind_of_doc == "pictures":
        raise bad_request("Say which picture with file, such as file=before.png.")
    doc_id, name = call.path["id"], call.query.get("file", files.INDEX)
    data = docs.read_file(call.db, doc_id, version, name, call.query.get("sha256"))
    if data is None:
        raise access.not_found("file")
    kind = files.type_of(name)
    text = kind is not None and kind.text
    headers = {"Content-Type": "text/plain; charset=utf-8" if text else "application/octet-stream"}
    if output == "download" or not text:
        saved_as = f"{doc_id}.html" if name == files.INDEX else name.rpartition("/")[2]
        headers["Content-Disposition"] = f'attachment; filename="{saved_as}"'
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


def drop_files(call: Call) -> Answer:
    if not re.fullmatch("[0-9]{1,18}", call.path["n"]):
        raise access.not_found("version")
    docs.drop_files(call.db, call.path["id"], int(call.path["n"]), call.caller)
    return Answer(HTTPStatus.NO_CONTENT)


def start_thread(call: Call) -> Answer:
    body, request_id = call.comment()
    version = call.whole_number("version")
    line = None if call.body.get("line") is None else call.whole_number("line")
    latest, thread = threads.start(
        *(call.db, call.path["id"], version, line, body, request_id, call.caller),
        call.spot(),
        call.selection(),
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
    Route("PUT", "/pages-unasked", Who.OWNER, stop_asking),
    Route("DELETE", "/pages-unasked", Who.OWNER, ask_again),
    Route("GET", "/me", Who.BOTH, me),
    Route("GET", "/tokens", Who.OWNER, list_tokens),
    Route("POST", "/tokens", Who.OWNER, make_token),
    Route("DELETE", "/tokens/{id}", Who.OWNER, revoke_token),
    Route(
        *("PUT", "/files/{sha256}", Who.BOTH, upload),
        max_body=files.MAX_FILE,
        media_type="application/octet-stream",
    ),
    Route("PUT", "/docs/{id}", Who.BOTH, publish, MAX_DOCUMENT_BODY),
    Route("GET", "/docs", Who.BOTH, list_docs),
    Route("GET", "/docs/{id}", Who.BOTH, read_doc),
    Route("GET", "/docs/{id}/versions", Who.BOTH, list_versions),
    Route("DELETE", "/docs/{id}/versions/{n}/files", Who.OWNER, drop_files),
    Route("DELETE", "/docs/{id}", Who.OWNER, delete_doc),
    Route("POST", "/docs/{id}/threads", Who.BOTH, start_thread, MAX_THREAD_BODY),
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
        start_response(
            f"{answer.status.value} {answer.status.phrase}",
            [*headers.items(), *(("Set-Cookie", cookie) for cookie in answer.cookies)],
        )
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
        if path.startswith("/picture/"):
            return picture(environ, database, base_url)
    if (method, path) == ("GET", "/health"):
        return health(database)
    for route in ROUTES:
        parts = route.match(method, path)
        if parts is None:
            continue
        with closing(db.connect(database)) as connection:
            caller = access.admit(connection, environ, route.who, base_url)
            cookie = access.read_cookie(environ)
            cookies: tuple[str, ...] = ()
            if caller.kind == "person" and access.renew_session(connection, cookie):
                cookies = (access.set_cookie(cookie),)
            data = b"" if method == "GET" else read_body(environ, route)
            body = read_json(data) if data and route.media_type == "application/json" else {}
            query = read_query(environ)
            unasked = access.read_cookie(environ, access.UNASKED_COOKIE)
            call = Call(
                *(connection, caller, cookie, unasked, parts, body, data, query),
                *(checker, base_url, keys),
            )
            answer = route.handle(call)
            return replace(answer, cookies=cookies + answer.cookies)
    raise access.not_found("page")


def page(environ: "WSGIEnvironment", database: Path, base_url: str, keys: pages.Keys) -> Answer:
    key, _, name = environ["PATH_INFO"].removeprefix("/page/").partition("/")
    opened = environ.get("HTTP_SEC_FETCH_DEST")
    if opened == "document" and (linked := pages.named_in(key)):
        doc_id, version = linked
        address = f"{base_url}/d/{doc_id}?version={version}"
        return Answer(HTTPStatus.SEE_OTHER, b"", {"Location": address})
    kind = files.type_of(name)
    if opened != (kind.wanted_as if kind else "iframe"):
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
    if data is None or kind is None:
        raise access.not_found("page")
    return Answer(HTTPStatus.OK, pages.served(name, data), pages.headers(base_url, key, kind.media))


def picture(environ: "WSGIEnvironment", database: Path, base_url: str) -> Answer:
    """A picture for arty's own page, which sends the owner's cookie, so no key is needed."""
    found = re.fullmatch("/picture/([^/]+)/([0-9]{1,18})/([0-9a-f]{64})/(.+)", environ["PATH_INFO"])
    if found is None or not docs.valid_id(found[1]) or not files.is_picture(found[4]):
        raise access.not_found("picture")
    doc_id, version, file_hash, name = found[1], int(found[2]), found[3], found[4]
    opened = environ.get("HTTP_SEC_FETCH_DEST")
    if opened == "document":
        address = f"{base_url}/d/{doc_id}?version={version}"
        return Answer(HTTPStatus.SEE_OTHER, b"", {"Location": address})
    kind = files.type_of(name)
    # A browser asks with "empty" when the owner saves the picture from its menu.
    if kind is None or opened not in (kind.wanted_as, "empty"):
        raise Refused(HTTPStatus.FORBIDDEN, "forbidden", "A picture is shown only inside arty.")
    with closing(db.connect(database)) as connection:
        access.admit(connection, environ, Who.OWNER, base_url)
        data = docs.read_file(connection, doc_id, version, name, file_hash)
    if data is None:
        raise access.not_found("picture")
    headers = pages.picture_headers(kind.media)
    if opened == "empty":
        saved_as = name.rpartition("/")[2]
        headers["Content-Type"] = "application/octet-stream"
        headers["Content-Disposition"] = f'attachment; filename="{saved_as}"'
    return Answer(HTTPStatus.OK, data, headers)


def health(database: Path) -> Answer:
    with closing(db.connect(database)) as connection:
        connection.execute("SELECT epoch FROM meta").fetchone()
    return Answer(HTTPStatus.OK, {"ok": True})


def read_query(environ: "WSGIEnvironment") -> dict[str, str]:
    try:
        return dict(parse_qsl(environ.get("QUERY_STRING", ""), errors="strict"))
    except ValueError:
        raise bad_request("The part of the address after ? is not valid.") from None


def read_body(environ: "WSGIEnvironment", route: Route) -> bytes:
    length = int(environ.get("CONTENT_LENGTH") or 0)
    if length == 0 and environ["REQUEST_METHOD"] == "DELETE":
        return b""
    media_type = environ.get("CONTENT_TYPE", "").partition(";")[0].strip().lower()
    if media_type != route.media_type:
        what = "JSON" if route.media_type == "application/json" else "the file itself"
        raise bad_request(f"Send {what}, with the header Content-Type: {route.media_type}.")
    if length > route.max_body:
        raise too_large()
    data: bytes = environ["wsgi.input"].read(length)
    if not data and route.media_type == "application/json":
        raise bad_request("This is not JSON.")
    return data


def read_json(data: bytes) -> dict[str, object]:
    try:
        body = json.loads(data)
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
