import json
import threading
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from conftest import AGENT, BASE_URL, NO_SPOT, PERSON, Api, Client

from arty import access, db, feed

QUOTE = "Entries expire after an hour."
DOC = {"id": "a", "title": "Cache", "url": f"{BASE_URL}/d/a"}


@pytest.fixture
def other(client: Client, cookie: str) -> Api:
    return Api(client, authorization=f"Bearer {client.token(cookie, 'tester')}")


def poll(api: Api, after: str | None = None) -> dict[str, Any]:
    status, body = api("GET", "/events" if after is None else f"/events?after={after}")
    assert status == 200, body
    assert isinstance(body, dict)
    return body


def everything(api: Api, after: str | None = None) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    while True:
        page = poll(api, after)
        found += page["events"]
        after = page["next"]
        if not page["more"]:
            assert poll(api, after) == {"events": [], "next": after, "more": False}
            return found
        assert page["events"]


def kinds(events: list[dict[str, Any]]) -> list[str]:
    return [event["type"] for event in events]


def comment(api: Api, request_id: str, body: str = "Why?", doc: str = "a") -> Any:
    given = {"version": 1, "line": 1, "body": body, "request_id": request_id}
    status, thread = api("POST", f"/docs/{doc}/threads", given)
    assert status == 201, thread
    return thread


def test_each_type_of_event(agent: Api, owner: Api) -> None:
    agent.publish("a", QUOTE, 0, "Cache")
    thread = comment(owner, "1", "Why an hour?")
    path = f"/threads/{thread['id']}"
    owner("PATCH", path, {"resolved": True})
    answered = agent("POST", f"{path}/comments", {"body": "So.", "request_id": "1"})[1]
    owner("PATCH", path, {"resolved": True})
    owner("PATCH", path, {"resolved": False})

    events = everything(owner)
    assert [event.pop("seq") for event in events] == [1, 2, 3, 4, 5, 6, 7]
    for event in events:
        assert event.pop("at").endswith("Z")
    now = {key: thread[key] for key in ("id", "resolved", "written_on", "now")}
    first, second = answered["comments"]
    assert events == [
        {"type": "published", "by": AGENT, "doc": DOC, "version": 1},
        {"type": "comment", "by": PERSON, "doc": DOC, "comment": first, "thread": now},
        {"type": "resolved", "by": PERSON, "doc": DOC, "thread": now},
        {"type": "comment", "by": AGENT, "doc": DOC, "comment": second, "thread": now},
        {"type": "reopened", "by": AGENT, "doc": DOC, "thread": now},
        {"type": "resolved", "by": PERSON, "doc": DOC, "thread": now},
        {"type": "reopened", "by": PERSON, "doc": DOC, "thread": now},
    ]


def test_the_thread_is_as_it_stands_now(agent: Api, owner: Api) -> None:
    agent.publish("a", QUOTE)
    thread = comment(owner, "1")
    agent.publish("a", "Entries expire after a day.", 1, "New title")
    owner("PATCH", f"/threads/{thread['id']}", {"resolved": True})
    event = everything(agent)[0]
    assert event["doc"]["title"] == "New title"
    assert event["thread"]["resolved"] is True
    assert event["thread"]["written_on"] == {"version": 1, "line": 1, "quote": QUOTE} | NO_SPOT
    assert event["thread"]["now"] == {
        "state": "changed",
        "line": 1,
        "text": "Entries expire after a day.",
        "selection": None,
    }


def test_long_quotes_are_cut_and_whole_documents_have_none(agent: Api, owner: Api) -> None:
    agent.publish("a", "word " * 1000)
    comment(owner, "1")
    owner("POST", "/docs/a/threads", {"version": 1, "body": "All", "request_id": "2"})
    cut, whole = (event["thread"] for event in everything(agent))
    assert len(cut["written_on"]["quote"]) == len(cut["now"]["text"]) == feed.MAX_QUOTE
    assert whole["written_on"]["quote"] is whole["now"]["text"] is None


def test_an_agent_does_not_see_what_it_caused(agent: Api, other: Api, owner: Api) -> None:
    agent.publish("a", QUOTE)
    comment(other, "1")
    comment(owner, "1")
    comment(agent, "1")
    assert [event["by"]["name"] for event in everything(agent)] == ["tester", "Sam"]
    assert [event["by"]["name"] for event in everything(other)] == ["builder", "Sam", "builder"]
    assert [event["by"]["name"] for event in everything(owner)] == [
        *("builder", "tester", "Sam", "builder")
    ]
    after = poll(agent)["next"]
    assert after.endswith(".4")


