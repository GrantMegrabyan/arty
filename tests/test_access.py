import logging
import re
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import closing
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from conftest import BASE_URL, PASSWORD, Api, Client, set_owner

from arty import access, db
from arty.app import MAX_BODY, ROUTES, Route

OTHER_SITES = [
    None,
    "",
    "null",
    "https://example.org",
    "https://other.docs.example.com",
    "https://other.example.com",
    "https://example.com",
    "http://docs.example.com",
    "https://docs.example.com:8443",
    "https://docs.example.com/",
    "https://docs.example.com.example.org",
]
SIGN_IN = next(route for route in ROUTES if route.who is access.Who.ANYONE)
SIGNED_IN = [route for route in ROUTES if route is not SIGN_IN]
CHANGING = [route for route in ROUTES if route.method != "GET"]


def label(route: Route) -> str:
    return f"{route.method} {route.path}"


def send(client: Client, route: Route, **given: Any) -> tuple[int, Any, dict[str, str]]:
    body = {"password": PASSWORD, "agent": "builder", "title": "New", "markdown": "New", "base": 1}
    body |= {"version": 1, "line": 1, "body": "New", "request_id": "new", "resolved": True}
    path = route.path.replace("{id}", "1").replace("{n}", "1")
    if route.media_type != "application/json":
        path = path.replace("{sha256}", sha256(b"New").hexdigest())
        return client.request(route.method, path, b"New", content_type=route.media_type, **given)
    return client.request(route.method, path, body, **given)


def test_who_may_do_what() -> None:
    assert {label(route): route.who.name for route in ROUTES} == {
        "POST /session": "ANYONE",
        "DELETE /session": "OWNER",
        "PUT /pages-unasked": "OWNER",
        "DELETE /pages-unasked": "OWNER",
        "GET /me": "BOTH",
        "GET /tokens": "OWNER",
        "POST /tokens": "OWNER",
        "DELETE /tokens/{id}": "OWNER",
        "PUT /files/{sha256}": "BOTH",
        "PUT /docs/{id}": "BOTH",
        "GET /docs": "BOTH",
        "GET /docs/{id}": "BOTH",
        "GET /docs/{id}/versions": "BOTH",
        "DELETE /docs/{id}/versions/{n}/files": "OWNER",
        "DELETE /docs/{id}": "OWNER",
        "POST /docs/{id}/threads": "BOTH",
        "GET /threads/{id}": "BOTH",
        "POST /threads/{id}/comments": "BOTH",
        "PATCH /threads/{id}": "OWNER",
        "GET /events": "BOTH",
    }


@pytest.mark.parametrize("route", SIGNED_IN, ids=label)
def test_a_credential_is_needed(client: Client, token: str, doc: str, route: Route) -> None:
    before = client.everything()
    for given in (
        {},
        {"cookie": ""},
        {"cookie": "wrong"},
        {"cookie": token},
        {"cookie": client.rows("SELECT hash FROM sessions")[0][0]},
        {"authorization": "Bearer " + client.rows("SELECT hash FROM tokens")[0][0]},
    ):
        assert send(client, route, **given)[0] == 401
    assert client.everything() == before


@pytest.mark.parametrize(
    "route", [route for route in ROUTES if route.who is not access.Who.BOTH], ids=label
)
def test_a_token_is_refused_on_the_owners_routes(
    client: Client, cookie: str, token: str, doc: str, route: Route
) -> None:
    send(client, route, authorization=f"Bearer {token}")
    before = client.everything()
    for with_cookie in (None, cookie):
        status, body, headers = send(
            client, route, authorization=f"Bearer {token}", cookie=with_cookie
        )
        assert (status, body["error"]["code"]) == (403, "forbidden")
        assert "Set-Cookie" not in headers
    assert client.everything() == before


