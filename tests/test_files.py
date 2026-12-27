"""Uploads, and pages of several files."""

import threading
import time
from collections.abc import Callable, Mapping
from contextlib import closing
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from conftest import BASE_URL, Api, Client
from test_html import get

from arty import access, cli, db, files

INDEX = "<!doctype html><link rel=stylesheet href=style.css><a href=more/b.html>More</a>"
PNG = b"\x89PNG\r\n\x1a\n\x00\xff"
SECRET = b"only its uploader may read this"


def named(data: bytes) -> dict[str, str]:
    return {"sha256": sha256(data).hexdigest()}


def publish(
    api: Api, sent: Mapping[str, object], base: int = 0, doc: str = "app"
) -> tuple[int, Any]:
    body = {"title": "App", "files": {"index.html": INDEX, **sent}, "base": base}
    return api("PUT", f"/docs/{doc}", body)


def folder(owner: Api, doc: str = "app", version: int = 1) -> str:
    url = str(owner("GET", f"/docs/{doc}?version={version}")[1]["page_url"])
    return url.removesuffix("index.html")


def stored(client: Client) -> set[str]:
    return {row[0] for row in client.rows("SELECT hash FROM files")}


def age(client: Client, by: timedelta) -> None:
    client.rows(f"UPDATE uploads SET created_at = '{access.moment(by)}'")


@pytest.fixture
def other(client: Client, cookie: str) -> Api:
    return Api(client, authorization=f"Bearer {client.token(cookie, 'tester')}")


def test_text_and_uploads_mixed(client: Client, agent: Api, owner: Api) -> None:
    second = "<!doctype html><p>Größe".encode()
    assert agent.upload(PNG) == (204, None)
    assert owner.upload(second)[0] == agent.upload(second)[0] == 204
    sent = {"img/dot.png": named(PNG), "more/b.html": named(second), "js/a.js": "1", "d.json": "2"}
    status, made = publish(agent, {**sent, "style.css": "p {}", "pic.svg": "<svg/>"})
    assert (status, made["version"]) == (201, 1)
    doc = agent("GET", "/docs/app")[1]
    assert list(doc["files"])[:3] == ["index.html", "img/dot.png", "more/b.html"]
    assert doc["files"]["img/dot.png"] == named(PNG)
    assert [d["id"] for d in agent("GET", "/docs?q=größe")[1]["docs"]] == ["app"]
    own = folder(owner)
    for name, dest, media, body in (
        ("img/dot.png", "image", "image/png", PNG),
        ("js/a.js", "script", "text/javascript; charset=utf-8", b"1"),
        ("d.json", "json", "application/json; charset=utf-8", b"2"),
        ("style.css", "style", "text/css; charset=utf-8", b"p {}"),
        ("pic.svg", "image", "image/svg+xml; charset=utf-8", b"<svg/>"),
    ):
        status, served, headers = get(client, own + name, dest)
        assert (status, served, headers["Content-Type"]) == (200, body, media)
    status, served, headers = get(client, own + "more/b.html")
    assert served.startswith(b"<!doctype html><script>") and served.endswith("Größe".encode())
    assert headers["Content-Type"] == "text/html; charset=utf-8"


def test_every_file_has_the_headers_of_a_page(client: Client, agent: Api, owner: Api) -> None:
    sent = {f"a.{ending}": "x" for ending, kind in files.TYPES.items() if kind.text}
    assert publish(agent, sent)[0] == 201
    own = folder(owner)
    _, _, expected = get(client, own + "index.html")
    assert "sandbox allow-scripts allow-forms" in expected["Content-Security-Policy"]
    for name in sent:
        kind = files.type_of(name)
        assert kind
        status, _, headers = get(client, own + name, kind.wanted_as)
        assert status == 200
        assert headers["X-Content-Type-Options"] == "nosniff"
        for changing in ("Content-Type", "Content-Length"):
            headers[changing] = expected[changing]
        assert headers == expected


DESTS: list[str | None] = ["iframe", "image", "script", "style", "font", "json"]
DESTS += [*("document", "frame", "embed", "object", "empty", "worker", "serviceworker", ""), None]


@pytest.mark.parametrize("ending", files.TYPES)
def test_a_file_is_only_served_for_its_use(
    client: Client, agent: Api, owner: Api, ending: str
) -> None:
    assert agent.upload(PNG)[0] == 204
    name, kind = f"a.{ending}", files.TYPES[ending]
    assert publish(agent, {name: "x" if kind.text else named(PNG)})[0] == 201
    own = folder(owner)
    for dest in DESTS:
        status, _, headers = get(client, own + name, dest)
        if dest == "document":
            assert (status, headers["Location"]) == (303, f"{BASE_URL}/d/app?version=1")
        else:
            assert status == (200 if dest == kind.wanted_as else 403)
            assert status == 200 or headers["Content-Type"] == "application/json"


