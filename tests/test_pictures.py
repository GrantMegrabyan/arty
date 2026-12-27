"""Pictures of a Markdown document and picture sets: publishing, reading, and who gets a file."""

from hashlib import sha256
from typing import Any

import pytest
from conftest import BASE_URL, Api, Client

from arty import access, files

PNG, GIF = b"\x89PNG before", b"GIF89a after"
SVG = '<svg xmlns="http://www.w3.org/2000/svg"/>'
TEXT = "# Report\n\n![Before](before.png)\n\n![Elsewhere](https://example.org/before.png)\n"


def named(api: Api, data: bytes) -> dict[str, str]:
    assert api.upload(data)[0] == 204
    return {"sha256": sha256(data).hexdigest()}


def put(
    api: Api, sent: object, base: int = 0, doc: str = "set", markdown: str | None = None
) -> tuple[int, Any]:
    more = {} if markdown is None else {"markdown": markdown}
    return api("PUT", f"/docs/{doc}", {"title": "Pictures", "files": sent, "base": base, **more})


def get(
    client: Client, path: str, dest: str | None = "image", **given: str
) -> tuple[int, bytes, dict[str, str]]:
    started: list[Any] = []
    environ = {"REQUEST_METHOD": "GET", "PATH_INFO": path, **given}
    if dest is not None:
        environ["HTTP_SEC_FETCH_DEST"] = dest
    body = b"".join(client.app(environ, lambda *a: started.extend(a)))  # type: ignore[arg-type]
    return int(started[0][:3]), body, dict(started[1])


def at(data: bytes | str, name: str, doc: str = "set", version: int = 1) -> str:
    data = data.encode() if isinstance(data, str) else data
    return f"/picture/{doc}/{version}/{files.digest(data)}/{name}"


def signed_in(cookie: str) -> dict[str, str]:
    return {"HTTP_COOKIE": f"{access.COOKIE}={cookie}"}


def test_a_picture_set(client: Client, agent: Api, owner: Api) -> None:
    sent = {"b.png": named(agent, PNG), "a.gif": named(agent, GIF), "c/d.svg": SVG}
    status, made = put(agent, sent)
    assert (status, made["version"], made["url"]) == (201, 1, f"{BASE_URL}/d/set")
    for caller in (agent, owner):
        doc = caller("GET", "/docs/set?html=1")[1]
        assert (doc["kind"], doc["markdown"], doc["html"]) == ("pictures", "", "")
        assert list(doc["files"]) == ["b.png", "a.gif", "c/d.svg"]
        assert doc["files"]["b.png"] == sent["b.png"] and "page_url" not in doc
    assert client.rows("SELECT type, version FROM events") == [("published", 1)]


def test_the_order_of_a_set_counts(client: Client, agent: Api) -> None:
    first, second = named(agent, PNG), named(agent, GIF)
    assert put(agent, {"a.png": first, "b.gif": second})[1]["version"] == 1
    before = client.everything()
    assert put(agent, {"a.png": first, "b.gif": second})[1]["version"] == 1
    assert client.everything() == before
    assert put(agent, {"b.gif": second, "a.png": first}, 1)[1]["version"] == 2
    assert list(agent("GET", "/docs/set")[1]["files"]) == ["b.gif", "a.png"]


def test_pictures_beside_markdown(client: Client, agent: Api, owner: Api) -> None:
    assert put(agent, {"before.png": named(agent, PNG)}, markdown=TEXT)[0] == 201
    comment = {"version": 1, "line": 3, "body": "Darker", "request_id": "1"}
    thread = owner("POST", "/docs/set/threads", comment)[1]["id"]
    doc = owner("GET", "/docs/set?html=1")[1]
    assert (doc["kind"], doc["markdown"], list(doc["files"])) == ("markdown", TEXT, ["before.png"])
    assert f'<img src="{at(PNG, "before.png")}" alt="Before">' in doc["html"]
    assert '<a href="https://example.org/before.png" rel="noopener noreferrer">' in doc["html"]
    assert client.rows("SELECT search_bytes FROM docs") == [(0,)]
    assert put(agent, {"before.png": named(agent, GIF)}, 1, markdown=TEXT)[1]["threads"] == {
        **{"kept": [thread], "changed": [], "removed": []}
    }
    again = put(agent, {"before.png": named(agent, GIF)}, 0, markdown=TEXT)
    assert (again[0], again[1]["version"]) == (200, 2)
    status, body = agent.client.request("GET", "/docs/set?format=raw", **agent.credential)[:2]
    assert (status, body) == (200, TEXT.encode())


def test_a_markdown_document_can_gain_and_lose_pictures(agent: Api) -> None:
    agent.publish("text", TEXT)
    assert "files" not in agent("GET", "/docs/text")[1]
    assert put(agent, {"before.png": named(agent, PNG)}, 1, "text", markdown=TEXT)[0] == 200
    assert put(agent, {}, 2, "text", markdown=TEXT)[1]["version"] == 3
    assert "files" not in agent("GET", "/docs/text")[1]
    assert agent.publish("text", TEXT, 0, "Pictures")[1]["version"] == 3


