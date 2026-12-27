"""The highlight of a comment on exact words, and its thread, with a real pointer."""

import re
from typing import Any

import pytest
from conftest import Api
from pages import RIVER, Server
from playwright.sync_api import Locator, Page, expect
from test_pages import browser, page, server, visitor  # noqa: F401
from test_selection import drag, offer, point, selected

from arty.render import shown

TEXT = """# Walk

The path follows the old wall down to the river and crosses it at the second bridge. After
the bridge it climbs again, and from the top you can see the whole valley and both farms.

Take the **narrow gate** by [the mill](/settings), then run `make path` twice.

- Bring a coat.
- Bring some bread.

```python
def walk(path):
    return path
```

Site | Birds
--- | ---
West | Twelve
East | Three

The last bridge is closed.
"""
WIDTHS = pytest.mark.parametrize("width", [390, 1360])
NAMES = ("comment", "comment-overlap", "comment-active")


@pytest.fixture
def walk(page: Page, server: Server) -> Page:  # noqa: F811
    assert server.agent.publish("walk", TEXT, title="Walk")[0] == 201
    page.set_viewport_size({"width": 1360, "height": 900})
    page.goto("/d/walk")
    page.locator("article p").first.wait_for()
    return page


def lit(page: Page, name: str) -> list[str]:  # noqa: F811
    """What is highlighted in this way, as the reader sees it."""
    found = page.evaluate(
        """name => [...(CSS.highlights.get(name) || [])].map(r => r.toString()).sort()""", name
    )
    return [" ".join(text.split()) for text in found]


def state(page: Page) -> tuple[list[str], ...]:  # noqa: F811
    return tuple(lit(page, name) for name in NAMES)


def select(page: Page, first: str, last: str = "") -> None:  # noqa: F811
    blocks = page.locator("article [data-line]")
    begin = blocks.filter(has_text=first).last
    end = blocks.filter(has_text=last).last if last else begin
    end.scroll_into_view_if_needed()
    drag(page, point(begin, first), point(end, last or first, after=True))


def write(page: Page, body: str, first: str, last: str = "") -> None:  # noqa: F811
    select(page, first, last)
    offer(page).click()
    page.locator("textarea").fill(body)
    page.locator(".primary").click()
    expect(page.locator("aside section")).to_contain_text(body)


def close(page: Page) -> None:  # noqa: F811
    page.keyboard.press("Escape")
    expect(page.locator("aside")).to_be_hidden()


def click(page: Page, text: str) -> None:  # noqa: F811
    block = page.locator("article [data-line]").filter(has_text=text).last
    block.scroll_into_view_if_needed()
    x, y = point(block, text)
    page.mouse.click(x + 2, y)


def body(page: Page) -> Locator:  # noqa: F811
    """The first comment of the open thread."""
    expect(page.locator("aside")).to_be_visible()
    return page.locator("aside section").first


@pytest.mark.parametrize(
    ("first", "last", "expected"),
    [
        ("rosse", "", ["rosse"]),
        ("old wall down", "", ["old wall down"]),
        ("Take the", "narrow", ["Take the narrow"]),
        ("ow gate", "the mil", ["ow gate by the mil"]),
        ("run make", "", None),
        ("walk", "return", ["walk(path): return"]),
        ("both farms", "narrow", ["Take the narrow", "both farms."]),
        ("coat", "some", ["Bring some", "coat."]),
        ("West", "Twelve", ["West Twelve"]),
        ("Twelve", "East", ["East", "Twelve"]),
        ("bread", "def", ["bread.", "def"]),
    ],
)
def test_only_the_selected_characters(
    walk: Page, first: str, last: str, expected: list[str] | None
) -> None:
    if expected is None:
        first, last, expected = "run", "make", ["run make"]
    select(walk, first, last)
    chosen = selected(walk)
    offer(walk).click()
    expect(walk.locator("textarea")).to_be_visible()
    # It is there while the comment is being written, and stays.
    assert state(walk) == ([], [], expected)
    expect(walk.locator("article .selected")).to_have_count(0)
    quote = walk.locator("aside blockquote")
    assert " ".join((quote.text_content() or "").split()) == " ".join(chosen.split())
    walk.locator("textarea").fill("Why?")
    walk.locator(".primary").click()
    expect(walk.locator("aside section")).to_contain_text("Why?")
    assert state(walk) == ([], [], expected)
    assert " ".join((quote.text_content() or "").split()) == " ".join(chosen.split())
    close(walk)
    assert state(walk) == (expected, [], [])
    walk.reload()
    walk.locator(".note").wait_for()
    assert state(walk) == (expected, [], [])


