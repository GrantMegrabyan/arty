"""Commenting from a selection, and copying code, with a real pointer and keyboard."""

from typing import Any

import pytest
from pages import Server, comment
from playwright.sync_api import Locator, Page, expect
from test_pages import browser, page, server, visitor  # noqa: F401

CODE = "\n\tdef sample():  # " + "long " * 60 + "\n\n    return '<b>&amp;</b>'\n\n"
PICTURE = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJ"
    "AAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
NOTES = f"""# Walk

The path follows the old wall down to the river and crosses it at the second bridge. After
the bridge it climbs again, and from the top you can see the whole valley and both farms.

Read the [field notes](/settings) first.

```python
{CODE}```

Site | Birds
--- | ---
West | Twelve

- ![]({PICTURE})
- Bring a coat.

The last paragraph.

    indented code
"""
WIDTHS = pytest.mark.parametrize("width", [390, 1360])


@pytest.fixture
def notes(page: Page, server: Server) -> Page:  # noqa: F811
    assert server.agent.publish("walk", NOTES, title="Walk")[0] == 201
    page.set_viewport_size({"width": 1360, "height": 800})
    page.goto("/d/walk")
    page.locator("article p").first.wait_for()
    return page


def offer(page: Page) -> Locator:  # noqa: F811
    return page.get_by_label("Comment on selection")


def point(block: Locator, text: str, after: bool = False) -> tuple[float, float]:
    """Where a character sits on the screen: the start of the text, or its end."""
    x, y = block.evaluate(
        """(block, [text, after]) => {
            const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT)
            while (walker.nextNode()) {
                const at = walker.currentNode.data.indexOf(text)
                if (at < 0) continue
                const range = document.createRange()
                range.setStart(walker.currentNode, after ? at + text.length - 1 : at)
                range.setEnd(walker.currentNode, after ? at + text.length : at + 1)
                const r = range.getBoundingClientRect()
                return [after ? r.right - 1 : r.left + 1, (r.top + r.bottom) / 2]
            }
        }""",
        [text, after],
    )
    return x, y


def drag(page: Page, start: tuple[float, float], end: tuple[float, float]) -> None:  # noqa: F811
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(*end, steps=6)
    expect(offer(page)).to_be_hidden()
    page.mouse.up()


def selected(page: Page) -> str:  # noqa: F811
    return str(page.evaluate("getSelection().toString()"))


def layout(page: Page) -> Any:  # noqa: F811
    """The button's box, and whether it is in the window and clear of the selection."""
    return page.evaluate("""() => {
        const b = document.querySelector(".offer").getBoundingClientRect()
        const top = document.querySelector("header").getBoundingClientRect().bottom
        const rects = [...getSelection().getRangeAt(0).getClientRects()]
        return {
            x: b.x, y: b.y, right: b.right, bottom: b.bottom, size: Math.min(b.width, b.height),
            inside: b.left >= 0 && b.right <= innerWidth && b.top >= top && b.bottom <= innerHeight,
            clear: rects.every(r => !r.width || r.right <= b.left || r.left >= b.right ||
                r.bottom <= b.top || r.top >= b.bottom)
        }
    }""")


def test_plain_clicks(notes: Page) -> None:
    for selector in ["h1", "p", "pre", "td", "li"]:
        notes.locator("article " + selector).first.click()
    notes.wait_for_timeout(400)
    expect(notes.locator("aside")).to_be_hidden()
    expect(offer(notes)).to_be_hidden()
    paragraph = notes.locator("article p").first
    x, y = point(paragraph, "follows")
    notes.mouse.dblclick(x + 5, y)
    assert selected(notes).strip() == "follows"
    expect(offer(notes)).to_be_visible()
    notes.mouse.click(x + 5, y, click_count=3)
    assert selected(notes).strip() == paragraph.inner_text()
    expect(offer(notes)).to_be_visible()
    expect(notes.locator("aside")).to_be_hidden()
    notes.get_by_text("field notes").click()
    expect(notes.locator("h1")).to_have_text("Settings")