@pytest.mark.parametrize("origin", OTHER_SITES)
@pytest.mark.parametrize("route", CHANGING, ids=label)
def test_other_sites_are_refused(
    client: Client, cookie: str, token: str, doc: str, route: Route, origin: str | None
) -> None:
    age_session(client, timedelta(days=9))
    before = client.everything()
    status, body, headers = send(client, route, cookie=cookie, origin=origin)
    assert (status, body["error"]["code"]) == (403, "wrong_origin")
    assert "Set-Cookie" not in headers
    assert client.everything() == before


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_a_shared_route_checks_the_origin_of_a_person_only(
    client: Client, cookie: str, token: str, method: str
) -> None:
    person = {"REQUEST_METHOD": method, "HTTP_COOKIE": f"{access.COOKIE}={cookie}"}
    agent = {"REQUEST_METHOD": method, "HTTP_AUTHORIZATION": f"Bearer {token}"}
    with closing(db.connect(client.path)) as connection:
        assert access.admit(connection, agent, access.Who.BOTH, BASE_URL).kind == "agent"
        with pytest.raises(access.Refused, match="Origin"):
            access.admit(connection, person, access.Who.BOTH, BASE_URL)
        person["HTTP_ORIGIN"] = BASE_URL
        assert access.admit(connection, person, access.Who.BOTH, BASE_URL).kind == "person"


def test_the_credential_decides_who_it_is(client: Client, cookie: str, token: str) -> None:
    person = {"kind": "person", "name": "Sam"}
    agent = {"kind": "agent", "name": "builder"}
    assert client.request("GET", "/me", cookie=cookie)[:2] == (200, person)
    assert client.request("GET", "/me", authorization=f"bearer {token}")[:2] == (200, agent)
    both = client.request("GET", "/me", authorization=f"Bearer {token}", cookie=cookie)
    assert both[:2] == (200, agent)


@pytest.mark.parametrize("authorization", ["", "Bearer", "Bearer ", "Bearer wrong", "Basic eDp5"])
def test_a_bad_authorization_never_falls_back_to_the_cookie(
    client: Client, cookie: str, authorization: str
) -> None:
    assert client.request("GET", "/me", cookie=cookie, authorization=authorization)[0] == 401


def test_an_agent_named_like_the_owner_is_still_an_agent(client: Client, cookie: str) -> None:
    token = client.token(cookie, "Sam")
    body = client.request("GET", "/me", authorization=f"Bearer {token}")[1]
    assert body == {"kind": "agent", "name": "Sam"}


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO sessions VALUES ('x', 7, 'now', 'now')",
        "INSERT INTO sessions VALUES ('x', NULL, 'now', 'now')",
        "INSERT INTO tokens (agent_id, hash, created_at) VALUES (7, 'x', 'now')",
        "INSERT INTO tokens (agent_id, hash, created_at) VALUES (NULL, 'x', 'now')",
        "DELETE FROM agents",
        "DELETE FROM people",
    ],
)
def test_the_database_refuses_a_credential_of_nobody(client: Client, token: str, sql: str) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        client.rows(sql)


def test_the_cookie(client: Client) -> None:
    status, body, headers = client.request("POST", "/session", {"password": PASSWORD})
    assert (status, body) == (204, None)
    assert headers["Cache-Control"] == "no-store"
    assert re.fullmatch(
        r"__Host-arty=[\w-]{43}; Path=/; Max-Age=15552000; HttpOnly; Secure; SameSite=Lax",
        headers["Set-Cookie"],
    )
    assert client.sign_in() != client.sign_in()


@pytest.mark.parametrize("password", ["", "wrong", PASSWORD + " ", PASSWORD.upper(), "\ud800"])
def test_a_wrong_password(client: Client, password: str) -> None:
    status, body, headers = client.request("POST", "/session", {"password": password})
    assert (status, body["error"]["code"]) == (401, "unauthorized")
    assert "Set-Cookie" not in headers
    assert client.rows("SELECT * FROM sessions") == []


def test_nobody_can_sign_in_before_there_is_an_owner(tmp_path: Path) -> None:
    db.upgrade(tmp_path / "arty.db")
    client = Client(tmp_path / "arty.db")
    assert client.request("POST", "/session", {"password": ""})[0] == 401


def test_a_password_typed_with_other_code_points(client: Client) -> None:
    set_owner(client.path, "cafe\u0301 au lait, please")
    client.sign_in("caf\u00e9 au lait, please")