@pytest.mark.parametrize(("language", "last"), [("python", "path"), ("", "path"), ("", "return")])
def test_spaces_in_code(walk: Page, server: Server, language: str, last: str) -> None:  # noqa: F811
    code = f"```{language}\ndef walk(path):\n    return path\n\n    # more\n```"
    assert server.agent.publish("code", code)[0] == 201
    walk.goto("/d/code")
    block = walk.locator("article pre")
    x, y = point(block, "return")
    width = point(block, "def", after=True)[0] - point(block, "def")[0] + 2
    end = point(block, "return path", after=True) if last == "path" and not language else None
    drag(walk, (x - width * 4 / 3 + 1, y), end or point(block, "return", after=True))
    chosen = selected(walk)
    assert chosen.startswith("    return")
    offer(walk).click()
    walk.locator("textarea").fill("Four?")
    walk.locator(".primary").click()
    expect(walk.locator("aside section")).to_contain_text("Four?")
    assert walk.locator("aside blockquote").text_content() == chosen
    exact = "[...CSS.highlights.get('comment')].map(r => r.toString())"
    close(walk)
    walk.reload()
    walk.locator(".note").wait_for()
    assert walk.evaluate(exact) == [chosen]


def test_indentation_after_a_paragraph(walk: Page, server: Server) -> None:  # noqa: F811
    code = "Intro here.\n\n```\n\n    return path\n    more\n```\n\nLast one."
    assert server.agent.publish("code", code)[0] == 201
    walk.goto("/d/code")
    for first, last, quote in [
        ("here", "return", "here.\n    return"),
        ("Intro", "Last", "Intro here.\n    return path\n    more\nLast"),
    ]:
        write(walk, "Why?", first, last)
        assert walk.locator("aside blockquote").text_content() == quote
        ranges = "[...CSS.highlights.get('comment-active')].map(r => r.toString()).join('\\n')"
        assert walk.evaluate(ranges) == quote
        close(walk)


def test_the_second_of_the_same_words(walk: Page) -> None:
    paragraph = walk.locator("article p").first
    x, y = paragraph.evaluate("""p => {
        const at = p.firstChild.data.lastIndexOf("bridge")
        const range = document.createRange()
        range.setStart(p.firstChild, at)
        range.setEnd(p.firstChild, at + 6)
        const r = range.getBoundingClientRect()
        return [r.left, (r.top + r.bottom) / 2]
    }""")
    width = point(paragraph, "bridge", after=True)[0] - point(paragraph, "bridge")[0]
    drag(walk, (x + 1, y), (x + width, y))
    offer(walk).click()
    walk.locator("textarea").fill("The second one")
    walk.locator(".primary").click()
    expect(walk.locator("aside section")).to_contain_text("The second one")
    assert lit(walk, "comment-active") == ["bridge"]
    close(walk)
    walk.reload()
    walk.locator(".note").wait_for()
    [left, top] = walk.evaluate("""() => {
        const [range] = CSS.highlights.get("comment")
        const r = range.getBoundingClientRect()
        return [r.left, r.top + r.height / 2]
    }""")
    assert abs(left - x) < 1 and abs(top - y) < 1


def test_highlight_and_thread_go_together(walk: Page) -> None:
    write(walk, "Which wall?", "old wall")
    write(walk, "How many farms?", "both farms")
    close(walk)
    assert state(walk) == (["both farms", "old wall"], [], [])
    # Each note is beside its own words, not at the start of the paragraph.
    tops = """() => [...document.querySelectorAll(".notes")].map(n => n.getBoundingClientRect().top)
        .sort((a, b) => a - b)"""
    wall = point(walk.locator("article p").first, "old wall")[1]
    assert abs(walk.evaluate(tops)[0] - wall) < 30
    click(walk, "both farms")
    expect(body(walk)).to_contain_text("How many farms?")
    assert state(walk) == (["old wall"], [], ["both farms"])
    farms = point(walk.locator("article p").first, "both farms")[1]
    aside = walk.locator("aside").bounding_box()
    assert aside and abs(aside["y"] - farms) < 30
    # Its neighbour is opened from its note, by pointer or by keyboard.
    walk.locator(".note").filter(has_text="Which wall?").click()
    expect(body(walk)).to_contain_text("Which wall?")
    assert lit(walk, "comment-active") == ["old wall"]
    close(walk)
    walk.locator(".note-title").nth(1).focus()
    [active] = lit(walk, "comment-active")
    assert active in walk.locator(".note.linked .quote").inner_text()
    expect(walk.locator("aside")).to_be_hidden()
    walk.keyboard.press("Enter")
    expect(walk.locator("aside blockquote")).to_have_text(active)
    close(walk)
    walk.locator("article > .markdown > p").last.click()
    assert lit(walk, "comment-active") == []


