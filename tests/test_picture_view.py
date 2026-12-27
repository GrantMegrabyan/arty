"""Reading pictures: the grid, the enlarged view, two side by side, and pictures in Markdown."""

import re
import struct
import zlib
from hashlib import sha256
from typing import Any

import pytest
from conftest import Api
from pages import Server
from playwright.sync_api import Page, expect
from test_pages import browser, page, server, visitor  # noqa: F401

WIDTHS = pytest.mark.parametrize("width", [390, 1360])
NAMES = ["before.png", "after.png", "more/tall.png", "drawing.svg", "false.png"]
TEXT = "# Report\n\n![Before](before.png)\n\nIt has ![a dot](drawing.svg) in it.\n"


def png(width: int, height: int, grey: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        end = struct.pack(">I", zlib.crc32(kind + data))
        return struct.pack(">I", len(data)) + kind + data + end

    rows = (b"\0" + bytes([grey]) * width) * height
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    parts = (chunk(b"IHDR", header), chunk(b"IDAT", zlib.compress(rows)), chunk(b"IEND", b""))
    return b"\x89PNG\r\n\x1a\n" + b"".join(parts)


def publish(api: Api, base: int = 0, grey: int = 90, markdown: str | None = None) -> None:
    def sent(data: bytes) -> dict[str, str]:
        assert api.upload(data)[0] == 204
        return {"sha256": sha256(data).hexdigest()}

    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"/>'
    made = [sent(png(800, 500, grey)), sent(png(800, 500, 200)), sent(png(300, 900, 50)), svg]
    files = dict(zip(NAMES, [*made, sent(b"<!doctype html>")], strict=True))
    more = {} if markdown is None else {"markdown": markdown}
    body = {"title": "Pictures", "files": files, "base": base, **more}
    assert api("PUT", "/docs/shown", body)[0] in (200, 201)


def address(version: int, name: str) -> re.Pattern[str]:
    return re.compile(f"^/picture/shown/{version}/[0-9a-f]{{64}}/{re.escape(name)}$")


def large(page: Page) -> Any:  # noqa: F811
    return page.locator(".enlarged figure:visible img")


def shows(page: Page, *names: str) -> None:  # noqa: F811
    expect(large(page)).to_have_count(len(names))
    for n, name in enumerate(names):
        expect(large(page).nth(n)).to_have_attribute("src", address(1, name))


@WIDTHS
def test_a_set_opens_as_a_grid(page: Page, server: Server, width: int) -> None:  # noqa: F811
    publish(server.agent)
    page.set_viewport_size({"width": width, "height": 800})
    page.goto("/d/shown")
    expect(page.locator(".grid .filename")).to_have_text(NAMES)
    expect(page.locator(".grid button").last).to_contain_text("Cannot display this picture")
    expect(page.locator(".grid img")).to_have_count(4)
    expect(page.locator("iframe")).to_have_count(0)
    expect(page.locator(".enlarged")).to_be_hidden()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    for hidden in ("Copy Markdown", "Open plain text", "Download Markdown"):
        expect(page.get_by_label(hidden)).to_be_hidden()


@WIDTHS
def test_arrows_swap_pictures_in_place(page: Page, server: Server, width: int) -> None:  # noqa: F811
    publish(server.agent)
    page.set_viewport_size({"width": width, "height": 800})
    page.goto("/d/shown")
    page.locator(".grid button").first.click()
    shows(page, "before.png")
    before = large(page).bounding_box()
    page.keyboard.press("ArrowRight")
    shows(page, "after.png")
    expect(page.locator(".count")).to_have_text("2 of 5")
    assert before and large(page).bounding_box() == before
    assert before["x"] >= 0 and before["x"] + before["width"] <= width
    assert before["y"] + before["height"] <= 800
    page.get_by_label("Previous picture").click()
    shows(page, "before.png")
    page.keyboard.press("ArrowLeft")
    expect(page.locator(".enlarged")).to_contain_text("Cannot display this picture")
    page.keyboard.press("ArrowLeft")
    shows(page, "drawing.svg")
    page.keyboard.press("Escape")
    expect(page.locator(".enlarged")).to_be_hidden()
    expect(page.locator(".grid button").first).to_be_focused()


@WIDTHS
def test_two_side_by_side(page: Page, server: Server, width: int) -> None:  # noqa: F811
    publish(server.agent)
    page.set_viewport_size({"width": width, "height": 800})
    page.goto("/d/shown")
    page.locator(".grid button").first.click()
    page.keyboard.press("s")
    shows(page, "before.png", "after.png")
    first, second = (large(page).nth(n).bounding_box() for n in (0, 1))
    assert first and second and first["width"] == second["width"]
    if width == 390:
        assert first["y"] + first["height"] <= second["y"]
    else:
        assert first["x"] + first["width"] <= second["x"] and first["y"] == second["y"]
    page.keyboard.press("ArrowRight")
    shows(page, "before.png", "more/tall.png")
    page.get_by_label("Side by side").click()
    shows(page, "more/tall.png")


def test_a_swipe_swaps_pictures(page: Page, server: Server) -> None:  # noqa: F811
    publish(server.agent)
    page.goto("/d/shown")
    page.locator(".grid button").first.tap()
    shows(page, "before.png")
    touch = page.context.new_cdp_session(page)

    def swipe(x: int, y: int) -> None:
        for kind, points in (
            ("touchStart", [{"x": 200, "y": 400}]),
            ("touchMove", [{"x": 200 + x, "y": 400 + y}]),
            ("touchEnd", []),
        ):
            touch.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

    swipe(-120, 10)
    shows(page, "after.png")
    swipe(120, 10)
    shows(page, "before.png")
    for x, y in ((20, 0), (-60, 120)):
        swipe(x, y)
    page.wait_for_timeout(200)
    shows(page, "before.png")


@WIDTHS
def test_comments_on_a_set(page: Page, server: Server, width: int) -> None:  # noqa: F811
    publish(server.agent)
    page.set_viewport_size({"width": width, "height": 800})
    page.goto("/d/shown")
    page.locator(".grid button").first.click()
    shows(page, "before.png")
    page.get_by_role("button", name="Comment", exact=True).click()
    field = page.locator("textarea")
    field.fill("Darker, please: ![x](before.png)")
    for key in ("ArrowLeft", "ArrowRight", "s"):
        field.press(key)
    shows(page, "before.png")
    page.keyboard.press("Control+Enter")
    expect(page.locator("aside section")).to_contain_text("Darker, please")
    expect(page.locator("aside section img")).to_have_count(0)
    [thread] = server.agent("GET", "/docs/shown")[1]["threads"]
    assert thread["written_on"]["line"] is None


def test_saving_a_picture(page: Page, server: Server) -> None:  # noqa: F811
    publish(server.agent)
    page.goto("/d/shown")
    page.locator(".grid button").first.click()
    with page.expect_download() as saved:
        page.get_by_label("Download this picture").click()
    assert saved.value.suggested_filename == "before.png"
    assert saved.value.path().read_bytes() == png(800, 500, 90)


@WIDTHS
def test_pictures_in_markdown(page: Page, server: Server, width: int) -> None:  # noqa: F811
    publish(server.agent, markdown=TEXT)
    page.set_viewport_size({"width": width, "height": 800})
    page.goto("/d/shown")
    shown = page.locator("article img")
    expect(shown).to_have_count(2)
    page.wait_for_function(
        "() => [...document.querySelectorAll('article img')].every(i => i.naturalWidth)"
    )
    assert shown.evaluate_all("all => all.map(i => i.naturalWidth)") == [800, 40]
    box, column = shown.first.bounding_box(), page.locator("article").bounding_box()
    assert box and column and box["width"] <= column["width"]
    page.get_by_label("Comment on picture").click()
    page.locator("textarea").fill("Larger")
    page.keyboard.press("Control+Enter")
    expect(page.locator("aside section")).to_contain_text("Larger")
    [thread] = server.agent("GET", "/docs/shown")[1]["threads"]
    assert thread["written_on"]["quote"] == "![Before](before.png)"


@pytest.mark.parametrize("markdown", [None, TEXT])
def test_older_versions_and_dropping(page: Page, server: Server, markdown: str | None) -> None:  # noqa: F811
    publish(server.agent, markdown=markdown)
    publish(server.agent, 1, 120, markdown)
    page.set_viewport_size({"width": 1360, "height": 800})
    first = page.locator(".grid img, article img").first
    page.goto("/d/shown")
    expect(first).to_have_attribute("src", address(2, "before.png"))
    expect(page.get_by_label("Drop the files of this version")).to_have_count(0)
    page.goto("/d/shown?version=1")
    expect(first).to_have_attribute("src", address(1, "before.png"))
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_label("Drop the files of this version").click()
    gone = "The files of this version were dropped" if markdown is None else "pictures were dropped"
    expect(page.get_by_text(gone)).to_be_visible()
    expect(page.locator("main img")).to_have_count(0)
    if markdown:
        expect(page.get_by_label("Open plain text")).to_be_visible()
    assert server.agent("GET", "/docs/shown?version=1")[1]["files"] == {}
