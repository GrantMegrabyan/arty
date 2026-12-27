"""A comment on the exact words that were selected, and where they are in later versions."""

import json
import random
from hashlib import sha256
from typing import Any

import pytest
from conftest import Api, Client
from test_pictures import GIF

from arty import feed, selection, threads
from arty.render import blocks, shown
from arty.selection import Text

RIVER = """# The river

At first light the river is almost silent. The river wakes late.

- Start **before** sunrise.
- Keep [the microphone](/reeds) clear.

Site | Birds
--- | ---
West | Twelve

```python
def birds():
    return 12
```

The last paragraph.
"""


def text_of(markdown: str) -> Text:
    return Text(shown(markdown))


def pick(markdown: str, first: str, last: str = "", nth: int = 0) -> dict[str, Any]:
    """The selection from the nth place of one text to the end of another."""
    found = [
        (b, i) for b in shown(markdown) for i in range(len(b.text)) if b.text[i:].startswith(first)
    ]
    block, at = found[nth]
    end_block, end = block, at + len(first)
    if last:
        end_block = next(b for b in shown(markdown) if b.line >= block.line and last in b.text)
        end = end_block.text.index(last) + len(last)
    text = text_of(markdown)
    span = selection.Span(selection.Point(block.line, at), selection.Point(end_block.line, end))
    return {
        "quote": text.quote(span),
        "start": {"line": block.line, "offset": at},
        "end": {"line": end_block.line, "offset": end},
    }


def start(api: Api, chosen: object, **more: Any) -> tuple[int, Any]:
    body = {"version": 1, "body": "Why?", "request_id": json.dumps([chosen, more]), **more}
    body["request_id"] = str(abs(hash(body["request_id"])))
    return api("POST", "/docs/a/threads", body | {"selection": chosen})


def words_now(api: Api, thread: str) -> str | None:
    """The text that is highlighted in the latest version."""
    now = api("GET", f"/threads/{thread}")[1]["now"]["selection"]
    if now["state"] == "changed":
        assert now["start"] is now["end"] is None
        return None
    doc = api("GET", "/docs/a")[1]
    ends = (selection.Point(now[end]["line"], now[end]["offset"]) for end in ("start", "end"))
    return text_of(doc["markdown"]).quote(selection.Span(*ends))


def follow(
    api: Api, old: str, new: str, first: str, last: str = "", nth: int = 0
) -> dict[str, Any] | None:
    """Where the selection of the old text is in the new one, as the first word and its offset."""
    assert api.publish("a", old)[0] == 201
    status, thread = start(api, pick(old, first, last, nth))
    assert status == 201, thread
    assert api.publish("a", new, 1)[0] == 200
    quote = thread["written_on"]["selection"]["quote"]
    now = words_now(api, thread["id"])
    assert now is None or now.split() == quote.split()
    now = api("GET", f"/threads/{thread['id']}")[1]["now"]
    place: dict[str, Any] | None = now["selection"]["start"]
    return place


def test_the_exact_words_and_their_place(agent: Api, owner: Api) -> None:
    agent.publish("a", RIVER)
    chosen = pick(RIVER, "river", nth=1)
    status, thread = start(owner, chosen)
    assert status == 201
    written = thread["written_on"]
    assert (written["line"], written["quote"]) == (3, blocks(RIVER)[1].text)
    assert written["selection"] == {
        "quote": "river",
        "before": "At first light the ",
        "after": " is almost silent. The river wak",
        "start": {"line": 3, "offset": 19},
        "end": {"line": 3, "offset": 24},
    }
    assert thread["now"] == {
        **{"state": "same", "line": 3, "text": written["quote"]},
        "selection": {"state": "same", "start": chosen["start"], "end": chosen["end"]},
    }
    [event] = [e for e in agent("GET", "/events")[1]["events"] if e["type"] == "comment"]
    assert event["thread"]["written_on"] == written
    assert owner("GET", "/docs/a")[1]["threads"] == [thread]


@pytest.mark.parametrize(
    ("first", "last", "quote"),
    [
        ("igh", "", "igh"),
        ("Start before", "", "Start before"),
        ("the microphone clear", "", "the microphone clear"),
        ("sunrise", "microphone", "sunrise.\nKeep the microphone"),
        ("West", "Twelve", "West\nTwelve"),
        ("birds():\n    return", "", "birds():\n    return"),
        ("silent", "Start", "silent. The river wakes late.\nStart"),
        ("Twelve", "return", "Twelve\ndef birds():\n    return"),
        ("The river", "paragraph.", None),
    ],
)
def test_what_can_be_selected(
    agent: Api, owner: Api, first: str, last: str, quote: str | None
) -> None:
    agent.publish("a", RIVER)
    status, thread = start(owner, pick(RIVER, first, last))
    assert status == 201
    if quote:
        assert thread["written_on"]["selection"]["quote"] == quote
    assert words_now(owner, thread["id"]) == thread["written_on"]["selection"]["quote"]