@WIDTHS
def test_overlapping_comments(walk: Page, width: int) -> None:
    walk.set_viewport_size({"width": width, "height": 900})
    write(walk, "The long one", "old wall down to the river")
    close(walk)
    write(walk, "The short one", "wall down")
    close(walk)
    write(walk, "Across", "the river and crosses")
    close(walk)
    everything = ["old wall down to the river", "the river and crosses", "wall down"]
    assert state(walk) == (everything, ["the river", "wall down"], [])
    click(walk, "wall down")
    expect(body(walk)).to_contain_text("The short one")
    assert lit(walk, "comment-active") == ["wall down"]
    # The one below is still reachable from here.
    walk.locator(".tabs button").filter(has_text="Thread 1").click()
    expect(body(walk)).to_contain_text("The long one")
    assert lit(walk, "comment-active") == ["old wall down to the river"]
    close(walk)
    click(walk, "old wall")
    expect(body(walk)).to_contain_text("The long one")
    close(walk)
    click(walk, "crosses")
    expect(body(walk)).to_contain_text("Across")
    close(walk)
    click(walk, "second bridge")
    walk.wait_for_timeout(400)
    expect(walk.locator("aside")).to_be_hidden()


def test_resolved(walk: Page) -> None:
    write(walk, "Which wall?", "old wall")
    walk.get_by_text("Resolve", exact=True).click()
    expect(walk.get_by_text("Reopen", exact=True)).to_be_visible()
    assert state(walk) == ([], [], [])
    close(walk)
    click(walk, "old wall")
    walk.wait_for_timeout(400)
    expect(walk.locator("aside")).to_be_hidden()
    walk.get_by_label("Show resolved threads").click()
    assert state(walk) == ([], [], [])
    walk.locator(".note.resolved .note-title").click()
    expect(walk.locator("aside blockquote")).to_have_text("old wall")
    assert state(walk) == ([], [], ["old wall"])
    walk.get_by_text("Reopen", exact=True).click()
    expect(walk.get_by_text("Resolve", exact=True)).to_be_visible()
    close(walk)
    assert state(walk) == (["old wall"], [], [])


@WIDTHS
def test_a_later_version(walk: Page, server: Server, width: int) -> None:  # noqa: F811
    walk.set_viewport_size({"width": width, "height": 900})
    write(walk, "Edited", "second bridge")
    close(walk)
    write(walk, "Kept", "whole valley")
    close(walk)
    write(walk, "Moved", "some bread")
    close(walk)
    write(walk, "Gone", "last bridge")
    close(walk)
    later = TEXT.replace("second bridge", "third bridge").replace("from the top", "up there")
    later = later.replace("- Bring some bread.\n", "").replace("\nThe last bridge is closed.\n", "")
    later = later.replace("# Walk\n", "# Walk\n\nNew text comes first.\n\n1. Bring some bread.\n")
    assert server.agent.publish("walk", later, 1, "Walk")[0] == 200
    walk.goto("/d/walk")
    walk.locator(".note").first.wait_for()
    assert state(walk) == (["some bread", "whole valley"], [], [])
    note = walk.locator(".note").filter(has_text="Edited")
    expect(note).to_contain_text("Text changed since v1. It read:")
    expect(note).to_contain_text("second bridge")
    note.locator(".note-title").click()
    expect(walk.locator("aside .notice")).to_contain_text("The text has changed since v1")
    expect(walk.locator("aside blockquote")).to_have_text("second bridge")
    expect(walk.locator(".beside")).to_contain_text("third bridge")
    assert lit(walk, "comment-active") == []
    close(walk)
    walk.locator(".excerpt").filter(has_text="last bridge").click()
    expect(walk.locator("aside blockquote")).to_have_text("last bridge")
    expect(body(walk)).to_contain_text("Gone")
    walk.goto("/d/walk?version=1")
    walk.locator(".note").first.wait_for()
    assert lit(walk, "comment") == ["last bridge", "second bridge", "some bread", "whole valley"]