def test_a_repeat_or_a_refusal_is_no_event(agent: Api, owner: Api) -> None:
    for _ in range(2):
        agent.publish("a", QUOTE)
        thread = comment(owner, "1")
    assert agent.publish("a", "Else", 0)[0] == 409
    path = f"/threads/{thread['id']}"
    owner("PATCH", path, {"resolved": False})
    for _ in range(2):
        owner("PATCH", path, {"resolved": True})
    assert owner("PATCH", "/threads/none", {"resolved": True})[0] == 404
    assert owner("DELETE", "/docs/none")[0] == 404
    assert kinds(everything(owner)) == ["published", "comment", "resolved"]


def test_a_deleted_document_leaves_only_that(agent: Api, owner: Api, client: Client) -> None:
    agent.publish("b")
    agent.publish("a", QUOTE)
    comment(owner, "1")
    after = poll(agent)["next"]
    owner("DELETE", "/docs/a")
    [event] = everything(agent, after)
    assert event == {**event, "type": "deleted", "by": PERSON, "doc": {"id": "a"}}
    assert set(event) == {"seq", "type", "at", "by", "doc"}
    agent.publish("a", QUOTE)
    owner("DELETE", "/docs/a")
    found = everything(owner)
    assert kinds(found) == ["published", "deleted", "deleted"]
    assert [event["seq"] for event in found] == [1, 4, 6]
    assert client.rows("SELECT count(*) FROM events") == [(3,)]


def test_starting_now(agent: Api, owner: Api) -> None:
    empty = poll(agent, "now")
    assert empty["next"].endswith(".0")
    assert poll(agent) == poll(agent, empty["next"]) == empty
    agent.publish("a", QUOTE)
    comment(owner, "1")
    start = poll(agent, "now")
    assert start == {"events": [], "next": empty["next"][:-1] + "2", "more": False}
    comment(owner, "2")
    assert [event["seq"] for event in everything(agent, start["next"])] == [3]


def test_a_quiet_answer_is_small(agent: Api) -> None:
    assert len(json.dumps(poll(agent, "now"), separators=(",", ":"))) < 100


def test_pages(agent: Api, owner: Api) -> None:
    for n in range(2 * feed.MAX_EVENTS + 1):
        agent.publish(f"doc-{n}")
    first = poll(owner)
    assert len(first["events"]) == feed.MAX_EVENTS and first["more"]
    second = poll(owner, first["next"])
    assert len(second["events"]) == feed.MAX_EVENTS and second["more"]
    third = poll(owner, second["next"])
    assert len(third["events"]) == 1 and not third["more"]
    assert [event["seq"] for event in everything(owner)] == list(range(1, 202))
    assert len(poll(owner, first["next"][: first["next"].index(".")] + ".101")["events"]) == 100