@pytest.mark.parametrize("output", ["raw", "download"])
def test_the_api_never_serves_a_file_as_what_it_is(
    client: Client, agent: Api, token: str, output: str
) -> None:
    assert agent.upload(PNG)[0] == 204
    sent = {f"x/a.{ending}": "x" for ending, kind in files.TYPES.items() if kind.text}
    publish(agent, {**sent, "x/dot.png": named(PNG)})
    for name in (*sent, "x/dot.png"):
        url = f"/docs/app?format={output}&file={name}"
        status, body, headers = client.request("GET", url, authorization=f"Bearer {token}")
        text = name in sent
        assert (status, body) == (200, b"x" if text else PNG)
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["Content-Type"] == (
            "text/plain; charset=utf-8" if text else "application/octet-stream"
        )
        attached = f'attachment; filename="{name.removeprefix("x/")}"'
        assert headers.get("Content-Disposition") == (
            attached if output == "download" or not text else None
        )


@pytest.mark.parametrize(
    "name",
    [
        *("a", "a.", "a.exe", "a.htm", "a.HTML", "A.js", "ä.js", "a b.js", "a.js ", "a%2e.js"),
        *("/a.js", "a/", "a//b.js", "./a.js", "../a.js", "a/../b.js", "a/./b.js", ".."),
        *("a\\b.js", "a.js\n", 'a".js', "a.js/b", "html", "x/html", "a" * 198 + ".js"),
    ],
)
def test_bad_names(client: Client, agent: Api, name: str) -> None:
    status, body = publish(agent, {name: "x"})
    assert (status, body["error"]["code"]) == (422, "invalid")
    assert client.rows("SELECT * FROM docs") == []


def test_good_names(client: Client, agent: Api, owner: Api) -> None:
    names = ["a_b-c.min.js", "a/b/c/d.js", ".js", "...js", "a" * 197 + ".js", "a.js/b.js", "a.js"]
    assert publish(agent, {name: name for name in names})[0] == 201
    for name in names:
        assert get(client, folder(owner) + name, "script")[1] == name.encode()


@pytest.mark.parametrize(
    ("file_hash", "status"),
    [("0" * 64, 422), ("0" * 63, 422), (sha256(b"x").hexdigest().upper(), 422), ("..", 422)],
)
def test_an_upload_must_match_its_hash(
    client: Client, agent: Api, file_hash: str, status: int
) -> None:
    assert agent.upload(b"x", file_hash)[0] == status
    assert not stored(client)


