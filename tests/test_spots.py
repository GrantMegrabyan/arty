"""Comments on a file, its state and a spot, through the API."""

import sqlite3
from typing import Any

import pytest
from conftest import NO_SPOT, Api, Client

SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="{}" height="5"/>'
PAGE = {"index.html": "<!doctype html>One", "b.html": "<!doctype html>B", "app.js": "1"}
SET = {"before.svg": SVG.format(8), "more/after.svg": SVG.format(9)}
SPOT: dict[str, Any] = {"file": "before.svg", "x": 0.25, "y": 1}
PLACE: dict[str, Any] = {"file": "b.html", "place": "#settings"}


def publish(api: Api, doc: str, files: dict[str, str], base: int = 0, **more: Any) -> None:
    body = {"title": "Title", "files": files, "base": base, **more}
    assert api("PUT", f"/docs/{doc}", body)[0] in (200, 201)


@pytest.fixture(autouse=True)
def published(agent: Api) -> None:
    publish(agent, "page", PAGE)
    publish(agent, "set", SET)
    publish(agent, "text", SET, markdown="![Before](before.svg)")


def start(api: Api, doc: str, request_id: str = "1", version: int = 1, **spot: Any) -> Any:
    body = {"version": version, "body": "Why?", "request_id": request_id, **spot}
    return api("POST", f"/docs/{doc}/threads", body)


@pytest.mark.parametrize(
    ("doc", "spot"),
    [
        ("page", PLACE),
        ("page", {"file": "index.html"}),
        ("page", {"file": "app.js", "place": None}),
        ("page", {"file": "b.html", "place": "#/a?b=<%C3%A4>"}),
        ("page", {"file": "b.html", "place": "#" + "a" * 199}),
        ("set", SPOT),
        ("set", {"file": "more/after.svg", "x": 0, "y": 0.123456789}),
        ("set", {"file": "before.svg", "x": None, "y": None, "line": None}),
    ],
)
def test_a_comment_on_a_spot(agent: Api, owner: Api, doc: str, spot: dict[str, Any]) -> None:
    for writer, reader in ((owner, agent), (agent, owner)):
        status, thread = start(writer, doc, **spot)
        assert status == 201
        given = {name: spot.get(name) for name in NO_SPOT}
        assert thread["written_on"] == {"version": 1, "line": None, "quote": None} | given
        assert thread["now"] == {"state": "same", "line": None, "text": None, "selection": None}
        assert reader("GET", f"/threads/{thread['id']}")[1] == thread
        assert thread in reader("GET", f"/docs/{doc}")[1]["threads"]
        event = reader("GET", "/events")[1]["events"][-1]
        assert event["thread"]["written_on"] == thread["written_on"]
        assert event["thread"]["now"] == thread["now"]


@pytest.mark.parametrize(
    ("doc", "spot"),
    [
        *(("page", {"file": name}) for name in ("c.html", "B.html", "", 1, ["b.html"], "\ud800")),
        *(("page", {"file": name}) for name in ("/b.html", "../b.html", "b.html#x", "x" * 60000)),
        *(("page", {"file": "http://localhost/d/secret"}), ("page", {"file": "constructor"})),
        *(("page", {"file": "b.html", "place": place}) for place in ("", "settings", 1, "#a b")),
        *(("page", {"file": "b.html", "place": place}) for place in ("#a\n", "#\u202e", "#\x7f")),
        *(
            ("page", {"file": "b.html", "place": place})
            for place in ("#" + "a" * 200, ["#a"], "#ä")
        ),
        *(("page", {"place": "#a"}), ("page", {"file": "app.js", "place": "#a"})),
        *(("page", {"file": "b.html", "line": 1}), ("page", {"file": "b.html", "x": 0, "y": 0})),
        *(("page", PLACE | {"x": 0, "y": 0}), ("set", {"x": 0, "y": 0})),
        *(
            ("set", SPOT | {"x": x})
            for x in (None, -0.01, 1.01, True, "0.5", 10**400, float("nan"))
        ),
        *(("set", SPOT | {"y": y}) for y in (None, float("inf"), [0])),
        *(("set", SPOT | {"line": 1}), ("set", {"file": "before.svg", "place": "#a"})),
        *(("set", SPOT | {"version": 2}), ("text", SPOT), ("text", {"file": "before.svg"})),
    ],
)
def test_a_wrong_spot(client: Client, owner: Api, doc: str, spot: dict[str, Any]) -> None:
    before = client.everything()
    status, body = start(owner, doc, **spot)
    assert (status, body["error"]["code"]) == (422, "invalid")
    assert len(body["error"]["message"]) < 200
    assert client.everything() == before