def test_white_space_at_the_ends(agent: Api, owner: Api) -> None:
    code = "```\ndef a():\n    return  1\n```"
    agent.publish("a", code)
    chosen = pick(code, "    return  ")
    status, thread = start(owner, chosen)
    assert (status, thread["written_on"]["selection"]["quote"]) == (201, "    return  ")
    agent.publish("a", "```\ndef a():\n  return 1\n```\n\nMore.", 1)
    now = owner("GET", f"/threads/{thread['id']}")[1]["now"]["selection"]
    assert (now["start"]["offset"], now["end"]["offset"]) == (9, 18)
    agent.publish("a", code, 2)
    now = owner("GET", f"/threads/{thread['id']}")[1]["now"]["selection"]
    assert now["state"] == "same"


@pytest.mark.parametrize(
    ("a", "b", "count"),
    [
        ("", "", 0),
        ("", " ", 0),
        ("  a", "  b", 2),
        ("  ", "    ", 2),
        ("    ", "  ", 2),
        ("a ", " ", 0),
    ],
)
def test_the_same_at_the_start(a: str, b: str, count: int) -> None:
    assert selection.alike(a, b) == count


POINT = {"line": 3, "offset": 0}
WRONG: list[Any] = [
    "river",
    [],
    {},
    {"quote": "At", "start": POINT},
    {"quote": 1, "start": POINT, "end": {"line": 3, "offset": 2}},
    {"quote": "At", "start": POINT, "end": {"line": 3, "offset": 4}},
    {"quote": "<b>", "start": POINT, "end": {"line": 3, "offset": 2}},
    {"quote": "At", "start": POINT, "end": {"line": 3, "offset": 2.0}},
    {"quote": "At", "start": POINT, "end": {"line": 3, "offset": True}},
    {"quote": "At", "start": {"line": 3, "offset": -1}, "end": {"line": 3, "offset": 2}},
    {"quote": "At", "start": POINT, "end": {"line": 3, "offset": 10**30}},
    {"quote": "At", "start": {"line": 4, "offset": 0}, "end": {"line": 4, "offset": 2}},
    {"quote": "At", "start": {"line": 10**30, "offset": 0}, "end": {"line": 3, "offset": 2}},
    {"quote": "", "start": POINT, "end": POINT},
    {"quote": "", "start": {"line": 3, "offset": 2}, "end": POINT},
    {"quote": "", "start": {"line": 3, "offset": 2}, "end": {"line": 3, "offset": 3}},
    {"quote": "\ud800", "start": POINT, "end": {"line": 3, "offset": 2}},
]


@pytest.mark.parametrize("wrong", WRONG)
def test_a_wrong_selection(client: Client, agent: Api, owner: Api, wrong: object) -> None:
    agent.publish("a", RIVER)
    before = client.everything()
    assert start(owner, wrong)[0] == 422
    assert client.everything()[:8] == before[:8]


def test_a_selection_and_another_place(agent: Api, owner: Api) -> None:
    agent.publish("a", RIVER)
    chosen = pick(RIVER, "light")
    assert start(owner, chosen, line=1)[0] == 422
    assert start(owner, chosen, file="index.html")[0] == 422
    assert start(owner, chosen, line=3)[0] == 201


def test_the_size_of_a_selection(agent: Api, owner: Api) -> None:
    most = selection.MAX_SELECTION
    long = "\u6cb3" * (most + 1)
    agent.publish("a", long)
    ends = {"start": {"line": 1, "offset": 0}}
    assert start(owner, {**ends, "quote": long, "end": {"line": 1, "offset": most + 1}})[0] == 422
    status, thread = start(
        owner, {**ends, "quote": long[1:], "end": {"line": 1, "offset": most}}, body="\u6cb3" * 6000
    )
    assert (status, len(thread["written_on"]["selection"]["quote"])) == (201, most)
    huge = {**ends, "quote": "a" * 200_000, "end": {"line": 1, "offset": 2}}
    assert start(owner, huge)[0] == 413
    [event] = [e for e in agent("GET", "/events")[1]["events"] if e["type"] == "comment"]
    assert len(event["thread"]["written_on"]["selection"]["quote"]) == feed.MAX_QUOTE


