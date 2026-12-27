import json
import random
import re
import sqlite3
import threading
from typing import Any

import pytest
from conftest import AGENT, NO_SPOT, PERSON, Api, Client

from arty import carry, docs, render, threads
from arty.app import MAX_COMMENT_BODY
from arty.render import blocks

HOUR = "Entries expire after one hour in the cache."
DAY = "Entries expire after one day in the cache."
DOCUMENT = f"# Cache\n\n{HOUR}\n\n- one\n- two\n\n```\na = 1\nb = 2\n```"


def start(api: Api, line: int | None = 3, *, doc: str = "a", version: int = 1, **more: Any) -> Any:
    start.count += 1  # type: ignore[attr-defined]
    body = {"version": version, "body": "Why?", "request_id": f"start-{start.count}", **more}  # type: ignore[attr-defined]
    if line is not None:
        body["line"] = line
    return api("POST", f"/docs/{doc}/threads", body)


start.count = 0  # type: ignore[attr-defined]


def reply(api: Api, thread: str, body: object = "So.", request_id: object = "reply") -> Any:
    return api("POST", f"/threads/{thread}/comments", {"body": body, "request_id": request_id})


def made(answer: tuple[int, Any]) -> str:
    assert answer[0] == 201, answer
    return str(answer[1]["id"])


def now(api: Api, thread: str) -> tuple[Any, ...]:
    status, body = api("GET", f"/threads/{thread}")
    assert status == 200
    return tuple(body["now"].values())[:3]


def update(api: Api, markdown: str) -> dict[str, list[str]]:
    status, body = api.publish("a", markdown, api("GET", "/docs/a")[1]["version"])
    assert status == 200
    moved: dict[str, list[str]] = body["threads"]
    return moved