@WIDTHS
def test_beside_a_comment_on_the_passage(
    walk: Page,
    server: Server,  # noqa: F811
    owner: Api,
    width: int,
) -> None:
    walk.set_viewport_size({"width": width, "height": 900})
    old = dict(version=1, line=3, body="On all of it", request_id="old")
    assert owner("POST", "/docs/walk/threads", old)[0] == 201
    write(walk, "On the wall", "old wall")
    close(walk)
    assert lit(walk, "comment") == ["old wall"]
    paragraph = walk.locator('[data-line="3"]')
    expect(paragraph).to_have_class(re.compile("annotated"))
    click(walk, "climbs")
    expect(body(walk)).to_contain_text("On all of it")
    expect(paragraph).to_have_class(re.compile("selected"))
    close(walk)
    click(walk, "old wall")
    expect(body(walk)).to_contain_text("On the wall")
    expect(paragraph).not_to_have_class(re.compile("selected"))
    close(walk)
    paragraph.press("Enter")
    expect(walk.locator("aside strong")).to_contain_text("Comment on passage")
    walk.locator("textarea").fill("Whole again")
    walk.locator(".primary").click()
    expect(walk.locator("aside section")).to_contain_text("Whole again")
    sent = [data for method, _, data in server.calls if method == "POST"][-1]
    assert sent["line"] == 3 and "selection" not in sent


def test_ordinary_use_goes_on(walk: Page) -> None:
    walk.context.grant_permissions(["clipboard-write", "clipboard-read"])
    before = walk.locator("article > .markdown").inner_html()
    write(walk, "Why?", "old wall down")
    close(walk)
    assert walk.locator("article > .markdown").inner_html() == before
    paragraph = walk.locator("article p").first
    x, y = point(paragraph, "wall")
    walk.mouse.dblclick(x + 3, y)
    assert selected(walk).strip() == "wall"
    walk.wait_for_timeout(400)
    expect(walk.locator("aside")).to_be_hidden()
    walk.keyboard.press("Control+c")
    copied = """async () => {
        const [item] = await navigator.clipboard.read()
        return (await item.getType("text/plain")).text()
    }"""
    assert walk.evaluate(copied).strip() == "wall"
    write(walk, "A link", "by", "the mill")
    close(walk)
    walk.get_by_text("the mill", exact=True).first.click()
    expect(walk.locator("h1")).to_have_text("Settings")


def test_a_draft_comes_back(walk: Page) -> None:
    select(walk, "old wall")
    offer(walk).click()
    walk.locator("textarea").fill("Half a thou")
    close(walk)
    assert state(walk) == ([], [], [])
    walk.reload()
    resume = walk.get_by_role("button", name='Resume draft on "old wall"')
    resume.click()
    expect(walk.locator("textarea")).to_have_value("Half a thou")
    assert lit(walk, "comment-active") == ["old wall"]
    walk.locator(".primary").click()
    expect(walk.locator("aside section")).to_contain_text("Half a thou")
    expect(resume).to_have_count(0)
    assert lit(walk, "comment-active") == ["old wall"]


def test_a_draft_through_a_new_version(walk: Page, server: Server) -> None:  # noqa: F811
    select(walk, "old wall")
    offer(walk).click()
    walk.locator("textarea").fill("Which one?")
    assert server.agent.publish("walk", "New.\n\n" + TEXT, 1, "Walk")[0] == 200
    walk.locator(".primary").click()
    expect(walk.locator("aside section")).to_contain_text("Which one?")
    assert lit(walk, "comment-active") == ["old wall"]
    select(walk, "whole valley")
    offer(walk).click()
    walk.locator("textarea").fill("Late")
    walk.reload()
    walk.get_by_role("button", name="Resume draft from v1").click()
    expect(walk.locator("aside blockquote")).to_have_text("whole valley")
    walk.locator(".primary").click()
    expect(walk.locator("aside section")).to_contain_text("Late")
    walk.reload()
    walk.locator(".note").first.wait_for()
    assert sorted(sum(state(walk), [])) == ["old wall", "whole valley"]