def test_select_both_ways(notes: Page, server: Server) -> None:  # noqa: F811
    notes.context.grant_permissions(["clipboard-write", "clipboard-read"])
    paragraph = notes.locator("article p").first
    start, end = point(paragraph, "path"), point(paragraph, "climbs", after=True)
    for a, b, below in [(start, end, True), (end, start, False)]:
        drag(notes, a, b)
        expect(offer(notes)).to_be_visible()
        expect(notes.locator("aside")).to_be_hidden()
        at = layout(notes)
        assert at["inside"] and at["clear"] and at["size"] >= 28
        assert abs(at["x"] - b[0]) < 60 and abs(at["y"] - b[1]) < 60
        assert (at["y"] > b[1]) is below
        text = selected(notes)
        assert text.startswith("path") and text.endswith("climbs")
        notes.keyboard.press("Control+c")
        assert notes.evaluate("navigator.clipboard.readText()") == text
        notes.mouse.click(5, 700)
        expect(offer(notes)).to_be_hidden()
    drag(notes, start, end)
    offer(notes).click()
    expect(notes.locator("aside strong")).to_contain_text("Comment on selection")
    expect(notes.locator("aside blockquote")).to_have_text(text)
    expect(offer(notes)).to_be_hidden()
    notes.locator("textarea").fill("Which wall?")
    notes.locator(".primary").click()
    expect(notes.locator("aside section")).to_contain_text("Which wall?")
    (data,) = [data for method, _, data in server.calls if method == "POST"]
    assert set(data) == {"body", "request_id", "version", "line", "selection"}
    assert " ".join(data["selection"]["quote"].split()) == text
    assert data["line"] == 3 and data["version"] == 1


def test_several_passages(notes: Page) -> None:
    first, last = notes.locator("article p").first, notes.locator("article p").nth(1)
    drag(notes, point(last, "first"), point(first, "valley"))
    offer(notes).click()
    expect(notes.locator("aside blockquote")).to_have_text(
        "valley and both farms.\nRead the field notes"
    )


def test_window_edges(notes: Page, server: Server) -> None:  # noqa: F811
    text = "\n\n".join(f"Mark {n} " + "reeds and water " * 14 + f"end{n}" for n in range(30))
    assert server.agent.publish("edges", text)[0] == 201
    for width in (1360, 700, 390):
        notes.set_viewport_size({"width": width, "height": 700})
        notes.goto("/d/edges")
        block = notes.locator("article p").nth(8)
        for corner in ("start", "end"):
            block.evaluate(
                """(e, corner) => {
                    e.scrollIntoView({block: corner})
                    const header = document.querySelector("header").offsetHeight
                    scrollBy(0, corner === "start" ? -header - 2 : 0)
                }""",
                corner,
            )
            a, b = point(block, "Mark"), point(block, "end8", after=True)
            for start, stop in [(a, b), (b, a)]:
                drag(notes, start, stop)
                expect(offer(notes)).to_be_visible()
                at = layout(notes)
                assert at["inside"], (width, corner, at)
                assert at["clear"], (width, corner, at)
                notes.keyboard.press("Escape")
                notes.evaluate("getSelection().removeAllRanges()")
        drag(notes, point(block, "Mark"), point(block, "end8", after=True))
        block.evaluate("e => scrollBy(0, e.getBoundingClientRect().top - innerHeight / 2)")
        notes.wait_for_function("""() => {
            const text = getSelection().getRangeAt(0).getBoundingClientRect()
            const button = document.querySelector(".offer").getBoundingClientRect()
            return button.top > text.top - 60 && button.top < text.bottom + 20
        }""")
        notes.evaluate("scrollTo(0, 0)")
        expect(offer(notes)).to_be_hidden()


def test_keyboard(notes: Page) -> None:
    paragraph = notes.locator("article p").first
    drag(notes, point(paragraph, "path"), point(paragraph, "pa", after=True))
    for _ in range(2):
        notes.keyboard.press("Shift+ArrowRight")
    assert selected(notes) == "path"
    button = notes.get_by_role("button", name="Comment on selection")
    notes.keyboard.press("Tab")
    expect(button).to_be_focused()
    assert selected(notes) == "path"
    notes.keyboard.press("Shift+Tab")
    expect(paragraph).to_be_focused()
    notes.keyboard.press("Tab")
    notes.keyboard.press("Tab")
    expect(notes.locator("article p").nth(1)).to_be_focused()
    notes.keyboard.press("Tab")
    expect(notes.get_by_text("field notes")).to_be_focused()
    button.focus()
    notes.keyboard.press("Escape")
    expect(button).to_be_hidden()
    expect(paragraph).to_be_focused()
    assert selected(notes) == "path"
    notes.keyboard.press("Shift+ArrowRight")
    notes.keyboard.press("Tab")
    notes.keyboard.press("Enter")
    expect(notes.locator("aside blockquote")).to_have_text("path")
    expect(button).to_be_hidden()
    notes.keyboard.press("Escape")
    expect(notes.locator("aside")).to_be_hidden()
    paragraph.press("Enter")
    expect(notes.locator("aside strong")).to_contain_text("Comment on passage")