@pytest.mark.parametrize(
    ("body", "content_type", "status"),
    [
        (b'{"password": "x"}', "text/plain", 400),
        (b"password=x", "application/x-www-form-urlencoded", 400),
        (b'{"password": "x"}', "", 400),
        (b"", "application/json", 400),
        (b"{", "application/json", 400),
        (b"\xff", "application/json", 400),
        (b"[" * MAX_BODY, "application/json", 400),
        (b"[]", "application/json", 400),
        (b"{}", "application/json", 422),
        (b'{"password": 1}', "application/json; charset=utf-8", 422),
        (b" " * (MAX_BODY + 1), "application/json", 413),
    ],
)
def test_a_bad_body(client: Client, body: bytes, content_type: str, status: int) -> None:
    answer = client.request("POST", "/session", body, content_type=content_type)
    assert answer[0] == status


@pytest.mark.parametrize("route", CHANGING, ids=label)
@pytest.mark.parametrize(
    ("body", "content_type"), [(b"x", "text/plain"), (b"{}", "text/plain"), (b"x", "")]
)
def test_a_change_must_be_json(
    client: Client, cookie: str, token: str, doc: str, route: Route, body: bytes, content_type: str
) -> None:
    before = client.everything()
    path = route.path.replace("{id}", "1")
    answer = client.request(route.method, path, body, cookie=cookie, content_type=content_type)
    assert answer[0] == 400
    assert client.everything() == before


@pytest.mark.parametrize("path", ["/tokens/1", "/docs/1", "/session"])
def test_a_delete_needs_no_body(
    client: Client, cookie: str, token: str, doc: str, path: str
) -> None:
    assert client.request("DELETE", path, b"", cookie=cookie, content_type="")[0] == 204


def test_sign_out(client: Client, cookie: str) -> None:
    other = client.sign_in()
    status, _, headers = client.request("DELETE", "/session", cookie=cookie)
    assert status == 204
    assert headers["Set-Cookie"].startswith("__Host-arty=; Path=/; Max-Age=0; ")
    assert client.request("GET", "/me", cookie=cookie)[0] == 401
    assert client.request("GET", "/me", cookie=other)[0] == 200


def age_session(client: Client, ago: timedelta) -> None:
    client.rows(f"UPDATE sessions SET last_used_at = '{access.moment(ago)}'")


def test_a_session_ends_when_unused(client: Client, cookie: str) -> None:
    age_session(client, timedelta(days=180))
    assert client.request("GET", "/me", cookie=cookie)[0] == 401
    client.sign_in()
    assert len(client.rows("SELECT * FROM sessions")) == 1


def test_a_session_is_renewed_by_use(client: Client, cookie: str) -> None:
    assert "Set-Cookie" not in client.request("GET", "/me", cookie=cookie)[2]
    age_session(client, timedelta(days=179))
    status, _, headers = client.request("GET", "/me", cookie=cookie)
    assert status == 200
    assert headers["Set-Cookie"].startswith(f"__Host-arty={cookie}; Path=/; Max-Age=15552000; ")
    [(last_used_at,)] = client.rows("SELECT last_used_at FROM sessions")
    assert last_used_at > access.moment(timedelta(minutes=1))
    age_session(client, timedelta(days=9))
    signed_out = client.request("DELETE", "/session", cookie=cookie)[2]
    assert "Max-Age=0" in signed_out["Set-Cookie"]


def test_a_page_opens_unasked_only_with_the_owners_answer(
    client: Client, cookie: str, agent: Api
) -> None:
    files = {"index.html": "<p>Text"}
    assert agent("PUT", "/docs/page", {"title": "Page", "files": files, "base": 0})[0] == 201

    def unasked(answer: str, session: str = cookie) -> tuple[bool, str | None]:
        sent = f"{session}; {access.UNASKED_COOKIE}={answer}"
        status, doc, headers = client.request("GET", "/docs/page", cookie=sent)
        assert status == 200
        return doc["page_unasked"], headers.get("Set-Cookie")

    [(password_hash,)] = client.rows("SELECT password_hash FROM people")
    for forged in ("", "1", "true", cookie, password_hash, sha256(b"").hexdigest(), "\xe9"):
        assert unasked(forged) == (False, None)

    status, _, headers = client.request("PUT", "/pages-unasked", {}, cookie=cookie)
    assert status == 204
    given = headers["Set-Cookie"]
    lasting = "Path=/; Max-Age=34560000; HttpOnly; Secure; SameSite=Lax"
    assert re.fullmatch(rf"__Host-arty-pages=[0-9a-f]{{64}}; {lasting}", given)
    answer = given.partition(";")[0].partition("=")[2]
    assert unasked(answer) == (True, given), "Each visit makes it last from then on"
    assert unasked(answer[:-1]) == (False, None)
    assert unasked(answer, client.sign_in()) == (True, given), "It outlives a session"
    assert "page_unasked" not in agent("GET", "/docs/page")[1]
    only = client.request("GET", "/docs/page", cookie=f"; {access.UNASKED_COOKIE}={answer}")
    assert only[0] == 401, "It is no sign-in"

    status, _, headers = client.request("DELETE", "/pages-unasked", cookie=cookie)
    assert status == 204
    assert headers["Set-Cookie"].startswith("__Host-arty-pages=; Path=/; Max-Age=0; ")

    set_owner(client.path, "another example password")
    assert unasked(answer, client.sign_in("another example password")) == (False, None)