def test_a_name_in_a_comment_or_a_link_shows_no_picture(agent: Api, owner: Api) -> None:
    text = "[x](before.png) ![y](/picture/other/1/before.png) ![z](./before.png)"
    assert put(agent, {"before.png": named(agent, PNG)}, markdown=text)[0] == 201
    comment = {"version": 1, "body": "![x](before.png)", "request_id": "1"}
    assert owner("POST", "/docs/set/threads", comment)[0] == 201
    doc = owner("GET", "/docs/set?html=1")[1]
    assert "<img" not in doc["html"]
    assert "<img" not in doc["threads"][0]["comments"][0]["html"]


@pytest.mark.parametrize(
    ("sent", "markdown"),
    [
        ({}, None),
        ({"a.svg": SVG, "a.css": "x"}, None),
        ({"a.svg": SVG, "a.html": "x"}, None),
        ({"index.html": "x"}, "Text"),
        ({"a.svg": SVG, "a.js": "x"}, "Text"),
        ({"a.png": "text"}, None),
        ({"A.svg": SVG}, None),
        ([], "Text"),
        (None, "Text"),
    ],
)
def test_bad_files(client: Client, agent: Api, sent: object, markdown: str | None) -> None:
    assert put(agent, sent, markdown=markdown)[0] == 422
    assert client.rows("SELECT * FROM docs") == []


def test_each_kind_stays_what_it_is(client: Client, agent: Api) -> None:
    bodies: dict[str, dict[str, object]] = {
        "text": {"markdown": "Text", "files": {"a.svg": SVG}},
        "page": {"files": {"index.html": "x", "a.svg": SVG}},
        "set": {"files": {"a.svg": SVG}},
    }
    for doc, body in bodies.items():
        assert agent("PUT", f"/docs/{doc}", {"title": "T", "base": 0, **body})[0] == 201
    before = client.everything()
    for doc in bodies:
        for other, body in bodies.items():
            status = agent("PUT", f"/docs/{doc}", {"title": "T", "base": 1, **body})[0]
            assert status == (200 if doc == other else 422)
    assert client.everything() == before


def test_a_picture_is_for_the_owner_in_an_image(client: Client, agent: Api, cookie: str) -> None:
    put(agent, {"a.png": named(agent, PNG)})
    status, body, headers = get(client, at(PNG, "a.png"), **signed_in(cookie))
    assert (status, body, headers["Content-Type"]) == (200, PNG, "image/png")
    assert headers["Cross-Origin-Resource-Policy"] == "same-origin"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Cache-Control"] == "no-store"
    policy = headers["Content-Security-Policy"]
    assert policy.startswith("default-src 'none'; ") and policy.endswith("; sandbox")
    assert "Access-Control-Allow-Origin" not in headers


@pytest.mark.parametrize("ending", ["svg", "png", "jpg", "webp", "gif"])
@pytest.mark.parametrize(
    "dest", [None, "", "iframe", "frame", "embed", "object", "script", "style", "worker"]
)
def test_no_other_use(
    client: Client, agent: Api, cookie: str, ending: str, dest: str | None
) -> None:
    put(agent, {f"a.{ending}": named(agent, SVG.encode())})
    path = at(SVG, f"a.{ending}")
    assert get(client, path, **signed_in(cookie))[0] == 200
    status, body, headers = get(client, path, dest, **signed_in(cookie))
    assert (status, headers["Content-Type"], b"svg" in body) == (403, "application/json", False)
    status, body, headers = get(client, path, "document", **signed_in(cookie))
    assert (status, body, headers["Location"]) == (303, b"", f"{BASE_URL}/d/set?version=1")


def test_saving_a_picture_from_the_menu(client: Client, agent: Api, cookie: str) -> None:
    put(agent, {"a/b.svg": SVG})
    path = at(SVG, "a/b.svg")
    status, body, headers = get(client, path, "empty", **signed_in(cookie))
    assert (status, body) == (200, SVG.encode())
    assert headers["Content-Type"] == "application/octet-stream"
    assert headers["Content-Disposition"] == 'attachment; filename="b.svg"'
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert get(client, path, "empty")[0] == 401


def test_nobody_else_reads_a_picture(
    client: Client, agent: Api, owner: Api, token: str, cookie: str
) -> None:
    put(agent, {"a.png": named(agent, PNG)})
    path = at(PNG, "a.png")
    for given in ({}, signed_in("wrong"), {"HTTP_AUTHORIZATION": "Bearer wrong"}):
        status, body, _ = get(client, path, **given)
        assert status == 401 and PNG not in body
    assert get(client, path, HTTP_AUTHORIZATION=f"Bearer {token}")[0] == 403
    raw = "/docs/set?format=raw&file=a.png"
    assert client.request("GET", raw)[0] == 401
    status, body, headers = client.request("GET", raw, authorization=f"Bearer {token}")
    assert (status, body) == (200, PNG)
    assert headers["Content-Type"] == "application/octet-stream"
    assert headers["Content-Disposition"] == 'attachment; filename="a.png"'
    owner("DELETE", "/session")
    assert get(client, path, **signed_in(cookie))[0] == 401