def test_late_selection_event(notes: Page) -> None:
    paragraph = notes.locator("article p").first
    button = offer(notes)
    late = "document.dispatchEvent(new Event('selectionchange'))"
    drag(notes, point(paragraph, "path"), point(paragraph, "follows", after=True))
    notes.keyboard.press("Tab")
    expect(button).to_be_focused()
    notes.keyboard.press("Tab")
    expect(notes.locator("article p").nth(1)).to_be_focused()
    # The browser can report the selection after the focus has moved on.
    notes.evaluate(late)
    notes.keyboard.press("Tab")
    expect(notes.get_by_text("field notes")).to_be_focused()
    notes.evaluate(late)
    expect(button).to_be_visible()
    # A new selection offers the button again.
    drag(notes, point(paragraph, "wall"), point(paragraph, "river", after=True))
    notes.keyboard.press("Tab")
    expect(button).to_be_focused()
    notes.keyboard.press("Escape")
    notes.evaluate(late)
    expect(button).to_be_hidden()
    # Keys pressed before the event act on the selection as it is.
    early = """([key, first]) => {
        const [a, b] = document.querySelectorAll("article p")
        getSelection().setBaseAndExtent(b.firstChild, 4, (first ? a : b).firstChild, 0)
        const button = document.querySelector(".offer")
        if (key === "click") button.click()
        else document.body.dispatchEvent(new KeyboardEvent("keydown", {key, bubbles:true}))
    }"""
    notes.evaluate(early, ["Escape", False])
    notes.wait_for_timeout(100)
    expect(button).to_be_hidden()
    notes.locator("article p").nth(1).select_text()
    expect(button).to_be_visible()
    notes.evaluate(early, ["click", True])
    expect(notes.locator("aside blockquote")).to_contain_text("both farms.")


@WIDTHS
def test_copy_code(notes: Page, server: Server, width: int) -> None:  # noqa: F811
    notes.context.grant_permissions(["clipboard-write", "clipboard-read"])
    notes.set_viewport_size({"width": width, "height": 800})
    pre = notes.locator("article pre").first
    copy = notes.locator("article").get_by_role("button", name="Copy code")
    expect(copy).to_have_count(2)
    copy.first.click()
    expect(notes.get_by_role("button", name="Copied")).to_be_visible()
    expect(notes.get_by_role("status")).to_have_text("Copied")
    assert notes.evaluate("navigator.clipboard.readText()") == CODE[:-1]
    expect(copy).to_have_count(2)
    copy.last.press("Enter")
    expect(notes.get_by_role("button", name="Copied")).to_be_visible()
    assert notes.evaluate("navigator.clipboard.readText()") == "indented code"
    expect(notes.locator("aside")).to_be_hidden()

    # The button must not cover code, wherever a long line is scrolled to.
    for scroll in (0, 400, 10_000):
        assert pre.evaluate(
            """(pre, scroll) => {
                pre.scrollLeft = scroll
                const code = pre.getBoundingClientRect()
                const copy = pre.parentElement.querySelector(".copy").getBoundingClientRect()
                return copy.bottom <= code.top || copy.left >= code.right
            }""",
            scroll,
        )
    pre.evaluate("e => e.scrollLeft = 0")
    drag(notes, point(pre, "def"), point(pre, "sample", after=True))
    assert selected(notes) == "def sample"
    notes.keyboard.press("Control+c")
    assert notes.evaluate("navigator.clipboard.readText()") == "def sample"
    offer(notes).click()
    assert notes.locator("aside blockquote").text_content() == "def sample"
    notes.locator("textarea").fill("Use this:\n\n```\none\ntwo\n```")
    notes.locator(".primary").click()
    notes.locator("aside section").get_by_role("button", name="Copy code").click()
    notes.wait_for_function("async () => await navigator.clipboard.readText() === 'one\\ntwo'")


def test_copy_refused(notes: Page) -> None:
    notes.evaluate("() => { navigator.clipboard.writeText = () => Promise.reject(Error('no')) }")
    notes.locator("article").get_by_role("button", name="Copy code").first.click()
    expect(notes.get_by_role("status")).to_have_text("Clipboard unavailable")
    expect(notes.get_by_role("button", name="Copied")).to_have_count(0)