def test_only_the_hash_check_stops_a_false_file(
    client: Client, agent: Api, other: Api, owner: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whoever is first could put other bytes under the hash of somebody's file."""
    good, evil = b"good()", b"evil()"
    file_hash = sha256(good).hexdigest()
    assert other.upload(evil, file_hash)[0] == 422
    with monkeypatch.context() as off:
        off.setattr(files, "matches", lambda *_: True)
        assert other.upload(evil, file_hash)[0] == 204
    assert agent.upload(good)[0] == 204
    publish(agent, {"a.js": named(good)})
    assert get(client, folder(owner) + "a.js", "script")[1] == evil


def test_the_body_of_an_upload(client: Client, agent: Api, token: str) -> None:
    path = f"/files/{sha256(b'x').hexdigest()}"
    assert client.request("PUT", path, b"x", authorization=f"Bearer {token}")[0] == 400
    assert agent.upload(b"")[0] == 204
    assert agent.upload(b"x" * files.MAX_FILE)[0] == 204
    assert agent.upload(b"x" * (files.MAX_FILE + 1))[0] == 413
    for route in ("/files", path + "/x"):
        assert agent("PUT", route, {})[0] == 404
    assert agent("GET", path)[0] == 404


def test_a_hash_alone_reads_nothing(
    client: Client, agent: Api, other: Api, owner: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert agent.upload(SECRET)[0] == 204
    sent = {"a.js": named(SECRET)}
    before = client.everything()[4:]
    for caller in (other, owner):
        status, body = publish(caller, sent)
        assert (status, body["error"]["missing"]) == (422, ["a.js"])
        unknown = publish(caller, {"a.js": named(b"nobody has this")})
        assert (status, body) == unknown
    assert client.everything()[4:] == before
    with monkeypatch.context() as off:
        off.setattr(files, "SEEN", "SELECT EXISTS (SELECT 1 FROM files WHERE hash = ?1), ?2, ?3")
        assert publish(other, sent, doc="stolen")[0] == 201
    assert other("GET", "/docs/stolen?format=raw&file=a.js")[1] == SECRET


def test_an_upload_does_not_tell_who_else_has_the_file(agent: Api, other: Api) -> None:
    assert agent.upload(SECRET) == other.upload(SECRET) == agent.upload(SECRET)


def test_a_published_file_can_be_named_by_all(agent: Api, other: Api, owner: Api) -> None:
    agent.upload(SECRET)
    publish(agent, {"a.js": named(SECRET)})
    assert publish(other, {"b.js": named(SECRET)}, doc="second")[0] == 201
    assert owner("DELETE", "/docs/app")[0] == 204
    assert publish(other, {"c.js": named(SECRET)}, base=1, doc="second")[0] == 200
    assert owner("DELETE", "/docs/second")[0] == 204
    assert publish(agent, {"a.js": named(SECRET)})[0] == 422


def test_a_key_opens_only_the_files_of_its_version(
    client: Client, agent: Api, owner: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    publish(agent, {"one.js": "1"})
    publish(agent, {"two.js": "2"}, 1)
    publish(agent, {"other.js": "3"}, doc="other")
    agent.upload(SECRET)
    first = folder(owner)
    assert get(client, first + "one.js", "script")[0] == 200
    for name in ("two.js", "other.js", named(SECRET)["sha256"], "x/../one.js"):
        assert get(client, first + name, "script")[0] in (403, 404)
    changed = first.replace("app.1.", "app.2.")
    assert get(client, changed + "two.js", "script")[0] == 404
    monkeypatch.setattr("hmac.compare_digest", lambda *_: True)
    assert get(client, changed + "two.js", "script")[0] == 200


def test_repeats_and_order(client: Client, agent: Api) -> None:
    agent.upload(PNG)
    assert publish(agent, {"a.png": named(PNG), "a.js": "1"})[1]["version"] == 1
    before = client.everything()
    assert publish(agent, {"a.js": named(b"1"), "a.png": named(PNG)}, 7)[1]["version"] == 1
    assert client.everything() == before
    assert publish(agent, {"a.png": named(PNG)}, 1)[1]["version"] == 2
    assert publish(agent, {"b.js": "1", "a.png": named(PNG)}, 2)[1]["version"] == 3


def test_limits_of_a_version(client: Client, agent: Api) -> None:
    many: dict[str, object] = {f"{n}.js": "x" for n in range(files.MAX_FILES)}
    assert publish(agent, many)[0] == 422
    many.popitem()
    assert publish(agent, many)[0] == 201
    assert publish(agent, {"a.js": "x" * (files.MAX_TEXT + 1)}, doc="b")[0] == 413
    large = b"x" * files.MAX_FILE
    agent.upload(large)
    six: dict[str, object] = {f"{n}.png": named(large) for n in range(6)}
    before = client.everything()
    status, body = publish(agent, six, doc="b")
    assert (status, body["error"]["code"]) == (413, "too_large")
    assert client.everything() == before
    six.popitem()
    assert publish(agent, six, doc="b")[0] == 201


def test_html_must_be_utf_8(client: Client, agent: Api) -> None:
    page = "<!doctype html><script>1</script>".encode("utf-16")
    agent.upload(page)
    before = client.everything()
    status, body = publish(agent, {"b.html": named(page)})
    assert (status, body["error"]["message"]) == (422, "b.html must be UTF-8.")
    assert client.everything() == before


def at_once(count: int, act: Callable[[int], object]) -> list[Any]:
    answers: list[Any] = [None] * count
    start = threading.Barrier(count)

    def run(n: int) -> None:
        start.wait()
        answers[n] = act(n)

    threads = [threading.Thread(target=run, args=(n,)) for n in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return answers


def test_many_uploads_at_once_stay_under_the_limit(
    client: Client, agent: Api, other: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    size = 100_000
    monkeypatch.setattr(files, "MAX_ALL", 5 * (size + files.ROW + files.ENTRY) + 1)

    def send(n: int) -> int:
        return (agent, other)[n % 2].upload(bytes([n]) * size)[0]

    assert sorted(at_once(16, send)) == [204] * 5 + [507] * 11
    assert len(stored(client)) == 5
    assert client.path.stat().st_size < 6 * (size + files.ROW) + 200_000
    monkeypatch.setattr(files, "used", lambda _: 0)
    assert at_once(16, send) == [204] * 16


def used(client: Client) -> int:
    with closing(db.connect(client.path)) as connection:
        return files.used(connection)


@pytest.mark.parametrize("what", ["1 byte", "a page", "over a page", "names", "search", "claims"])
def test_all_that_files_take_is_counted(
    client: Client, agent: Api, other: Api, cookie: str, what: str
) -> None:
    """The database may not grow by more than what counts towards the limit."""
    size = {"1 byte": 1, "a page": 4000, "over a page": 4100}.get(what)
    text = "\u0130" * 200_000
    names = {f"{n:0197}.js": "x" for n in range(99)}
    publish(agent, {}, doc="d" * 80)
    if what == "claims":
        agent.upload(PNG)
    counted, before = used(client), client.path.stat().st_size
    for n in range(12):
        if size:
            for m in range(30):
                assert agent.upload(b"%04d" % (n * 30 + m) + b"x" * (size - 4))[0] == 204
        elif what == "names":
            body = {"title": f"{n}", "files": {"index.html": INDEX, **names}, "base": n + 1}
            assert agent("PUT", f"/docs/{'d' * 80}", body)[0] == 200
        elif what == "search":
            assert publish(agent, {"b.html": text}, doc=f"d{n}")[0] == 201
        else:
            for m in range(20):
                token = client.token(cookie, f"agent {n} {m}")
                assert Api(client, authorization=f"Bearer {token}").upload(PNG)[0] == 204
    grown = client.path.stat().st_size - before
    # The tokens and the versions themselves are no files, and SQLite takes whole pages.
    assert 0 < grown <= used(client) - counted + 40_000


def test_dropping_gives_back_the_room_of_the_names(
    client: Client, agent: Api, owner: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    names = {f"{n}.js": "x" for n in range(99)}
    for base in range(3):
        body = {"title": f"{base}", "files": {"index.html": INDEX, **names}, "base": base}
        assert agent("PUT", "/docs/app", body)[0] in (200, 201)
    monkeypatch.setattr(files, "MAX_ALL", used(client))
    body = {"title": "3", "files": {"index.html": INDEX, **names}, "base": 3}
    assert agent("PUT", "/docs/app", body)[0] == 507
    assert owner("DELETE", "/docs/app/versions/1/files")[0] == 204
    assert agent("PUT", "/docs/app", body)[0] == 200
    assert agent("PUT", "/docs/app", {**body, "title": "4", "base": 4})[0] == 507


def test_the_text_for_the_search_counts_as_it_is_stored(
    client: Client, agent: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = "\u0130" * 100_000
    monkeypatch.setattr(files, "MAX_ALL", used(client) + 450_000)
    assert len(text.encode()) == 200_000 and len(text.casefold().encode()) == 300_000
    assert publish(agent, {"b.html": text})[0] == 507
    monkeypatch.setattr(files, "MAX_ALL", used(client) + 520_000)
    assert publish(agent, {"b.html": text})[0] == 201


def test_the_limit_holds_for_publishing(
    client: Client, agent: Api, owner: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = "x" * 100_000
    agent.publish("before", "Markdown")
    publish(agent, {"a.js": text})
    monkeypatch.setattr(files, "MAX_ALL", used(client) + files.ENTRY)
    before = client.everything()
    status, body = publish(agent, {"a.js": text + "y"}, 1)
    assert (status, body["error"]["code"]) == (507, "full")
    # The search keeps its own copy of a page, so one upload may not fill the disk many times.
    assert publish(agent, {"b.html": "z"}, 1)[0] == 507
    assert publish(agent, {}, doc="copy")[0] == 507
    assert client.everything() == before
    assert publish(agent, {"a.js": text}, 1)[1]["version"] == 1
    assert publish(agent, {}, 1)[1]["version"] == 2
    assert agent.publish("before", "Still works", 1)[0] == 200
    assert owner("DELETE", "/docs/app/versions/1/files")[0] == 204
    assert publish(agent, {"a.js": text[:-1000]}, 2)[0] == 200


def test_unused_uploads_go_after_a_day(client: Client, agent: Api, other: Api) -> None:
    for data in (b"used", b"unused"):
        agent.upload(data)
    publish(agent, {"a.js": named(b"used")})
    age(client, timedelta(hours=23))
    with closing(db.connect(client.path)) as connection:
        files.sweep(connection)
        assert named(b"unused")["sha256"] in stored(client)
        other.upload(b"unused")
        client.rows(
            f"UPDATE uploads SET created_at = '{access.moment(timedelta(hours=24))}'"
            " WHERE agent_id = 1"
        )
        files.sweep(connection)
        assert publish(agent, {"b.js": named(b"unused")}, 1)[0] == 422
        assert named(b"unused")["sha256"] in stored(client)
        age(client, timedelta(hours=24))
        files.sweep(connection)
    assert stored(client) == {sha256(INDEX.encode()).hexdigest(), sha256(b"used").hexdigest()}
    assert client.rows("SELECT * FROM uploads") == []


@pytest.mark.parametrize("write", ["upload", "publish"])
def test_a_write_removes_what_is_unused(client: Client, agent: Api, write: str) -> None:
    agent.upload(b"unused")
    age(client, timedelta(days=2))
    assert (agent.upload(b"new") if write == "upload" else publish(agent, {}))[0] in (201, 204)
    assert named(b"unused")["sha256"] not in stored(client)


def test_the_server_removes_what_is_unused_by_itself(
    client: Client, agent: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.upload(b"unused")
    age(client, timedelta(days=2))
    rounds: list[int] = []

    def sleep(seconds: int) -> None:
        rounds.append(seconds)
        if len(rounds) == 2:
            raise KeyboardInterrupt

    broken: list[Path] = []
    connect = db.connect

    def once_broken(path: Path) -> Any:
        broken.append(path)
        return connect(path if len(broken) > 1 else path / "missing")

    monkeypatch.setattr(time, "sleep", sleep)
    monkeypatch.setattr(db, "connect", once_broken)
    with pytest.raises(KeyboardInterrupt):
        cli.keep_sweeping(client.path)
    monkeypatch.undo()
    assert rounds == [3600, 3600] and not stored(client)


def test_dropping_the_files_of_an_old_version(client: Client, agent: Api, owner: Api) -> None:
    publish(agent, {"old.js": "old", "both.js": "both"})
    comment = {"version": 1, "body": "Good", "request_id": "1"}
    thread = owner("POST", "/docs/app/threads", comment)[1]["id"]
    publish(agent, {"both.js": "both"}, 1)
    own, versions = folder(owner), agent("GET", "/docs/app/versions")[1]
    for _ in range(2):
        assert owner("DELETE", "/docs/app/versions/1/files") == (204, None)
    assert stored(client) == {sha256(t).hexdigest() for t in (INDEX.encode(), b"both")}
    assert get(client, own + "both.js", "script")[0] == 404
    assert agent("GET", "/docs/app/versions")[1] == versions
    doc = owner("GET", "/docs/app?version=1")[1]
    assert (doc["kind"], doc["files"]) == ("page", {}) and "page_url" not in doc
    assert [t["id"] for t in doc["threads"]] == [thread]
    assert owner("GET", "/docs/app?version=1&format=raw")[0] == 404
    assert get(client, folder(owner, version=2) + "both.js", "script")[0] == 200
    events = owner("GET", "/events")[1]["events"]
    [dropped] = [event for event in events if event["type"] == "files_dropped"]
    assert (dropped["version"], dropped["doc"]["id"]) == (1, "app")


def test_what_cannot_be_dropped(client: Client, agent: Api, owner: Api) -> None:
    publish(agent, {})
    agent.publish("text")
    agent.publish("text", "New", 1)
    before = client.everything()
    for path, status in {
        "app/versions/1": 422,
        "text/versions/1": 422,
        "app/versions/2": 404,
        "app/versions/x": 404,
        "none/versions/1": 404,
    }.items():
        assert owner("DELETE", f"/docs/{path}/files")[0] == status
    assert client.everything() == before


def test_a_deletion_keeps_the_uploads_of_others(
    client: Client, agent: Api, other: Api, owner: Api
) -> None:
    for caller in (agent, other):
        caller.upload(SECRET)
    publish(agent, {"a.js": named(SECRET)})
    assert owner("DELETE", "/docs/app")[0] == 204
    assert stored(client) == {named(SECRET)["sha256"]}
    assert publish(agent, {"a.js": named(SECRET)})[0] == 422
    assert publish(other, {"a.js": named(SECRET)})[0] == 201


def test_an_upload_and_its_use_at_once(client: Client, agent: Api, owner: Api) -> None:
    """Whatever the order, no version is left with a file that is gone."""
    data = b"shared"

    def act(n: int) -> int:
        if n % 3 == 2:
            return int(owner("DELETE", "/docs/d0")[0])
        agent.upload(data)
        return publish(agent, {"a.js": named(data)}, doc=f"d{n // 3 * 3}")[0]

    assert set(at_once(9, act)) <= {200, 201, 204, 404, 409, 422}
    with closing(db.connect(client.path)) as connection:
        assert not connection.execute("PRAGMA foreign_key_check").fetchall()