def test_a_renewed_session_and_a_lasting_answer_go_together(
    client: Client, cookie: str, agent: Api
) -> None:
    body = {"title": "Page", "files": {"index.html": "<p>Text"}, "base": 0}
    assert agent("PUT", "/docs/page", body)[0] == 201
    given = client.request("PUT", "/pages-unasked", {}, cookie=cookie)[2]["Set-Cookie"]
    age_session(client, timedelta(days=9))
    set_cookies: list[str] = []
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/api/v1/docs/page",
        "HTTP_COOKIE": f"{access.COOKIE}={cookie}; {given.partition(';')[0]}",
    }

    def start(status: str, headers: list[tuple[str, str]]) -> None:
        set_cookies.extend(value for name, value in headers if name == "Set-Cookie")

    list(client.app(environ, start))  # type: ignore[arg-type]
    assert set_cookies == [access.set_cookie(cookie), given]


def test_a_new_password_signs_every_device_out(client: Client, cookie: str, token: str) -> None:
    other = client.sign_in()
    set_owner(client.path, "another example password", "Alex")
    for old in (cookie, other):
        assert client.request("GET", "/me", cookie=old)[0] == 401
    assert client.request("POST", "/session", {"password": PASSWORD})[0] == 401
    new = client.sign_in("another example password")
    assert client.request("GET", "/me", cookie=new)[1]["name"] == "Alex"
    assert client.rows("SELECT id FROM people") == [(1,)]
    assert client.request("GET", "/me", authorization=f"Bearer {token}")[0] == 200