def test_a_page_ends_before_it_is_too_large(
    agent: Api, owner: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.publish("a", QUOTE)
    for n in range(12):
        comment(owner, str(n), "\x01" * 20_000 + "x")
    page = poll(agent)
    assert page["more"] and len(page["events"]) == 8
    assert len(json.dumps(page["events"], separators=(",", ":"))) <= feed.MAX_BYTES
    assert [event["seq"] for event in everything(agent)] == list(range(2, 14))
    monkeypatch.setattr(feed, "MAX_BYTES", 10)
    assert len(poll(agent)["events"]) == 1
    assert [event["seq"] for event in everything(agent)] == list(range(2, 14))


@pytest.mark.parametrize(
    "after",
    ["later", "1", ".1", "0123456789abcdef", "0123456789abcdef.", "0123456789abcdef.-1"]
    + ["0123456789abcdef.1x", "0123456789abcdef.1%0A", "0123456789abcdef." + "9" * 19]
    + ["0123456789ABCDEF.1", "0123456789abcdef.%D9%A1", "%27%20OR%201=1"],
)
def test_a_cursor_that_is_none(agent: Api, after: str) -> None:
    status, body = agent("GET", f"/events?after={after}")
    assert (status, body["error"]["code"]) == (400, "bad_request")


def test_a_cursor_that_no_longer_holds(agent: Api, owner: Api) -> None:
    agent.publish("a", QUOTE)
    epoch = poll(agent)["next"].partition(".")[0]
    assert poll(agent, f"{epoch}.1")["events"] == []
    for after in (f"{epoch}.2", f"{epoch}.{10**18 - 1}", "0123456789abcdef.1"):
        for caller in (agent, owner):
            status, body = caller("GET", f"/events?after={after}")
            assert (status, body["error"]["code"]) == (410, "gone")


def test_the_cursor_follows_the_events_themselves(client: Client, agent: Api, owner: Api) -> None:
    agent.publish("a")
    client.rows("DELETE FROM sqlite_sequence")
    assert [event["seq"] for event in everything(owner)] == [1]
    after = poll(owner)["next"]
    agent.publish("b")
    assert [event["seq"] for event in everything(owner, after)] == [2]


def test_simultaneous_writes(client: Client, agent: Api, cookie: str, owner: Api) -> None:
    agent.publish("a", QUOTE)
    writers = [
        Api(client, authorization=f"Bearer {client.token(cookie, f'writer-{n}')}") for n in range(4)
    ]
    done, failed = threading.Event(), []
    go = threading.Barrier(len(writers) + 1)

    def write(writer: int) -> None:
        try:
            go.wait()
            for n in range(20):
                comment(writers[writer], str(n), f"{writer}.{n}")
                if n % 5 == 0:
                    assert writers[writer].publish(f"doc-{writer}-{n}")[0] == 201
        except BaseException as error:
            failed.append(error)

    threads = [threading.Thread(target=write, args=(n,)) for n in range(len(writers))]
    seen: dict[Api, list[dict[str, Any]]] = {owner: [], writers[0]: []}
    after: dict[Api, str] = {reader: poll(reader, "now")["next"] for reader in seen}
    for thread in threads:
        thread.start()
    go.wait()
    while not done.is_set():
        if not any(thread.is_alive() for thread in threads):
            done.set()
        for reader in seen:
            more = True
            while more:
                page = poll(reader, after[reader])
                seen[reader] += page["events"]
                after[reader], more = page["next"], page["more"]
    assert failed == []
    assert [event["seq"] for event in seen[owner]] == list(range(2, 2 + 4 * 24))
    assert [e["seq"] for e in seen[writers[0]]] == [
        e["seq"] for e in seen[owner] if e["by"]["name"] != "writer-0"
    ]
    bodies = [event["comment"]["body"] for event in seen[owner] if "comment" in event]
    assert sorted(bodies) == sorted(f"{writer}.{n}" for writer in range(4) for n in range(20))


def test_what_is_older_than_the_feed_is_in_it(tmp_path: Path) -> None:
    path = tmp_path / "arty.db"
    db.upgrade(path, db.MIGRATIONS[:4])
    with closing(db.connect(path)) as connection:
        for sql in (
            "INSERT INTO people VALUES (1, 'Sam', 'x')",
            "INSERT INTO agents VALUES (1, 'builder')",
            "INSERT INTO docs VALUES ('a', 'Cache', 2, 'T1', 'T4', ''),"
            " ('b', 'B', 1, 'T1', 'T1', '')",
            "INSERT INTO versions (doc_id, n, title, markdown, agent_id, created_at) VALUES"
            " ('a', 1, 'Cache', '', 1, 'T1'), ('a', 2, 'Cache', '', 1, 'T4'),"
            " ('b', 1, 'B', '', 1, 'T3')",
            "INSERT INTO threads (id, doc_id, person_id, created_at, resolved_at, version) VALUES"
            " ('t', 'a', 1, 'T1', 'T5', 1)",
            "INSERT INTO comments (id, thread_id, person_id, agent_id, body, created_at,"
            " request_id) VALUES ('c1', 't', 1, NULL, 'Why?', 'T1', '1'),"
            " ('c2', 't', NULL, 1, 'So.', 'T2', '1')",
        ):
            connection.execute(sql)
    db.upgrade(path)
    with closing(db.connect(path)) as connection:
        page: Any = feed.read(connection, None, access.Caller("person", 1, "Sam"), BASE_URL)
    assert [(e["type"], e["at"], e["doc"]["id"], e["by"]["name"]) for e in page["events"]] == [
        ("published", "T1", "a", "builder"),
        ("comment", "T1", "a", "Sam"),
        ("comment", "T2", "a", "builder"),
        ("published", "T3", "b", "builder"),
        ("published", "T4", "a", "builder"),
        ("resolved", "T5", "a", "Sam"),
    ]
    assert [e["comment"]["id"] for e in page["events"] if "comment" in e] == ["c1", "c2"]
    assert page["next"].endswith(".6")