def test_what_becomes_of_the_file(agent: Api, owner: Api) -> None:
    thread = start(owner, "set", **SPOT)[1]

    def state() -> tuple[str, int]:
        now = agent("GET", f"/threads/{thread['id']}")[1]
        assert now["written_on"] == thread["written_on"]
        return now["now"]["state"], owner("GET", "/docs/set")[1]["version"]

    changed = SET | {"before.svg": SVG.format(7)}
    versions = (changed, {"more/after.svg": SET["more/after.svg"]}, SET, changed)
    got = [state()]
    for base, files in enumerate(versions, 1):
        publish(agent, "set", files, base)
        got.append(state())
    assert got == [("same", 1), ("changed", 2), ("removed", 3), ("same", 4), ("changed", 5)]
    late = [start(agent, "set", f"v{n}", n, **SPOT)[1]["now"]["state"] for n in (1, 2, 5)]
    assert late == ["changed", "same", "same"]


def test_a_comment_outlives_the_files_it_is_on(agent: Api, owner: Api) -> None:
    thread = start(owner, "page", **PLACE)[1]
    publish(agent, "page", PAGE | {"index.html": "<!doctype html>Two"}, 1)
    assert owner("DELETE", "/docs/page/versions/1/files")[0] == 204
    assert agent("GET", f"/threads/{thread['id']}")[1]["now"]["state"] == "same"
    # A repeat still finds it, and a new comment has no file to be on.
    assert start(owner, "page", **PLACE)[1]["id"] == thread["id"]
    assert start(owner, "page", "2", **PLACE)[0] == 422
    assert start(owner, "page", "2")[0] == 201


def test_the_same_comment_on_another_spot(client: Client, owner: Api) -> None:
    first = start(owner, "set", **SPOT)
    assert start(owner, "set", **SPOT) == first
    before = client.everything()
    others = ({"x": 0.26}, {"y": 0}, {"x": None, "y": None}, {"file": "more/after.svg"})
    for other in others:
        assert start(owner, "set", **SPOT | other)[0] == 409
    assert start(owner, "set")[0] == 409
    assert client.everything() == before


def test_a_comment_without_a_spot_has_none(agent: Api, owner: Api) -> None:
    for doc in ("page", "set", "text"):
        thread = start(owner, doc, doc)[1]
        assert thread["written_on"] == {"version": 1, "line": None, "quote": None} | NO_SPOT
        assert thread["now"]["state"] == "document"


@pytest.mark.parametrize(
    "change",
    [
        *("file = NULL", "file_hash = NULL", "line = 1", "place = '#a'", "x = NULL", "y = NULL"),
        *("x = 1.1", "y = -1"),
    ],
)
def test_the_database_keeps_a_spot_whole(client: Client, owner: Api, change: str) -> None:
    start(owner, "set", **SPOT)
    with pytest.raises(sqlite3.IntegrityError):
        client.rows(f"UPDATE threads SET {change}")


def test_deleting_a_document_with_spots(client: Client, owner: Api) -> None:
    start(owner, "set", **SPOT)
    assert owner("DELETE", "/docs/set")[0] == 204
    assert client.rows("SELECT * FROM threads") == []