def test_too_much_text(walk: Page, server: Server) -> None:  # noqa: F811
    assert server.agent.publish("long", "River. " * 1500)[0] == 201
    walk.goto("/d/long")
    walk.locator("article p").select_text()
    offer(walk).click()
    expect(walk.locator("aside")).to_contain_text("Select up to 10,000 characters")
    expect(walk.locator("textarea")).to_have_count(0)


def test_characters_of_two_units(walk: Page, server: Server) -> None:  # noqa: F811
    assert server.agent.publish("signs", "\U0001f985\U0001f426 birds \U0001f33e here")[0] == 201
    walk.goto("/d/signs")
    write(walk, "Which?", "birds \U0001f33e")
    close(walk)
    walk.reload()
    walk.locator(".note").wait_for()
    assert lit(walk, "comment") == ["birds \U0001f33e"]


def test_a_quote_is_text(walk: Page, server: Server) -> None:  # noqa: F811
    attack = '<img src=x onerror="window.bad=1">'
    assert server.agent.publish("html", f"See {attack} there")[0] == 201
    walk.goto("/d/html")
    write(walk, "Hm", attack)
    expect(walk.locator("aside blockquote")).to_have_text(attack)
    close(walk)
    expect(walk.locator(".note .quote")).to_have_text(attack)
    expect(walk.locator("main img")).to_have_count(0)
    assert not walk.evaluate("window.bad")


def test_a_hundred_comments(walk: Page, server: Server, owner: Api) -> None:  # noqa: F811
    text = "\n\n".join(
        f"Mark {n} stands by the reeds. " + "Water runs on. " * 25 for n in range(300)
    )
    assert server.agent.publish("many", text)[0] == 201
    for n in range(100):
        at = len(f"Mark {n * 3} stands by ")
        chosen: dict[str, Any] = {
            "quote": "the reeds",
            "start": {"line": n * 6 + 1, "offset": at},
            "end": {"line": n * 6 + 1, "offset": at + 9},
        }
        sent = dict(version=1, body=f"No {n}", request_id=f"many-{n}", selection=chosen)
        assert owner("POST", "/docs/many/threads", sent)[0] == 201
    walk.goto("/d/many")
    walk.locator(".note").nth(99).wait_for()
    assert lit(walk, "comment") == ["the reeds"] * 100
    opened = walk.evaluate("performance.now()")
    # Frames while the page scrolls from end to end, and the time to open a thread.
    slowest = walk.evaluate("""async () => {
        let last = performance.now(), slowest = 0
        for (let i = 0; i < 60; i++) {
            scrollTo(0, document.body.scrollHeight * i / 60)
            await new Promise(requestAnimationFrame)
            const now = performance.now()
            slowest = Math.max(slowest, now - last)
            last = now
        }
        return slowest
    }""")
    took = walk.evaluate("""() => {
        const start = performance.now()
        document.querySelectorAll(".note-title")[50].click()
        document.querySelector("aside").getBoundingClientRect()
        return performance.now() - start
    }""")
    print(f"open {opened:.0f} ms, slowest frame {slowest:.0f} ms, thread {took:.0f} ms")
    assert opened < 10_000 and slowest < 1000 and took < 1000


def test_the_server_and_the_browser_see_the_same_text(
    walk: Page,
    server: Server,  # noqa: F811
) -> None:
    nested = (
        "- one\n  - two **deep**\n\n    ```\n    a\n\n      b\n    ```\n- three\n\n1. x\n\n   y\n"
    )
    signs = 'A &amp; B &copy; <b>c</b> `d  e` "f"  \ng\\\nh \U0001f985 ![i](j) [k](l "m") <https://n.example>\n'
    quoted = "> o\n> - p\n>\n> q\n\n***\n\n~~r~~ _s_\n\nT | U\n:-: | ---\n`v` | w \\| x\n | y\n"
    markdown = "\n\n".join([TEXT, nested, signs, quoted, "    code <&>\n\n\tmore", RIVER])
    assert server.agent.publish("same", markdown)[0] == 201
    walk.goto("/d/same")
    walk.locator("article p").first.wait_for()
    seen = walk.evaluate("""async () => {
        const {textNodes} = await import("/site/highlight.js")
        return [...document.querySelectorAll("article [data-line]")].map(block =>
            [Number(block.dataset.line), textNodes(block).map(node => node.data).join("")])
    }""")
    assert [tuple(one) for one in seen] == [(b.line, b.text) for b in shown(markdown)]
