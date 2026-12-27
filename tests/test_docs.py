import json
import re
import sqlite3
import threading
from typing import Any

import pytest
from conftest import AGENT, PERSON, Api, Client

from arty import access, docs
from arty.app import MAX_BODY, MAX_DOCUMENT_BODY

NOTHING_MOVED: dict[str, list[str]] = {"kept": [], "changed": [], "removed": []}


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    times = [f"2026-01-31T14:30:{second:02}Z" for second in range(60)]
    monkeypatch.setattr(docs, "moment", lambda: times.pop(0))
    return times


def ids(answer: tuple[int, Any]) -> list[str]:
    assert answer[0] == 200
    return [doc["id"] for doc in answer[1]["docs"]]


def test_publishing_and_updating(agent: Api, owner: Api, clock: list[str]) -> None:
    url = "https://docs.example.com/d/cache-design"
    published = {"id": "cache-design", "url": url, "threads": NOTHING_MOVED}
    made = agent.publish("cache-design", "# One", 0, "First")
    assert made == (201, {**published, "version": 1})
    updated = owner.publish("cache-design", "# Two", 1, "Second")
    assert updated == (200, {**published, "version": 2})

    latest = {
        "id": "cache-design",
        "title": "Second",
        "kind": "markdown",
        "url": url,
        "version": 2,
        "latest": 2,
        "by": PERSON,
        "at": "2026-01-31T14:30:01Z",
        "markdown": "# Two",
        "threads": [],
    }
    first = {
        **latest,
        "title": "First",
        "version": 1,
        "by": AGENT,
        "at": "2026-01-31T14:30:00Z",
        "markdown": "# One",
    }
    for caller in (agent, owner):
        assert caller("GET", "/docs/cache-design") == (200, latest)
        assert caller("GET", "/docs/cache-design?version=2&html=0") == (200, latest)
        assert caller("GET", "/docs/cache-design?version=1") == (200, first)
        assert caller("GET", "/docs/cache-design?html=1") == (
            200,
            {**latest, "html": '<h1 data-line="1">Two</h1>\n'},
        )
        assert caller("GET", "/docs/cache-design/versions") == (
            200,
            {
                "versions": [
                    {"n": 2, "title": "Second", "by": PERSON, "at": "2026-01-31T14:30:01Z"},
                    {"n": 1, "title": "First", "by": AGENT, "at": "2026-01-31T14:30:00Z"},
                ]
            },
        )
        assert caller("GET", "/docs") == (
            200,
            {
                "docs": [
                    {
                        "id": "cache-design",
                        "title": "Second",
                        "version": 2,
                        "updated_at": "2026-01-31T14:30:01Z",
                        "by": PERSON,
                        "url": url,
                        "open": 0,
                        "waiting_for_you": 0,
                    }
                ],
                "next": None,
            },
        )


def test_the_base_must_be_the_latest(client: Client, agent: Api) -> None:
    status, body = agent.publish("a", base=1)
    assert (status, body["error"]["code"], body["error"]["latest"]) == (409, "conflict", 0)
    agent.publish("a", "One", 0)
    agent.publish("a", "Two", 1)
    before = client.everything()
    for base in (0, 1, 3, 10**30):
        status, body = agent.publish("a", "Three", base)
        assert (status, body["error"]["code"], body["error"]["latest"]) == (409, "conflict", 2)
    assert client.everything() == before


def test_repeating_a_request_changes_nothing(client: Client, agent: Api, owner: Api) -> None:
    assert agent.publish("a", "One", 0)[0] == 201
    before = client.everything()
    for caller in (agent, owner):
        for base in (0, 1, 7):
            status, body = caller.publish("a", "One", base)
            assert (status, body["version"]) == (200, 1)
    assert client.everything() == before
    assert agent.publish("a", "One", 1, "Another title")[1]["version"] == 2
    assert agent.publish("a", "One", 2)[1]["version"] == 3