def test_a_sign_in_that_overlaps_a_new_password(
    client: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    def matches(password: str, stored: str) -> bool:
        set_owner(client.path, "another example password")
        return True

    monkeypatch.setattr(access, "password_matches", matches)
    assert client.request("POST", "/session", {"password": PASSWORD})[0] == 401
    assert client.rows("SELECT * FROM sessions") == []


def test_password_hashes() -> None:
    first, second = access.hash_password(PASSWORD), access.hash_password(PASSWORD)
    assert first.startswith("scrypt$32768$8$3$")
    assert first != second
    assert access.password_matches(PASSWORD, first)
    assert not access.password_matches("wrong", first)


class Sleep:
    def __init__(self) -> None:
        self.asked: list[float] = []
        self.over = threading.Event()

    def __call__(self, seconds: float) -> None:
        self.asked.append(seconds)
        if seconds > 0:
            assert self.over.wait(30)


@pytest.fixture
def sleep(client: Client, cookie: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[Sleep]:
    sleep = Sleep()
    monkeypatch.setattr(access, "SECONDS_PER_PASSWORD", 60.0)
    monkeypatch.setattr("time.sleep", sleep)
    yield sleep
    sleep.over.set()


def test_guessing_is_limited(
    client: Client, cookie: str, sleep: Sleep, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = access.SignIn()
    monkeypatch.setattr(access, "SignIn", lambda: gate)
    client = Client(client.path)
    statuses: list[int] = []

    def guess() -> None:
        statuses.append(client.request("POST", "/session", {"password": "wrong"})[0])

    guess()
    threads = [threading.Thread(target=guess) for _ in range(5)]
    for thread in threads:
        thread.start()
    until = time.monotonic() + 30
    while gate.waiting < 5 and time.monotonic() < until:
        threading.Event().wait(0.01)

    status, body, _ = client.request("POST", "/session", {"password": PASSWORD})
    assert (status, body["error"]["code"]) == (429, "too_many_requests")
    assert client.request("GET", "/me", cookie=cookie)[0] == 200
    assert statuses == [401]

    sleep.over.set()
    for thread in threads:
        thread.join(30)
    assert statuses == [401] * 6
    assert sleep.asked[0] == 0
    assert all(59 < seconds <= 60 for seconds in sleep.asked[1:])
    assert gate.waiting == 0


def test_tokens(client: Client, cookie: str) -> None:
    status, made, headers = client.request("POST", "/tokens", {"agent": "builder"}, cookie=cookie)
    assert status == 201
    assert headers["Cache-Control"] == "no-store"
    token = made.pop("token")
    assert re.fullmatch(r"arty_[\w-]{43}", token)
    second = client.token(cookie)
    assert client.rows("SELECT name FROM agents") == [("builder",)]

    listed = client.request("GET", "/tokens", cookie=cookie)[1]["tokens"]
    assert listed[0] == {**made, "last_used_at": None, "revoked_at": None}
    assert [entry["id"] for entry in listed] == [1, 2]

    assert client.request("GET", "/me", authorization=f"Bearer {token}")[0] == 200
    assert client.request("DELETE", "/tokens/1", cookie=cookie)[:2] == (204, None)
    assert client.request("GET", "/me", authorization=f"Bearer {token}")[0] == 401
    assert client.request("GET", "/me", authorization=f"Bearer {second}")[0] == 200

    listed = client.request("GET", "/tokens", cookie=cookie)[1]["tokens"]
    assert listed[0]["last_used_at"] and listed[0]["revoked_at"]
    assert listed[1]["revoked_at"] is None


def test_revoking_again_keeps_the_first_time(client: Client, cookie: str, token: str) -> None:
    client.rows("UPDATE tokens SET revoked_at = '2026-01-31T14:30:00Z'")
    assert client.request("DELETE", "/tokens/1", cookie=cookie)[0] == 204
    assert client.rows("SELECT revoked_at FROM tokens") == [("2026-01-31T14:30:00Z",)]


@pytest.mark.parametrize("token_id", ["2", "x", "-1", "1x", "\u0661", "9" * 30])
def test_revoking_an_unknown_token(client: Client, cookie: str, token: str, token_id: str) -> None:
    assert client.request("DELETE", f"/tokens/{token_id}", cookie=cookie)[0] == 404
    assert client.request("GET", "/me", authorization=f"Bearer {token}")[0] == 200


@pytest.mark.parametrize(
    "agent", ["", " ", " builder", "x" * 101, "a\nb", "a\u202eb", "\ud800", None, 7, ["builder"]]
)
def test_a_bad_agent_name(client: Client, cookie: str, agent: object) -> None:
    assert client.request("POST", "/tokens", {"agent": agent}, cookie=cookie)[0] == 422
    assert client.rows("SELECT * FROM agents") == []


def test_secrets_are_not_kept_or_logged(
    client: Client, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    caplog.set_level(logging.DEBUG)
    cookie = client.sign_in()
    token = client.token(cookie)
    secrets = (PASSWORD, cookie, token)
    answers = [
        client.request("GET", "/tokens", cookie=cookie),
        client.request("POST", "/session", {"password": PASSWORD + "x"}),
        client.request("POST", "/session", f'{{"password": "{PASSWORD}"'.encode()),
        client.request("GET", "/me", authorization=f"Basic {token}"),
        client.request("GET", "/tokens", authorization=f"Bearer {token}"),
    ]
    stored = b"".join(file.read_bytes() for file in client.path.parent.iterdir())
    client.path.unlink()
    broken = [
        client.request("POST", "/session", {"password": PASSWORD}),
        client.request("GET", "/me", cookie=cookie),
        client.request("GET", "/me", authorization=f"Bearer {token}"),
    ]
    assert [answer[0] for answer in broken] == [503] * 3
    assert "The database cannot be used" in caplog.text
    for secret in secrets:
        assert secret.encode() not in stored
        assert secret not in caplog.text
        assert secret not in repr(answers + broken)