@pytest.fixture
def times(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    times = [f"2026-01-31T14:30:{second:02}Z" for second in range(60)]
    monkeypatch.setattr(threads, "moment", lambda: times.pop(0))
    return times


@pytest.fixture(autouse=True)
def published(agent: Api) -> None:
    assert agent.publish("a", DOCUMENT)[0] == 201


def test_a_thread(agent: Api, owner: Api, times: list[str]) -> None:
    status, thread = start(owner, body="Why an *hour*?")
    comment = thread["comments"][0]
    assert (status, thread) == (
        201,
        {
            "id": thread["id"],
            "doc": "a",
            "resolved": False,
            "written_on": {"version": 1, "line": 3, "quote": HOUR} | NO_SPOT,
            "now": {"state": "same", "line": 3, "text": HOUR, "selection": None},
            "comments": [
                {
                    "id": comment["id"],
                    "by": PERSON,
                    "at": times_from(comment),
                    "body": "Why an *hour*?",
                }
            ],
        },
    )
    assert re.fullmatch("[0-9a-f]{16}", thread["id"])
    status, answered = reply(agent, thread["id"], "Because.")
    assert status == 201
    second = answered["comments"].pop()
    assert answered == thread
    assert second == {**second, "by": AGENT, "body": "Because."}
    assert second["at"] > comment["at"]
    for caller in (agent, owner):
        assert caller("GET", f"/threads/{thread['id']}")[1]["comments"] == [comment, second]
        assert caller("GET", "/docs/a")[1]["threads"] == [{**thread, "comments": [comment, second]}]


def times_from(comment: dict[str, str]) -> str:
    assert re.fullmatch(r"2026-01-31T14:30:\d\dZ", comment["at"])
    return comment["at"]


@pytest.mark.parametrize(
    ("line", "first", "quote"),
    [(1, 1, "Cache"), (6, 6, "two"), (8, 8, "a = 1\nb = 2"), (10, 8, "a = 1\nb = 2")],
)
def test_any_line_of_a_block(owner: Api, line: int, first: int, quote: str) -> None:
    thread = start(owner, line)[1]
    assert thread["written_on"] == {"version": 1, "line": first, "quote": quote} | NO_SPOT
    assert thread["now"] == {"state": "same", "line": first, "text": quote, "selection": None}


@pytest.mark.parametrize("line", [2, 0, 12, 10**30])
def test_a_line_in_no_block(client: Client, owner: Api, line: int) -> None:
    assert start(owner, line)[0] == 422
    assert client.rows("SELECT * FROM threads") == []


def test_a_comment_on_the_whole_document(owner: Api, agent: Api) -> None:
    body = {"version": 1, "body": "All", "request_id": "r"}
    for answer in (start(owner, None), owner("POST", "/docs/a/threads", {**body, "line": None})):
        thread = answer[1]
        assert thread["written_on"] == {"version": 1, "line": None, "quote": None} | NO_SPOT
    assert update(agent, "Else") == {"kept": [], "changed": [], "removed": []}
    assert now(agent, thread["id"]) == ("document", None, None)
    assert len(agent("GET", "/docs/a")[1]["threads"]) == 2


@pytest.mark.parametrize(
    "wrong",
    [
        *({"version": version} for version in (None, 0, 2, -1, "1", True, 1.0, 10**30)),
        *({"line": line} for line in (-1, "3", True, 3.0, [3])),
        *({"body": body} for body in (None, "", " \n", "\u200b", 7, "a\ud800")),
        *({"request_id": request_id} for request_id in (None, "", "x" * 65, 7, "\ud800")),
    ],
)
def test_a_wrong_field(client: Client, owner: Api, wrong: dict[str, object]) -> None:
    body = {"version": 1, "line": 3, "body": "Why?", "request_id": "r"}
    before = client.everything()
    assert owner("POST", "/docs/a/threads", {**body, **wrong})[0] == 422
    [field] = wrong
    del body[field]
    if field != "line":
        assert owner("POST", "/docs/a/threads", body)[0] == 422
    assert client.everything() == before
    thread = made(start(owner))
    before = client.everything()
    if field in ("body", "request_id"):
        answer = {"body": "So.", "request_id": "x", **wrong}
        assert owner("POST", f"/threads/{thread}/comments", answer)[0] == 422
        assert client.everything() == before


def test_the_size_of_a_comment(client: Client, owner: Api) -> None:
    thread = made(start(owner, body="\x01" * (threads.MAX_COMMENT - 1) + "x"))
    assert start(owner, body="\u00e9" * (threads.MAX_COMMENT // 2) + "x")[0] == 413
    assert reply(owner, thread, "x" * (threads.MAX_COMMENT + 1))[0] == 413
    assert owner("POST", f"/threads/{thread}/comments", b" " * (MAX_COMMENT_BODY + 1))[0] == 413
    assert reply(owner, thread, "x" * threads.MAX_COMMENT, "\u00e9" * 64)[0] == 201
    assert client.rows("SELECT count(*) FROM comments") == [(2,)]


def test_what_does_not_exist(client: Client, owner: Api) -> None:
    before = client.everything()
    for answer in (
        start(owner, doc="b"),
        owner("GET", "/threads/x"),
        reply(owner, "x"),
        owner("PATCH", "/threads/x", {"resolved": True}),
    ):
        assert (answer[0], answer[1]["error"]["code"]) == (404, "not_found")
    assert client.everything() == before


def test_the_author_comes_from_the_credential(client: Client, agent: Api, owner: Api) -> None:
    extra: dict[str, Any] = {"by": PERSON, "person_id": 1, "agent_id": None}
    thread = start(agent, **extra)[1]
    assert thread["comments"][0]["by"] == AGENT
    answer = {"body": "So.", "request_id": "x", "by": AGENT, "agent_id": 1}
    owner("POST", f"/threads/{thread['id']}/comments", answer)
    assert client.rows("SELECT person_id, agent_id FROM threads") == [(None, 1)]
    assert client.rows("SELECT person_id, agent_id FROM comments") == [(None, 1), (1, None)]


@pytest.mark.parametrize("authors", ["NULL, NULL", "1, 1", "NULL, 7", "7, NULL"])
def test_the_database_refuses_an_author_who_is_both_or_neither(
    client: Client, owner: Api, authors: str
) -> None:
    thread = made(start(owner))
    for sql in (
        "INSERT INTO threads (id, doc_id, version, created_at, person_id, agent_id)"
        f" VALUES ('x', 'a', 1, 'now', {authors})",
        "INSERT INTO comments (id, thread_id, body, created_at, request_id, person_id, agent_id)"
        f" VALUES ('x', '{thread}', 'B', 'now', 'x', {authors})",
    ):
        with pytest.raises(sqlite3.IntegrityError):
            client.rows(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM threads",
        "DELETE FROM versions",
        "UPDATE threads SET now_text = NULL",
        "UPDATE threads SET quote = NULL",
        "UPDATE threads SET version = 2",
    ],
)
def test_the_database_keeps_what_a_comment_needs(client: Client, owner: Api, sql: str) -> None:
    start(owner)
    with pytest.raises(sqlite3.IntegrityError):
        client.rows(sql)


def test_resolving(client: Client, agent: Api, owner: Api, times: list[str]) -> None:
    thread = made(start(agent))
    path = f"/threads/{thread}"
    assert agent("PATCH", path, {"resolved": True})[0] == 403
    for _ in range(2):
        status, body = owner("PATCH", path, {"resolved": True})
        assert (status, body["id"], body["resolved"]) == (200, thread, True)
    assert client.rows("SELECT resolved_at FROM threads") == [("2026-01-31T14:30:02Z",)]
    for wrong in ({}, {"resolved": 1}, {"resolved": None}, {"resolved": "false"}):
        assert owner("PATCH", path, wrong)[0] == 422
    assert agent("GET", path)[1]["resolved"] is True
    assert owner("PATCH", path, {"resolved": False})[1]["resolved"] is False
    assert len(agent("GET", path)[1]["comments"]) == 1


def test_a_reply_reopens_a_thread_but_its_repeat_does_not(agent: Api, owner: Api) -> None:
    for caller in (agent, owner):
        thread = made(start(caller))
        owner("PATCH", f"/threads/{thread}", {"resolved": True})
        request_id = f"to {thread}"
        assert reply(caller, thread, request_id=request_id)[1]["resolved"] is False
        owner("PATCH", f"/threads/{thread}", {"resolved": True})
        status, body = reply(caller, thread, request_id=request_id)
        assert (status, body["resolved"], len(body["comments"])) == (201, True, 2)


def test_the_same_comment_sent_twice(client: Client, agent: Api, owner: Api) -> None:
    first = start(owner, 8, request_id="r")
    assert start(owner, 8, request_id="r") == first
    assert start(owner, 9, request_id="r") == first
    update(agent, "New\n\n" + DOCUMENT)
    assert start(owner, 8, request_id="r")[1]["id"] == first[1]["id"]
    thread = first[1]["id"]
    answered = reply(owner, thread, request_id="s")
    assert reply(owner, thread, request_id="s") == answered
    assert client.rows("SELECT count(*) FROM threads") == [(1,)]
    assert client.rows("SELECT count(*) FROM comments") == [(2,)]


def test_a_request_id_of_another_comment(client: Client, agent: Api, owner: Api) -> None:
    agent.publish("b", DOCUMENT)
    thread, other = made(start(owner, request_id="r")), made(start(owner))
    reply(owner, thread, "Why?", "s")
    update(agent, DOCUMENT + "\n\nNew")
    before = client.everything()
    for status, body in (
        start(owner, request_id="r", body="Else?"),
        start(owner, 1, request_id="r"),
        start(owner, None, request_id="r"),
        start(owner, request_id="r", version=2),
        start(owner, request_id="r", doc="b"),
        start(owner, request_id="s"),
        reply(owner, thread, "Why?", "r"),
        reply(owner, thread, "Else?", "s"),
        reply(owner, other, "Why?", "s"),
    ):
        assert (status, body["error"]["code"]) == (409, "conflict")
    assert client.everything() == before


def test_every_author_has_their_own_request_ids(client: Client, cookie: str, owner: Api) -> None:
    builder = Api(client, authorization=f"Bearer {client.token(cookie)}")
    again = Api(client, authorization=f"Bearer {client.token(cookie)}")
    tester = Api(client, authorization=f"Bearer {client.token(cookie, 'tester')}")
    found = {made(start(api, request_id="r")) for api in (owner, builder, again, tester)}
    assert len(found) == 3


def test_a_comment_sent_many_times_at_once(client: Client, owner: Api) -> None:
    found: list[str] = []
    go = threading.Barrier(6)

    def send() -> None:
        go.wait(30)
        found.append(made(start(owner, request_id="r")))

    senders = [threading.Thread(target=send) for _ in range(6)]
    for sender in senders:
        sender.start()
    for sender in senders:
        sender.join(30)
    assert len(found) == 6 and len(set(found)) == 1
    assert client.rows("SELECT count(*) FROM comments") == [(1,)]


def test_a_text_through_its_versions(agent: Api, owner: Api) -> None:
    thread, resolved = made(start(owner)), made(start(agent))
    owner("PATCH", f"/threads/{resolved}", {"resolved": True})
    both = [thread, resolved]
    steps = (
        (f"New\n\n{HOUR}", "kept", ("same", 3, HOUR)),
        (f"New\n\n> Entries   expire\n> {HOUR[15:]}", "kept", ("same", 3, None)),
        (f"{DAY}\n\nNew", "changed", ("changed", 1, DAY)),
        (f"New\n\n- {DAY}", "kept", ("changed", 3, DAY)),
        ("New", "removed", ("removed", None, DAY)),
        ("Newer", None, ("removed", None, DAY)),
        (f"Newer\n\n{DAY}", "kept", ("changed", 3, DAY)),
        ("New", "removed", ("removed", None, DAY)),
        (f"New\n\n{HOUR}", "kept", ("same", 3, HOUR)),
    )
    for n, (markdown, moved, place) in enumerate(steps):
        expected: dict[str, list[str]] = {"kept": [], "changed": [], "removed": []}
        if moved:
            expected[moved] = both
        assert update(agent, markdown) == expected
        for one in both:
            state, line, text = now(agent, one)
            assert (state, line, " ".join(text.split())) == (*place[:2], place[2] or HOUR)
        reply(agent, thread, "Still here.", f"reply-{n}")
    body = agent("GET", f"/threads/{thread}")[1]
    assert body["written_on"] == {"version": 1, "line": 3, "quote": HOUR} | NO_SPOT
    assert len(body["comments"]) == 10
    assert agent("GET", f"/threads/{resolved}")[1]["resolved"] is True


def test_what_an_update_that_changes_no_text_says(agent: Api, owner: Api) -> None:
    thread = made(start(owner))
    nothing: dict[str, list[str]] = {"kept": [], "changed": [], "removed": []}
    assert agent.publish("a", DOCUMENT, 0)[1]["threads"] == nothing
    assert agent.publish("a", DOCUMENT, 1, "Renamed")[1]["threads"] == {**nothing, "kept": [thread]}


def test_an_older_version_lists_only_its_own_threads(agent: Api, owner: Api) -> None:
    first, whole = made(start(owner)), made(start(owner, None))
    update(agent, DAY)
    second = made(start(owner, 1, version=2))

    def listed(path: str) -> list[str]:
        return [thread["id"] for thread in agent("GET", path)[1]["threads"]]

    assert listed("/docs/a?version=1") == [first, whole]
    assert listed("/docs/a?version=2") == listed("/docs/a") == [first, whole, second]
    assert agent("GET", "/docs/a?version=1")[1]["threads"][0]["now"]["line"] == 1
    update(agent, HOUR)
    assert listed("/docs/a?version=2") == [second]


def test_a_comment_on_an_older_version(agent: Api, owner: Api) -> None:
    update(agent, f"New\n\n{DAY}")
    update(agent, "New")
    update(agent, f"New\n\nMore\n\n{DAY}")
    thread = start(owner)[1]
    assert thread["written_on"] == {"version": 1, "line": 3, "quote": HOUR} | NO_SPOT
    assert thread["now"] == {"state": "changed", "line": 5, "text": DAY, "selection": None}
    assert start(owner, 5)[1]["now"] == {
        "state": "removed",
        "line": None,
        "text": "one",
        "selection": None,
    }
    assert start(owner, 3, version=2)[1]["now"]["state"] == "same"


def test_a_comment_on_a_much_older_version(agent: Api, owner: Api) -> None:
    agent.publish("b", "one two three four five")
    agent.publish("b", "one two three six seven", 1)
    agent.publish("b", "one eight nine six seven", 2)
    for version in range(3, 30):
        agent.publish("b", "one eight nine six seven", version, f"Title {version}")
    place = {"state": "changed", "line": 1, "text": "one eight nine six seven", "selection": None}
    assert start(owner, 1, doc="b")[1]["now"] == place


def test_without_time_to_follow_a_text_its_place_is_not_guessed(
    agent: Api, owner: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.publish("b", "one two three four five\n\none two three four six")
    second = made(start(owner, 3, doc="b"))
    agent.publish("b", "one two three four six more", 1)
    agent.publish("b", "one two three four five more", 2)
    assert now(agent, second)[:2] == ("changed", 1)
    monkeypatch.setattr(threads, "SECONDS_TO_FOLLOW", -1.0)
    place = {"state": "removed", "line": None, "text": "one two three four five", "selection": None}
    assert start(owner, 1, doc="b")[1]["now"] == place


def test_an_early_and_a_late_comment_on_a_text_agree(agent: Api, owner: Api) -> None:
    agent.publish("b", "one two three four five\n\none two three four six")
    for version, text in enumerate(("one two three four six more", "Else", "Else and more"), 1):
        agent.publish("b", text, version)
        second = start(owner, 3, doc="b")[1]["now"]
        first = start(owner, 1, doc="b")[1]["now"]
        assert first == {
            "state": "removed",
            "line": None,
            "text": "one two three four five",
            "selection": None,
        }
        assert second["state"] == ("changed" if version == 1 else "removed")
    listed = agent("GET", "/docs/b")[1]["threads"]
    assert len({json.dumps(thread["now"]) for thread in listed}) == 2


@pytest.mark.parametrize("texts", [["", "Hello you"], ["", "Hello", ""]])
def test_a_late_comment_when_a_version_is_empty(agent: Api, owner: Api, texts: list[str]) -> None:
    agent.publish("b", "Hello")
    early = made(start(owner, 1, doc="b"))
    agent.publish("c", "Hello")
    for version, text in enumerate(texts, 1):
        for doc in ("b", "c"):
            agent.publish(doc, text, version)
        late = start(owner, 1, doc="c")[1]["now"]
        assert tuple(late.values())[:3] == now(agent, early)
        assert late["state"] != "same" or "Hello" in text


def test_late_comments_on_copies_that_returned(agent: Api, owner: Api) -> None:
    agent.publish("b", "abc\n\nabc")
    early = made(start(owner, 1, doc="b"))
    agent.publish("b", "other", 1)
    agent.publish("b", "abc\n\nabc", 2)
    assert now(agent, early) == ("same", 1, "abc")
    assert start(owner, 3, doc="b")[1]["now"] == {
        "state": "same",
        "line": 3,
        "text": "abc",
        "selection": None,
    }


def test_a_late_comment_does_not_take_an_edited_text(agent: Api, owner: Api) -> None:
    numbers = " ".join(map(str, range(498)))
    agent.publish("b", "\n\n".join(f"{numbers} {n} a" for n in range(210)))
    early = made(start(owner, 1, doc="b"))
    agent.publish("b", f"{numbers} 209 b", 1)
    assert now(agent, early)[:2] == ("changed", 1)
    assert start(owner, 419, doc="b")[1]["now"]["state"] == "removed"


@pytest.mark.parametrize("limit", ["MAX_WORK", "SECONDS_TO_COMPARE"])
def test_a_late_comment_follows_what_was_found_at_the_time(
    client: Client, agent: Api, owner: Api, monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    update(agent, DAY)
    monkeypatch.setattr(carry, limit, -1)
    assert start(owner)[1]["now"] == {"state": "changed", "line": 1, "text": DAY, "selection": None}
    monkeypatch.undo()
    update(agent, f"New\n\n{DAY}")
    client.rows("UPDATE versions SET edits = NULL")
    assert start(owner, 5)[1]["now"]["state"] == "removed"


@pytest.mark.parametrize(
    "texts",
    [
        ["other", "abc", "abc\n\nabc"],
        ["abc", "other", "abc\n\nabc"],
        ["abc", "other", "abc", "abc\n\nabc"],
    ],
)
def test_copies_that_go_and_return_one_by_one(agent: Api, owner: Api, texts: list[str]) -> None:
    for doc in ("b", "c"):
        agent.publish(doc, "abc\n\nabc")
    early = [made(start(owner, line, doc="b")) for line in (1, 3)]
    for version, text in enumerate(texts, 1):
        for doc in ("b", "c"):
            agent.publish(doc, text, version)
    assert [now(agent, thread) for thread in early] == [("same", 1, "abc"), ("same", 3, "abc")]
    assert [start(owner, line, doc="c")[1]["now"]["line"] for line in (3, 1)] == [3, 1]


def test_many_comments_on_a_very_long_text(client: Client, agent: Api, owner: Api) -> None:
    agent.publish("b", "\x01" * docs.MAX_MARKDOWN)
    for _ in range(20):
        start(agent, 1, doc="b")
    agent.publish("b", "\x01" * (docs.MAX_MARKDOWN - 1), 1)
    listed = owner("GET", "/docs/b")[1]["threads"]
    assert [thread["now"]["state"] for thread in listed] == ["removed"] * 20
    assert len(json.dumps(listed)) < 20 * 2 * 7 * carry.MAX_SHOWN
    [(size,)] = client.rows("SELECT sum(length(quote) + length(now_text)) FROM threads")
    assert size < 20 * 3 * carry.MAX_SHOWN


def test_a_new_version_while_a_comment_is_placed(
    client: Client, agent: Api, owner: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    follow, versions = threads.follow, [f"New\n\n{HOUR}", f"New\n\nMore\n\n{DAY}"]

    def overtaken(*given: Any) -> Any:
        place = follow(*given)
        if versions:
            update(agent, versions.pop(0))
        return place

    monkeypatch.setattr(threads, "follow", overtaken)
    assert start(owner)[1]["now"] == {"state": "changed", "line": 5, "text": DAY, "selection": None}
    assert client.rows("SELECT count(*) FROM threads") == [(1,)]


def test_a_document_made_anew_while_a_comment_is_placed(
    client: Client, agent: Api, owner: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    follow, texts = threads.follow, ["Other"]

    def overtaken(*given: Any) -> Any:
        if texts:
            assert owner("DELETE", "/docs/a")[0] == 204
            assert agent.publish("a", texts.pop())[0] == 201
        return follow(*given)

    monkeypatch.setattr(threads, "follow", overtaken)
    assert start(owner)[0] == 422
    assert client.rows("SELECT * FROM threads") == []


def test_a_comment_that_arrives_while_a_version_is_published(
    agent: Api, owner: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    find_latest = docs.find_latest
    found: list[str] = []

    def overtaken(*given: Any) -> Any:
        latest = find_latest(*given)
        if not found:
            found.append("")
            found[0] = made(start(owner))
        return latest

    monkeypatch.setattr(docs, "find_latest", overtaken)
    assert update(agent, f"New\n\n{DAY}")["changed"] == found


def test_the_list_counts_threads(agent: Api, owner: Api) -> None:
    def counts() -> tuple[int, int]:
        [doc] = agent("GET", "/docs")[1]["docs"]
        return doc["open"], doc["waiting_for_you"]

    assert counts() == (0, 0)
    first, second = made(start(owner)), made(start(agent, None))
    assert counts() == (2, 1)
    reply(agent, first)
    assert counts() == (2, 2)
    owner("PATCH", f"/threads/{second}", {"resolved": True})
    assert counts() == (1, 1)
    reply(owner, first)
    assert counts() == (1, 0)
    update(agent, "Else")
    assert counts() == (1, 0)


def test_comments_as_html(agent: Api, owner: Api) -> None:
    hostile = "<script>alert(1)</script> [x](javascript:alert(1)) ![y](https://example.org/a.png)"
    thread = made(start(owner, body="*Why*?"))
    reply(agent, thread, hostile)
    [plain] = agent("GET", "/docs/a")[1]["threads"]
    [shown] = agent("GET", "/docs/a?html=1")[1]["threads"]
    first, second = [comment.pop("html") for comment in shown["comments"]]
    assert shown == plain
    assert first == '<p data-line="1"><em>Why</em>?</p>\n'
    assert second == render.render(hostile)
    assert "<script" not in second and "<img" not in second and 'href="javascript' not in second


def test_hostile_comments_share_their_limits(
    agent: Api, owner: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(render, "MAX_BLOCK_TOKENS", 5000)
    table = "|" + "a|" * 500 + "\n|" + "-|" * 500 + "\n" + "b\n" * 2000
    for _ in range(20):
        start(agent, body=table)
    status, body = owner("GET", "/docs/a?html=1")
    assert status == 200 and "<h1" in body["html"]
    assert len(json.dumps(body)) < 20 * 3 * len(table)


def test_deleting_a_document_deletes_its_comments(client: Client, agent: Api, owner: Api) -> None:
    agent.publish("b", DOCUMENT)
    thread, other = made(start(owner, body="Xylophone")), made(start(owner, doc="b"))
    update(agent, "Else")
    assert b"Xylophone" in client.path.read_bytes()
    assert owner("DELETE", "/docs/a")[0] == 204
    assert b"Xylophone" not in client.path.read_bytes()
    assert agent("GET", f"/threads/{thread}")[0] == 404
    assert client.rows("SELECT id FROM threads") == [(other,)]
    assert client.rows("SELECT thread_id FROM comments") == [(other,)]


WORDS = "cache entry hour day queue token page index write read limit time".split()


class Editor:
    def __init__(self, seed: int) -> None:
        self.pick = random.Random(seed)
        self.parts = [self.part() for _ in range(6)]
        self.earlier = [self.parts]

    def words(self, most: int = 9) -> str:
        return " ".join(self.pick.choices(WORDS, k=self.pick.randint(1, most)))

    def part(self) -> str:
        kind = self.pick.randrange(9)
        if kind == 0:
            return f"# {self.words(3)}"
        if kind == 1:
            return "\n".join(f"- {self.words(4)}" for _ in range(self.pick.randint(1, 3)))
        if kind == 2:
            rows = "".join(f"\n| {self.words(2)} | same |" for _ in range(self.pick.randint(1, 3)))
            return f"| a | b |\n| - | - |{rows}"
        if kind == 3:
            return f"```\n{self.words()}\n\n{self.words()}\n```"
        if kind == 4:
            return "Example:"
        if kind == 5:
            return f"> {self.words()}\n> - {self.words()}"
        if kind == 6:
            return self.pick.choice(["```", "---", "<b>", "    code", "#", "- - a", "[a]: b", "|"])
        return self.words()

    def edit(self) -> str:
        parts = list(self.parts)
        for _ in range(self.pick.randint(1, 4)):
            at, to = (self.pick.randrange(len(parts) + 1) for _ in range(2))
            edit = self.pick.randrange(9)
            if edit == 0 or not parts:
                parts.insert(at, self.part())
            elif edit == 1:
                del parts[at : at + self.pick.randint(1, 3)]
            elif edit == 2:
                parts.insert(min(to, len(parts) - 1), parts.pop(at - 1))
            elif edit == 3:
                parts.insert(to, parts[at - 1])
            elif edit == 4:
                words = parts[at - 1].split(" ")
                words[self.pick.randrange(len(words))] = self.pick.choice(WORDS)
                parts[at - 1] = " ".join(words)
            elif edit == 5:
                half = len(parts[at - 1]) // 2
                parts[at - 1 : at] = [parts[at - 1][:half], parts[at - 1][half:]]
            elif edit == 6:
                parts[at - 1 : at + 1] = [" ".join(parts[at - 1 : at + 1])]
            elif edit == 7:
                parts = list(self.pick.choice(self.earlier))
            else:
                self.pick.shuffle(parts)
        self.parts = parts
        self.earlier.append(parts)
        return "\n\n".join(parts)


def copies(text: str, markdown: str) -> int:
    return [block.text.split() for block in blocks(markdown)].count(text.split())


@pytest.mark.parametrize("seed", range(40))
def test_a_block_goes_the_same_way_alone_and_with_others(seed: int) -> None:
    editor = Editor(seed)
    versions = [blocks("\n\n".join(editor.parts)), *(blocks(editor.edit()) for _ in range(15))]
    together = [carry.first_place(block) for block in versions[0]]
    alone = [[place] for place in together]
    for old, new in zip(versions, versions[1:], strict=False):
        edits = carry.find_edits(old, new, set())
        together = carry.carry(together, old, new, edits)
        alone = [carry.carry(one, old, new, edits) for one in alone]
        assert [place for [place] in alone] == together


@pytest.mark.parametrize("seed", range(12))
def test_no_comment_vanishes_after_any_edits(
    client: Client, agent: Api, owner: Api, seed: int
) -> None:
    editor = Editor(seed)
    pick = editor.pick
    texts = [DOCUMENT]
    expected: dict[str, tuple[dict[str, Any], list[str]]] = {}
    places: dict[str, dict[str, Any]] = {}

    for step in range(25):
        version = pick.choice([len(texts), pick.randint(1, len(texts))])
        for block in pick.sample(found := blocks(texts[version - 1]), min(2, len(found))):
            line = pick.randint(block.line, block.end)
            thread = start(pick.choice([agent, owner]), line, version=version, body=f"{step}")[1]
            assert thread["written_on"] == {
                "version": version,
                "line": block.line,
                "quote": block.text,
                **NO_SPOT,
            }
            expected[thread["id"]] = thread["written_on"], [f"{step}"]
        if step % 5 == 0:
            thread = start(owner, None, version=version, body="All")[1]
            expected[thread["id"]] = thread["written_on"], ["All"]
        answered = pick.choice(list(expected))
        reply(agent, answered, f"Reply {step}", f"reply-{step}")
        expected[answered][1].append(f"Reply {step}")
        listed = agent("GET", "/docs/a")[1]["threads"]
        places = {thread["id"]: thread["now"] for thread in listed}

        waiting = dict(client.rows("SELECT id, now_copy FROM threads"))

        markdown = editor.edit()
        if markdown == texts[-1]:
            continue
        texts.append(markdown)
        moved = update(agent, markdown)
        reported = [thread for threads in moved.values() for thread in threads]
        assert len(reported) == len(set(reported))

        listed = agent("GET", "/docs/a")[1]["threads"]
        assert [thread["id"] for thread in listed] == list(expected)
        current = {block.line: block.text for block in blocks(markdown)}
        for thread in listed:
            written, bodies = expected[thread["id"]]
            assert thread["written_on"] == written
            assert [comment["body"] for comment in thread["comments"]] == bodies
            state, line, text, _ = thread["now"].values()
            before = places[thread["id"]]
            if state in ("same", "changed"):
                assert current[line] == text
                assert (state == "same") == (text.split() == written["quote"].split())
            if state == "removed":
                assert line is None and text == before["text"]
                assert (before["line"] is not None) == (thread["id"] in moved["removed"])
                if copies(text, texts[-1]) > copies(text, texts[-2]):
                    assert not before["line"]
                    assert copies(text, texts[-1]) <= waiting[thread["id"]]
            if state == "document":
                assert written["quote"] is None and thread["id"] not in reported
            if thread["id"] in moved["kept"] and before["line"]:
                assert text.split() == before["text"].split()
            if thread["id"] in moved["changed"]:
                assert text.split() != before["text"].split()