def test_one_of_two_simultaneous_updates_wins(client: Client, agent: Api) -> None:
    agent.publish("a", "One", 0)
    statuses: list[int] = []
    start = threading.Barrier(6)

    def update(n: int) -> None:
        start.wait(30)
        statuses.append(agent.publish("a", f"Text {n}", 1)[0])

    threads = [threading.Thread(target=update, args=(n,)) for n in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(statuses) == [200] + [409] * 5
    assert client.rows("SELECT count(*) FROM versions") == [(2,)]


def test_the_author_comes_from_the_credential(client: Client, agent: Api) -> None:
    body = {"title": "T", "markdown": "M", "base": 0, "by": PERSON, "person_id": 1}
    assert agent("PUT", "/docs/a", body)[0] == 201
    assert agent("GET", "/docs/a")[1]["by"] == AGENT
    assert client.rows("SELECT person_id, agent_id FROM versions") == [(None, 1)]


@pytest.mark.parametrize("authors", ["NULL, NULL", "1, 1", "NULL, 7", "7, NULL"])
def test_the_database_refuses_an_author_who_is_both_or_neither(
    client: Client, doc: str, authors: str
) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        client.rows(
            f"INSERT INTO versions VALUES ('1', 2, 'T', 'M', {authors}, 'now', NULL, 'markdown')"
        )


@pytest.mark.parametrize("doc_id", ["a", "0", "a-", "0-9-z", "a" * 80])
def test_ids(agent: Api, doc_id: str) -> None:
    assert agent.publish(doc_id)[0] == 201
    assert agent("GET", f"/docs/{doc_id}")[1]["id"] == doc_id


@pytest.mark.parametrize("doc_id", ["-a", "A", "a" * 81, "a_b", "a.b", "a\n", "\u00e9", " ", "a b"])
def test_bad_ids(client: Client, agent: Api, doc_id: str) -> None:
    assert agent.publish(doc_id)[0] == 422
    assert client.rows("SELECT * FROM docs") == []


@pytest.mark.parametrize(
    "wrong",
    [
        *({"title": title} for title in ("", " ", "\u200b", "x" * 201, "a\nb", "a\0", "\ud800")),
        *({"title": title} for title in ("a\u2028b", None, 7)),
        *({"markdown": markdown} for markdown in (None, 7, ["a"], "a\ud800")),
        *({"base": base} for base in (None, -1, 0.0, "0", True)),
    ],
)
def test_a_wrong_field(client: Client, agent: Api, wrong: dict[str, object]) -> None:
    body = {"title": "Title", "markdown": "Text", "base": 0}
    assert agent("PUT", "/docs/a", {**body, **wrong})[0] == 422
    [field] = wrong
    del body[field]
    assert agent("PUT", "/docs/a", body)[0] == 422
    assert client.rows("SELECT * FROM docs") == []


def test_text_is_kept_as_it_was_sent(agent: Api) -> None:
    markdown = "\r\n a\0b\ttext \u202e \U0001f469\u200d\U0001f4bb e\u0301\n\n"
    title = "<b>'\"&\U0001f469\u200d\U0001f4bb" + "x" * 190
    agent.publish("a", markdown, 0, title)
    body = agent("GET", "/docs/a")[1]
    assert (body["markdown"], body["title"]) == (markdown, title)
    assert agent.publish("b", "")[0] == 201


def test_the_size_of_a_document(client: Client, agent: Api) -> None:
    assert agent.publish("a", "\x01" * docs.MAX_MARKDOWN)[0] == 201
    assert agent.publish("b", "\u00e9" * (docs.MAX_MARKDOWN // 2) + "x")[0] == 413
    assert agent("PUT", "/docs/b", b" " * (MAX_DOCUMENT_BODY + 1))[0] == 413
    assert agent("DELETE", "/docs/a", b" " * (MAX_BODY + 1))[0] == 403
    assert client.rows("SELECT id FROM docs") == [("a",)]


def test_only_publishing_takes_a_large_body(owner: Api) -> None:
    large = json.dumps({"agent": "x" * MAX_BODY}).encode()
    assert owner("POST", "/tokens", large)[0] == 413


def test_the_list_in_pages(agent: Api, clock: list[str]) -> None:
    for name in "abcde":
        agent.publish(name)
    agent.publish("b", "New", 1)
    assert ids(agent("GET", "/docs")) == ["b", "e", "d", "c", "a"]
    seen, path = [], "/docs?limit=2"
    for expected in (2, 2, 1):
        answer = agent("GET", path)
        assert len(ids(answer)) == expected
        seen += ids(answer)
        path = f"/docs?limit=2&before={answer[1]['next']}"
    assert seen == ["b", "e", "d", "c", "a"]
    assert answer[1]["next"] is None
    assert agent("GET", "/docs?limit=5")[1]["next"] is None


def test_pages_of_documents_from_the_same_second(
    client: Client, agent: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(docs, "moment", lambda: "2026-01-31T14:30:00Z")
    for name in "abc":
        agent.publish(name)
    first = agent("GET", "/docs?limit=1")
    agent("GET", "/docs")
    second = agent("GET", f"/docs?limit=2&before={first[1]['next']}")
    assert sorted(ids(first) + ids(second)) == ["a", "b", "c"]


def test_the_list_has_50_unless_asked(agent: Api) -> None:
    for n in range(51):
        agent.publish(f"doc-{n}")
    assert len(ids(agent("GET", "/docs"))) == 50
    assert len(ids(agent("GET", "/docs?limit=200"))) == 51


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ("", ["b", "a"]),
        ("cache", ["a"]),
        ("CACHE+hour", ["a"]),
        ("hour++cache", ["a"]),
        ("cache+queue", []),
        ("design", ["b", "a"]),
        ("old", []),
        ("%25", ["b"]),
        ("_", []),
        ("100%25", ["b"]),
        ("'", []),
        ('"', []),
        ("%CE%BF%CE%B4%CF%8C%CF%83", ["b"]),
        ("STRASSE", ["b"]),
        ("%00after", ["b"]),
    ],
)
def test_search(agent: Api, clock: list[str], query: str, found: list[str]) -> None:
    agent.publish("a", "An old text", 0, "Old")
    agent.publish("a", "Entries expire after an Hour.", 1, "Cache design")
    agent.publish("b", "100% \u039f\u03b4\u03cc\u03c2 stra\u00dfe \0after", 0, "Queue design")
    assert ids(agent("GET", f"/docs?q={query}")) == found


@pytest.mark.parametrize(
    "path",
    [
        *(f"/docs?limit={limit}" for limit in ("0", "201", "-1", "x", "1.5", "9" * 30)),
        *("/docs?before=x", "/docs?before=2026-01-31T14:30:00Z", "/docs?before=_a"),
        *("/docs?before=00000000000000000000_a", "/docs?before=2026-02-30T14:30:00Z_a"),
        *("/docs?before=2026-1-031T14:30:00Z_a", "/docs?before=2026-01-31T14:30:00Z_A"),
        *("/docs?q=" + "a+" * 101, "/docs?q=%ff"),
        *(f"/docs/1?version={version}" for version in ("0", "-1", "x", "%D9%A1", "9" * 30)),
        *("/docs/1?html=2", "/docs/1?html=true"),
    ],
)
def test_a_bad_parameter(agent: Api, doc: str, path: str) -> None:
    status, body = agent("GET", path)
    assert (status, body["error"]["code"]) == (400, "bad_request")


@pytest.mark.parametrize(
    "path", ["/docs/2", "/docs/2/versions", "/docs/1?version=2", "/docs/%31", "/docs/1/x"]
)
def test_what_does_not_exist(agent: Api, doc: str, path: str) -> None:
    status, body = agent("GET", path)
    assert (status, body["error"]["code"]) == (404, "not_found")


def test_deleting(client: Client, agent: Api, owner: Api) -> None:
    for name in ("a", "b"):
        agent.publish(name, "One", 0)
        agent.publish(name, "Two", 1)
    assert agent("DELETE", "/docs/a")[0] == 403
    assert owner("DELETE", "/docs/a") == (204, None)
    assert owner("DELETE", "/docs/a")[0] == 404
    for path in ("/docs/a", "/docs/a?version=1", "/docs/a/versions"):
        assert agent("GET", path)[0] == 404
    assert ids(agent("GET", "/docs")) == ["b"]
    assert client.rows("SELECT doc_id, n FROM versions") == [("b", 1), ("b", 2)]
    assert agent.publish("a", "Three", 2)[1]["error"]["latest"] == 0
    assert agent.publish("a", "Three", 0)[1]["version"] == 1


def test_a_deleted_text_is_overwritten(client: Client, agent: Api, owner: Api) -> None:
    def stored() -> bytes:
        return b"".join(file.read_bytes() for file in client.path.parent.iterdir()).lower()

    for n in range(20):
        agent.publish(f"other-{n}", "Other text " * n)
    agent.publish("a", "The word is xylophone. " * 2000, 0, "Marimba")
    agent.publish("a", "The word is xylophone.", 1, "Marimba")
    agent.publish("a", "The word is gone.", 2)
    assert b"xylophone" in stored() and b"marimba" in stored()
    assert owner("DELETE", "/docs/a")[0] == 204
    assert b"xylophone" not in stored() and b"marimba" not in stored()


def test_answers_with_untrusted_text_have_a_fixed_type(client: Client, token: str) -> None:
    body = {"title": "<script>", "markdown": "<script>", "base": 0}
    bearer = f"Bearer {token}"
    client.request("PUT", "/docs/a", body, authorization=bearer)
    headers = client.request("GET", "/docs/a?html=1", authorization=bearer)[2]
    assert headers["Content-Type"] == "application/json"
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_times(agent: Api) -> None:
    agent.publish("a")
    assert re.fullmatch(access.moment()[:11] + r"\d\d:\d\d:\d\dZ", agent("GET", "/docs/a")[1]["at"])


@pytest.mark.parametrize("output", ["raw", "download"])
def test_markdown_export(client: Client, agent: Api, owner: Api, output: str) -> None:
    text = "<script>alert(1)</script>\r\n\nCafé"
    assert agent.publish("note", text)[0] == 201
    assert agent.publish("note", "Latest", 1)[0] == 200
    path = "/docs/note?format=" + output
    assert client.request("GET", path)[0] == 401
    assert agent("GET", path) == (200, b"Latest")
    for caller in (owner, agent):
        status, body, headers = client.request("GET", path + "&version=1", **caller.credential)
        assert status == 200 and body == text.encode()
        assert headers["Content-Type"] == "text/plain; charset=utf-8"
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["Cache-Control"] == "no-store"
        assert "default-src 'none'" in headers["Content-Security-Policy"]
        if output == "download":
            assert headers["Content-Disposition"] == 'attachment; filename="note.md"'
        else:
            assert "Content-Disposition" not in headers
    assert agent("GET", path + "&version=3")[0] == 404
    assert agent("GET", "/docs/note?format=other")[0] == 400