def test_a_repeated_request(agent: Api, owner: Api) -> None:
    agent.publish("a", RIVER)
    one, other = pick(RIVER, "river", nth=1), pick(RIVER, "river", nth=2)
    first = start(owner, one, request_id="x")
    assert start(owner, one, request_id="x") == first
    sent = {"version": 1, "body": "Why?", "request_id": "same"}
    assert owner("POST", "/docs/a/threads", sent | {"selection": one})[0] == 201
    assert owner("POST", "/docs/a/threads", sent | {"selection": one})[0] == 201
    assert owner("POST", "/docs/a/threads", sent | {"selection": other})[0] == 409
    assert owner("POST", "/docs/a/threads", sent | {"line": 3})[0] == 409


def test_deleting_a_document(client: Client, agent: Api, owner: Api) -> None:
    agent.publish("a", RIVER)
    start(owner, pick(RIVER, "light"))
    assert owner("DELETE", "/docs/a")[0] == 204
    assert client.rows("SELECT * FROM selections") == []


SENTENCE = "The new plan costs less than the old plan did."
Case = tuple[str, str, str, int, tuple[int, int] | None]
CASES: dict[str, Case] = {
    "text before it": ("The cat sat.", "Then the old cat sat.", "cat", 0, (1, 13)),
    "a block before it": ("The cat sat.", "New.\n\nThe cat sat.", "cat", 0, (3, 4)),
    "both neighbours": (
        "our budget is fine here now",
        "the budget was fine here now",
        "budget",
        0,
        (1, 4),
    ),
    "marks around it": ("The cat sat here.", "The **cat** sat `here`.", "cat sat here", 0, (1, 4)),
    "lines wrapped anew": (
        "one two three four",
        "one\ntwo three\nfour",
        "two three four",
        0,
        (1, 4),
    ),
    "a paragraph made an item": ("The cat sat.", "- The cat sat.", "cat", 0, (1, 4)),
    "moved block": (
        f"{SENTENCE}\n\nB b.\n\nC c.",
        f"B b.\n\nC c.\n\n{SENTENCE}",
        "plan",
        1,
        (5, 37),
    ),
    "moved sentence": (
        f"{SENTENCE} It rains today.\n\nOther words are down here.",
        f"It rains today.\n\nOther words are down here. {SENTENCE}",
        *("new plan", 0, (3, 31)),
    ),
    "the word itself": ("The cat sat.", "The dog sat.", "cat", 0, None),
    "a longer word": ("It takes 10 days now.", "It takes 100 days now.", "10", 0, None),
    "a decimal": ("It takes 10 days now.", "It takes 10.5 days now.", "10", 0, None),
    "a longer price": ("It is $10 now for all.", "It is $100 now for all.", "$10", 0, None),
    "part of an edited word": ("We tested it all.", "We tasted it all.", "te", 0, None),
    "a word inside it": (
        SENTENCE,
        SENTENCE.replace("costs", "always costs"),
        "plan costs",
        0,
        None,
    ),
    "removed": ("A a.\n\nThe cat sat.\n\nB b.", "A a.\n\nB b.", "cat", 0, None),
    "replaced by other text with the word": (
        "A a.\n\nWe fed the cat today.\n\nB b.",
        "A a.\n\nThis picture has no cat.\n\nB b.",
        *("cat", 0, None),
    ),
    "another block with the word": (
        "The cat sat.\n\nMy cat.",
        "Gone away.\n\nMy cat.",
        "cat",
        0,
        None,
    ),
    "the word elsewhere": (
        "the cat sat on the mat",
        "the dog sat on the cat mat",
        *("cat", 0, None),
    ),
    "the first of two goes": (
        "Same words here. Same words there.",
        "Same words there.",
        *("Same words", 0, None),
    ),
    "the first of two long ones goes": (
        "The quarterly revenue numbers here. The quarterly revenue numbers there.",
        "The quarterly revenue numbers there.",
        *("The quarterly revenue numbers", 0, None),
    ),
    "the other of two goes": (
        "Same words here. Same words there.",
        "Same words there.",
        *("Same words", 1, (1, 0)),
    ),
    "the second of two copies": (
        "Yes.\n\nA a.\n\nYes.\n\nB b.",
        "A a.\n\nYes.\n\nB b.",
        *("Yes", 1, (3, 0)),
    ),
    "the first of two copies": (
        "Yes.\n\nA a.\n\nYes.\n\nB b.",
        "A a.\n\nYes.\n\nB b.",
        *("Yes", 0, None),
    ),
    "a copy added": (
        "Intro.\n\nThe cat.",
        "Intro.\n\nThe cat.\n\nMore.\n\nThe cat.",
        "cat",
        0,
        (3, 4),
    ),
    "no spaces": (
        "\u4eca\u65e5\u306f\u6674\u308c\u3067\u3059",
        "\u660e\u65e5\u306f\u6674\u308c\u3067\u3059",
        "\u6674\u308c",
        0,
        (1, 3),
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_a_new_version(agent: Api, name: str) -> None:
    old, new, chosen, nth, expected = CASES[name]
    place = follow(agent, old, new, chosen, nth=nth)
    assert place == (expected and {"line": expected[0], "offset": expected[1]})


PARTED = "The river runs through the valley and out to the sea."
WHOLE = "runs through the valley and out to the sea"


@pytest.mark.parametrize("join", [False, True])
def test_a_paragraph_that_is_parted_or_joined(agent: Api, join: bool) -> None:
    parts = PARTED.replace("valley ", "valley\n\n")
    if join:
        assert follow(agent, parts, PARTED, "runs", "sea") == {"line": 1, "offset": 10}
    else:
        assert follow(agent, PARTED, parts, WHOLE) == {"line": 1, "offset": 10}


SHORT = "Red fox jumps."


@pytest.mark.parametrize("around", ["", "A a.\n\n{}\n\nB b."])
@pytest.mark.parametrize("parts", ["Red fox\n\njumps.", "Red\n\nfox\n\njumps."])
def test_a_short_paragraph_that_is_parted_or_joined(agent: Api, around: str, parts: str) -> None:
    parted, joined = ((around or "{}").format(text) for text in (parts, SHORT))
    assert follow(agent, joined, parted, "fox jumps") is not None
    agent.publish("a", "Else.", 2)
    [thread] = agent("GET", "/docs/a")[1]["threads"]
    assert words_now(agent, thread["id"]) is None
    for n, text in enumerate((joined, parted, joined), 3):
        agent.publish("a", text, n)
        assert (words_now(agent, thread["id"]) or "").split() == ["fox", "jumps"]


def test_a_selection_over_paragraphs_that_are_joined(agent: Api) -> None:
    assert follow(agent, "Red fox\n\njumps.", SHORT, "fox", "jumps") == {"line": 1, "offset": 4}


def test_words_that_are_there_very_often(agent: Api) -> None:
    ticks = "tick " * 200
    new = f"First.\n\n{ticks}\n\nEnd."
    assert follow(agent, ticks, new, "tick", nth=75) == {"line": 3, "offset": 375}


def test_an_edit_beside_words_that_are_there_very_often(agent: Api) -> None:
    ticks = "tick " * 200
    assert follow(agent, ticks, ticks + "tock", "tick", nth=75) == {"line": 1, "offset": 375}


def test_a_common_word_in_a_sentence_that_moved(agent: Api) -> None:
    many = "\n\n".join(f"This is the row {n} of the table." for n in range(300))
    sentence = "Only the heron waits for low water here."
    old, new = f"{sentence} It rains.\n\n{many}", f"It rains.\n\n{many}\n\nThen. {sentence}"
    assert follow(agent, old, new, "the") == {"line": 603, "offset": 11}


def test_several_blocks_in_a_new_version(agent: Api) -> None:
    old = "The first one here.\n\nThe second one.\n\nThe third one here."
    assert follow(agent, old, f"New.\n\n{old} Also.", "first", "third") == {"line": 3, "offset": 4}


@pytest.mark.parametrize(
    "new",
    [
        "The first one here.\n\nThe third one here.",
        "The first one here.\n\nThe second one.\n\nIn between.\n\nThe third one here.",
        "The first one here.\n\nThe 2nd one.\n\nThe third one here.",
        "The third one here.\n\nThe second one.\n\nThe first one here.",
    ],
)
def test_several_blocks_that_changed(agent: Api, new: str) -> None:
    old = "The first one here.\n\nThe second one.\n\nThe third one here."
    assert follow(agent, old, new, "first", "third") is None


def test_words_that_come_back(agent: Api, owner: Api) -> None:
    old, without = "Intro.\n\nThe cat sat here.", "Intro.\n\nThe dog sat here."
    agent.publish("a", old)
    thread = start(owner, pick(old, "cat"))[1]["id"]
    agent.publish("a", without, 1)
    assert words_now(owner, thread) is None
    now = owner("GET", f"/threads/{thread}")[1]["now"]
    assert (now["state"], now["line"]) == ("changed", 3)
    agent.publish("a", without + "\n\nMore.", 2)
    assert words_now(owner, thread) is None
    agent.publish("a", "New.\n\n" + old, 3)
    assert words_now(owner, thread) == "cat"


def test_a_late_selection_ends_up_where_an_early_one_did(agent: Api, owner: Api) -> None:
    versions = [RIVER]
    for a, b in [
        ("# The river", "New.\n\n# The river"),
        ("light", "dawn"),
        ("silent", "quiet"),
        ("quiet", "silent"),
    ]:
        versions.append(versions[-1].replace(a, b))
    chosen = [
        pick(RIVER, word, nth=n)
        for word, n in [("river", 1), ("river", 2), ("silent", 0), ("light", 0)]
    ]
    agent.publish("a", versions[0])
    early = [start(owner, one)[1]["id"] for one in chosen]
    for n, text in enumerate(versions[1:], 1):
        assert agent.publish("a", text, n)[0] == 200
    late = [start(owner, one, body="Late")[1]["id"] for one in chosen]

    def now(thread: str) -> Any:
        return owner("GET", f"/threads/{thread}")[1]["now"]

    assert [now(thread) for thread in early] == [now(thread) for thread in late]
    assert [now(thread)["selection"]["state"] for thread in late] == ["same"] * 3 + ["changed"]


def test_without_time_nothing_is_guessed(
    agent: Api, owner: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.publish("a", RIVER)
    agent.publish("a", RIVER + "\nMore.", 1)
    monkeypatch.setattr(threads, "SECONDS_TO_FOLLOW", -1.0)
    now = start(owner, pick(RIVER, "light"))[1]["now"]["selection"]
    assert now == {"state": "changed", "start": None, "end": None}


def test_a_picture_has_no_text(agent: Api, owner: Api) -> None:
    file = {"sha256": sha256(GIF).hexdigest()}
    agent.upload(GIF)
    markdown = "See ![the old bridge](a.gif) from here."
    body = {"title": "A", "markdown": markdown, "base": 0, "files": {"a.gif": file}}
    assert agent("PUT", "/docs/a", body)[0] == 201
    ends = {"start": {"line": 1, "offset": 5}, "end": {"line": 1, "offset": 9}}
    assert start(owner, {"quote": "from", **ends})[0] == 201


@pytest.mark.parametrize("seed", range(12))
def test_a_highlight_is_never_on_other_words(agent: Api, owner: Api, seed: int) -> None:
    luck = random.Random(seed)
    names = "ash bay cat dew elm fir".split()

    def sentence() -> str:
        return " ".join(luck.choice(names) for _ in range(luck.randint(2, 9)))

    paragraphs = [sentence() for _ in range(6)]
    agent.publish("a", "\n\n".join(paragraphs))
    made = []
    for version in range(1, 12):
        markdown = "\n\n".join(paragraphs)
        words = [token for token in text_of(markdown).tokens if token.word != selection.BORDER]
        for _ in range(3):
            i = luck.randrange(len(words))
            j = min(len(words) - 1, i + luck.randint(0, 4))
            text = text_of(markdown)
            points = [(words[i], words[i].start), (words[j], words[j].end)]
            a, b = (selection.Point(text.blocks[t.block].line, at) for t, at in points)
            chosen = {
                "quote": text.quote(selection.Span(a, b)),
                "start": a._asdict(),
                "end": b._asdict(),
            }
            status, thread = start(owner, chosen, version=version, request_id=f"{version}-{_}")
            assert status == 201, thread
            made.append((thread["id"], thread["written_on"]["selection"]["quote"]))
        for thread_id, quote in made:
            now = words_now(owner, thread_id)
            assert now is None or now.split() == quote.split()
        for _ in range(luck.randint(1, 3)):
            at = luck.randrange(len(paragraphs))
            match luck.randrange(4):
                case 0:
                    paragraphs.insert(at, sentence())
                case 1 if len(paragraphs) > 2:
                    del paragraphs[at]
                case 2:
                    paragraphs.append(paragraphs.pop(at))
                case _:
                    parts = paragraphs[at].split()
                    parts[luck.randrange(len(parts))] = luck.choice(names)
                    paragraphs[at] = " ".join(parts)
        if "\n\n".join(paragraphs) == markdown:
            paragraphs.append(sentence())
        assert agent.publish("a", "\n\n".join(paragraphs), version)[0] == 200