@WIDTHS
def test_commented_passage(notes: Page, server: Server, width: int) -> None:  # noqa: F811
    notes.set_viewport_size({"width": width, "height": 800})
    for line in (3, 6):
        data = dict(version=1, line=line, body=f"On line {line}", request_id=str(line))
        assert server.agent("POST", "/docs/walk/threads", data)[0] == 201
    notes.reload()
    paragraph = notes.locator('[data-line="3"]')
    aside = notes.locator("aside")
    x, y = point(paragraph, "follows")
    notes.mouse.dblclick(x + 5, y)
    assert selected(notes).strip() == "follows"
    notes.wait_for_timeout(400)
    expect(aside).to_be_hidden()
    # This click only ends the selection. The next one leads to the thread.
    notes.mouse.click(x + 5, y)
    notes.wait_for_timeout(400)
    expect(aside).to_be_hidden()
    drag(notes, (x, y), point(paragraph, "wall", after=True))
    notes.wait_for_timeout(400)
    expect(aside).to_be_hidden()
    notes.evaluate("getSelection().removeAllRanges()")
    notes.mouse.click(x + 5, y)
    expect(aside.locator("section")).to_contain_text("On line 3")
    notes.keyboard.press("Escape")
    comment(paragraph)
    expect(aside.locator("strong")).to_contain_text("Comment on selection")
    notes.keyboard.press("Escape")
    notes.get_by_text("field notes").click()
    expect(notes.locator("h1")).to_have_text("Settings")


def test_table_and_picture(notes: Page, server: Server) -> None:  # noqa: F811
    cell = notes.locator("tbody td").first
    row = notes.locator("tbody tr")
    drag(notes, point(cell, "West"), point(cell, "West", after=True))
    offer(notes).click()
    expect(notes.locator("aside blockquote")).to_have_text("West")
    expect(row).not_to_have_class("selected")
    notes.keyboard.press("Escape")
    picture = notes.get_by_role("button", name="Comment on picture")
    expect(picture).to_have_count(1)
    line = picture.evaluate("e => e.closest('[data-line]').dataset.line")
    picture.click()
    notes.locator("textarea").fill("Which bird is this?")
    notes.locator(".primary").click()
    expect(notes.locator("aside section")).to_contain_text("Which bird is this?")
    assert [data["line"] for m, _, data in server.calls if m == "POST"] == [int(line)]


def test_no_button_elsewhere(notes: Page, server: Server) -> None:  # noqa: F811
    notes.locator("header h1").select_text()
    notes.wait_for_timeout(100)
    expect(offer(notes)).to_be_hidden()
    notes.locator("article p").first.select_text()
    expect(offer(notes)).to_be_visible()
    notes.keyboard.press("m")
    expect(offer(notes)).to_be_hidden()
    notes.locator(".source span").last.select_text()
    notes.wait_for_timeout(100)
    expect(offer(notes)).to_be_hidden()
    assert server.agent.publish("walk", "Later", 1)[0] == 200
    notes.goto("/d/walk?version=1")
    notes.locator("article p").first.select_text()
    notes.wait_for_timeout(100)
    expect(offer(notes)).to_be_hidden()
    expect(notes.get_by_role("button", name="Comment on picture")).to_have_count(0)


def test_touch(notes: Page) -> None:
    notes.set_viewport_size({"width": 390, "height": 800})
    paragraph = notes.locator("article p").first
    paragraph.tap()
    notes.wait_for_timeout(400)
    expect(notes.locator("aside")).to_be_hidden()
    # A long press selects without a click. Its menu and handles are next to the text.
    paragraph.evaluate("e => getSelection().selectAllChildren(e)")
    expect(offer(notes)).to_be_visible()
    at = layout(notes)
    assert at["inside"] and at["clear"] and at["size"] >= 40
    assert at["bottom"] > 780 and at["right"] > 370
    # Some phones clear the selection before the click arrives.
    offer(notes).evaluate("""e => {
        e.dispatchEvent(new PointerEvent("pointerdown", {bubbles:true, pointerType:"touch"}))
        getSelection().removeAllRanges()
        document.dispatchEvent(new Event("selectionchange"))
        e.dispatchEvent(new PointerEvent("pointerup", {bubbles:true, pointerType:"touch"}))
        e.click()
    }""")
    expect(notes.locator("aside strong")).to_contain_text("Comment on selection")
    expect(offer(notes)).to_be_hidden()


def test_large_selection(notes: Page) -> None:
    # As many boxes as a very long code block has, without the time to lay one out.
    notes.evaluate("""() => {
        const measure = Range.prototype.getClientRects
        Range.prototype.getClientRects = function() {
            const rects = [...measure.call(this)]
            return Array.from({length:200000}, (_, i) => rects[i % rects.length])
        }
    }""")
    paragraph = notes.locator("article p").first
    end = point(paragraph, "climbs", after=True)
    drag(notes, point(paragraph, "path"), end)
    expect(offer(notes)).to_be_visible()
    at = layout(notes)
    assert at["inside"] and at["clear"]
    assert abs(at["x"] - end[0]) < 60 and abs(at["y"] - end[1]) < 60