@pytest.mark.parametrize(
    "path",
    [
        *("", "set", "set/1", "set/1/HASH", "set/1/HASH/", "set/2/HASH/a.png", "set/x/HASH/a.png"),
        *("set/1/HASH/b.png", "no/1/HASH/a.png", "set/1/HASH/../a.png", "SET/1/HASH/a.png"),
        *("set/1/HASH/a.css", "/evil.example.com/1/HASH/a.png", "set/1/a.png", "set/1/x/a.png"),
        *("set/1/" + "0" * 64 + "/a.png", "set/" + "9" * 30 + "/HASH/a.png"),
    ],
)
def test_an_address_of_no_picture(client: Client, agent: Api, cookie: str, path: str) -> None:
    put(agent, {"a.png": named(agent, PNG)})
    path = path.replace("HASH", files.digest(PNG))
    assert get(client, f"/picture/{path}", **signed_in(cookie))[0] == 404


def test_an_id_used_again_does_not_show_its_new_pictures_as_the_old_ones(
    client: Client, agent: Api, owner: Api, cookie: str
) -> None:
    put(agent, {"a.png": named(agent, PNG)})
    old, saved = at(PNG, "a.png"), "/docs/set?version=1&format=download&file=a.png&sha256="
    assert owner("GET", saved + files.digest(PNG)) == (200, PNG)
    assert owner("DELETE", "/docs/set")[0] == 204
    put(agent, {"a.png": named(agent, GIF)})
    for dest in ("image", "empty"):
        assert get(client, old, dest, **signed_in(cookie))[0] == 404
    assert owner("GET", saved + files.digest(PNG))[0] == 404
    assert owner("GET", saved + files.digest(GIF)) == (200, GIF)
    assert get(client, at(GIF, "a.png"), **signed_in(cookie))[1] == GIF


def test_a_set_has_no_source(agent: Api) -> None:
    put(agent, {"a.svg": SVG})
    assert agent("GET", "/docs/set?format=raw")[0] == 400
    assert agent("GET", "/docs/set?format=raw&file=b.svg")[0] == 404
    status, body, headers = agent.client.request(
        "GET", "/docs/set?format=raw&file=a.svg", **agent.credential
    )
    assert (status, body) == (200, SVG.encode())
    assert headers["Content-Type"] == "text/plain; charset=utf-8"


@pytest.mark.parametrize("markdown", [None, TEXT])
def test_dropping_the_pictures_of_an_old_version(
    client: Client, agent: Api, owner: Api, cookie: str, markdown: str | None
) -> None:
    put(agent, {"before.png": named(agent, PNG)}, markdown=markdown)
    comment = {"version": 1, "body": "Good", "request_id": "1"}
    owner("POST", "/docs/set/threads", comment)
    assert owner("DELETE", "/docs/set/versions/1/files")[0] == 422
    put(agent, {"before.png": named(agent, GIF)}, 1, markdown=markdown)
    for _ in range(2):
        assert owner("DELETE", "/docs/set/versions/1/files")[0] == 204
    assert client.rows("SELECT data FROM files") == [(GIF,)]
    assert get(client, at(PNG, "before.png"), **signed_in(cookie))[0] == 404
    doc = owner("GET", "/docs/set?version=1&html=1")[1]
    assert (doc["files"], "<img" in doc["html"], len(doc["threads"])) == ({}, False, 1)
    dropped = [e for e in owner("GET", "/events")[1]["events"] if e["type"] == "files_dropped"]
    assert [e["version"] for e in dropped] == [1]


def test_the_limits_hold_for_pictures(
    client: Client, agent: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(files, "MAX_VERSION", len(PNG))
    for markdown in (None, "Text"):
        both = {"a.png": named(agent, PNG), "b.gif": named(agent, GIF)}
        assert put(agent, both, markdown=markdown)[0] == 413
        many = {f"{n}.svg": SVG for n in range(files.MAX_FILES + 1)}
        assert put(agent, many, markdown=markdown)[0] == 422
    assert client.rows("SELECT * FROM docs") == []
    monkeypatch.undo()
    [(room,)] = client.rows(files.USED)
    monkeypatch.setattr(files, "MAX_ALL", room)
    for markdown in (None, "Text"):
        assert put(agent, {"a.svg": SVG}, markdown=markdown)[0] == 507


def test_a_file_must_be_uploaded_first(agent: Api) -> None:
    unknown = {"sha256": sha256(b"unknown").hexdigest()}
    status, body = put(agent, {"a.png": unknown}, markdown="Text")
    assert (status, body["error"]["missing"]) == (422, ["a.png"])
