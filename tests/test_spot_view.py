"""Placing and reading comments on a spot of a picture, and on the place in a page."""

import re
from typing import Any

import pytest
from conftest import Api
from pages import Server
from playwright.sync_api import Locator, Page, Route, expect
from test_pages import browser, page, server, visitor  # noqa: F401
from test_picture_view import WIDTHS, large, publish, shows

HTML = "<!doctype html><title>Mockup</title><h1>Settings</h1>"
MORE = "<a href=b.html>More</a><a href=#top>Top</a>"
NEAR = 0.01


def enlarge(page: Page, width: int, version: str = "") -> None:  # noqa: F811
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(f"/d/shown{version}")
    page.locator(".grid button").first.click()
    shows(page, "before.png")


def pick(page: Page, x: float, y: float, picture: int = 0, tap: bool = False) -> None:  # noqa: F811
    """Asks for a comment on a spot, and then picks the spot."""
    page.get_by_role("button", name="Comment on a spot").click()
    box = large(page).nth(picture).bounding_box()
    assert box
    at = box["x"] + x * box["width"], box["y"] + y * box["height"]
    if tap:
        page.touchscreen.tap(*at)
    else:
        page.mouse.click(*at)
    expect(page.locator("textarea")).to_be_visible()


def send(page: Page, text: str) -> None:  # noqa: F811
    page.locator("textarea").fill(text)
    page.keyboard.press("Control+Enter")
    expect(page.locator("aside section").last).to_contain_text(text)


def spots(api: Api) -> list[tuple[Any, ...]]:
    threads = api("GET", "/docs/shown")[1]["threads"]
    written = [thread["written_on"] for thread in threads]
    return [(on["version"], on["file"], on["x"], on["y"]) for on in written]


def is_at(page: Page, mark: Locator, x: float, y: float, picture: int = 0) -> None:  # noqa: F811
    """Whether the middle of the mark is there on the picture."""
    shown, image = mark.bounding_box(), large(page).nth(picture).bounding_box()
    assert shown and image
    left = (shown["x"] + shown["width"] / 2 - image["x"]) / image["width"]
    top = (shown["y"] + shown["height"] / 2 - image["y"]) / image["height"]
    assert (left, top) == pytest.approx((x, y), abs=NEAR)


@WIDTHS
@pytest.mark.parametrize("tap", [False, True])
def test_a_comment_on_a_spot(page: Page, server: Server, width: int, tap: bool) -> None:  # noqa: F811
    publish(server.agent)
    enlarge(page, width)
    pick(page, 0.25, 0.75, tap=tap)
    is_at(page, page.locator(".spot.new"), 0.25, 0.75)
    expect(page.locator("aside")).to_contain_text("before.png")
    send(page, "Darker here")
    [(version, file, x, y)] = spots(server.agent)
    assert (version, file) == (1, "before.png")
    assert (x, y) == pytest.approx((0.25, 0.75), abs=NEAR)
    expect(page.locator(".spot.new")).to_have_count(0)
    mark = page.get_by_role("button", name="Comment 1 on before.png")
    is_at(page, mark, 0.25, 0.75)
    page.get_by_label("Close discussion").click()
    expect(page.locator(".panel")).to_be_hidden()
    page.keyboard.press("ArrowRight")
    shows(page, "after.png")
    expect(page.locator(".spot")).to_have_count(0)
    page.keyboard.press("ArrowLeft")
    mark.click()
    expect(page.locator("aside section")).to_contain_text("Darker here")
    page.reload()
    is_at(page, mark, 0.25, 0.75)
    page.get_by_label("Close discussion").click()
    page.get_by_label("All pictures").click()
    expect(page.locator(".grid button").first).to_contain_text("1 comment")
    expect(page.locator(".grid button").nth(1)).not_to_contain_text("comment")


def test_only_the_button_starts_a_comment(page: Page, server: Server) -> None:  # noqa: F811
    publish(server.agent)
    enlarge(page, 1360)
    large(page).click()
    large(page).dblclick()
    large(page).tap()
    expect(page.locator("textarea")).to_have_count(0)
    button = page.get_by_role("button", name="Comment on a spot")
    for end in ("Escape", "button", "grid"):
        button.click()
        expect(button).to_have_attribute("aria-pressed", "true")
        if end == "Escape":
            page.keyboard.press("Escape")
        elif end == "button":
            button.click()
        else:
            page.get_by_label("All pictures").click()
            page.locator(".grid button").first.click()
        shows(page, "before.png")
        expect(button).to_have_attribute("aria-pressed", "false")
        large(page).click()
        expect(page.locator("textarea")).to_have_count(0)
    button.click()
    page.locator(".enlarged figcaption:visible").click()
    expect(page.locator("textarea")).to_have_count(0)
    page.keyboard.press("ArrowRight")
    shows(page, "after.png")
    large(page).click()
    expect(page.locator("aside")).to_contain_text("after.png")
    expect(button).to_have_attribute("aria-pressed", "false")


@WIDTHS
def test_a_spot_side_by_side(page: Page, server: Server, width: int) -> None:  # noqa: F811
    publish(server.agent)
    enlarge(page, width)
    page.keyboard.press("s")
    shows(page, "before.png", "after.png")
    pick(page, 0.1, 0.2)
    send(page, "Left")
    page.get_by_label("Close discussion").click()
    expect(page.locator(".panel")).to_be_hidden()
    pick(page, 0.3, 0.4, picture=1)
    send(page, "Right")
    found: list[Any] = [
        (file, pytest.approx(x, abs=NEAR), pytest.approx(y, abs=NEAR))
        for _, file, x, y in spots(server.agent)
    ]
    assert found == [("before.png", 0.1, 0.2), ("after.png", 0.3, 0.4)]
    is_at(page, page.get_by_role("button", name="Comment 1 on before.png"), 0.1, 0.2)
    is_at(page, page.get_by_role("button", name="Comment 2 on after.png"), 0.3, 0.4, 1)


def test_a_swipe_still_swaps_while_a_spot_is_picked(page: Page, server: Server) -> None:  # noqa: F811
    publish(server.agent)
    enlarge(page, 390)
    page.get_by_role("button", name="Comment on a spot").click()
    touch = page.context.new_cdp_session(page)
    for kind, points in (
        ("touchStart", [{"x": 300, "y": 400}]),
        ("touchMove", [{"x": 150, "y": 405}]),
        ("touchEnd", []),
    ):
        touch.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})
    shows(page, "after.png")
    expect(page.locator("textarea")).to_have_count(0)


def test_a_draft_moves_to_the_next_spot(page: Page, server: Server) -> None:  # noqa: F811
    publish(server.agent)
    enlarge(page, 1360)
    pick(page, 0.2, 0.2)
    page.locator("textarea").fill("Darker")
    page.get_by_label("Close discussion").click()
    expect(page.locator(".spot")).to_have_count(0)
    pick(page, 0.4, 0.6)
    expect(page.locator("textarea")).to_have_value("Darker")
    page.locator("textarea").press("Control+Enter")
    expect(page.locator("aside section")).to_contain_text("Darker")
    [(_, _, x, y)] = spots(server.agent)
    assert (x, y) == pytest.approx((0.4, 0.6), abs=NEAR)


@pytest.mark.parametrize("moved", [0, 0.2])
def test_a_comment_whose_answer_was_lost(page: Page, server: Server, moved: float) -> None:  # noqa: F811
    """After a reload, the same words on the same spot are the same comment."""
    publish(server.agent)

    def lose(route: Route) -> None:
        if route.request.method == "POST":
            route.fetch()
            route.abort("connectionreset")
        else:
            route.fallback()

    enlarge(page, 1360)
    page.route("**/docs/shown/threads*", lose)
    pick(page, 0.25, 0.25)
    page.locator("textarea").fill("Darker")
    page.keyboard.press("Control+Enter")
    expect(page.locator("aside .primary")).to_have_text("Retry")
    [first] = spots(server.agent)
    page.unroute("**/docs/shown/threads*")
    page.reload()
    page.locator(".grid button").first.click()
    shows(page, "before.png")
    pick(page, 0.25 + moved, 0.25)
    page.locator("textarea").press("Control+Enter")
    expect(page.locator("aside section")).to_contain_text("Darker")
    assert len(spots(server.agent)) == (2 if moved else 1) and first in spots(server.agent)


def test_a_spot_can_be_left_out(page: Page, server: Server) -> None:  # noqa: F811
    publish(server.agent)
    enlarge(page, 1360)
    pick(page, 0.2, 0.2)
    page.locator("aside label input").uncheck()
    expect(page.locator(".spot")).to_have_count(0)
    send(page, "All of it")
    assert spots(server.agent) == [(1, None, None, None)]


def test_spots_of_an_older_version(page: Page, server: Server) -> None:  # noqa: F811
    publish(server.agent)
    for n, name in enumerate(("before.png", "after.png")):
        spot = {"file": name, "x": 0.5, "y": 0.5}
        body = {"version": 1, "body": f"On {name}", "request_id": f"spot-{n}", **spot}
        assert server.agent("POST", "/docs/shown/threads", body)[0] == 201
    publish(server.agent, 1, grey=120)
    page.set_viewport_size({"width": 1360, "height": 800})
    page.goto("/d/shown")
    page.get_by_role("button", name="Comments", exact=True).click()
    rows = page.locator(".panel .row")
    expect(rows.nth(0)).to_contain_text("The file has changed since v1")
    expect(rows.nth(1)).to_contain_text("The same file as in v1")
    # The changed picture has no mark, since the spot may be elsewhere by now.
    rows.nth(0).get_by_role("button").click()
    expect(page.locator(".enlarged")).to_be_hidden()
    page.get_by_label("Close discussion").click()
    rows.nth(1).get_by_role("button").click()
    expect(page.locator(".enlarged img")).to_have_attribute("src", re.compile("after.png$"))
    expect(page.locator(".spot")).to_have_count(1)
    page.get_by_label("Close discussion").click()
    page.get_by_role("button", name="Comments", exact=True).click()
    page.get_by_role("button", name="Comments", exact=True).click()
    rows.nth(0).get_by_role("link", name="v1").click()
    expect(page.get_by_text("Older version", exact=False)).to_be_attached()
    page.locator(".grid button").first.click()
    is_at(page, page.get_by_role("button", name="Comment 1 on before.png"), 0.5, 0.5)
    expect(page.get_by_role("button", name="Comment on a spot")).to_be_hidden()


def test_a_draft_on_a_spot_after_an_update(page: Page, server: Server) -> None:  # noqa: F811
    publish(server.agent)
    enlarge(page, 1360)
    pick(page, 0.2, 0.2)
    page.locator("textarea").fill("Darker")
    publish(server.agent, 1, grey=120)
    page.reload()
    page.get_by_role("button", name="Comments", exact=True).click()
    page.get_by_role("button", name="Resume draft from v1").click()
    expect(page.locator("aside label")).to_contain_text("before.png")
    page.locator("textarea").press("Control+Enter")
    expect(page.locator("aside section")).to_contain_text("Darker")
    [(version, file, _, _)] = spots(server.agent)
    assert (version, file) == (1, "before.png")


def page_files(api: Api, more: str = MORE, base: int = 0) -> None:
    files = {"index.html": HTML + more, "b.html": HTML + "<a href=#settings>Settings</a>"}
    body = {"title": "Mockup", "files": files, "base": base}
    assert api("PUT", "/docs/mockup", body)[0] in (200, 201)


def written(api: Api) -> list[tuple[Any, Any, str]]:
    threads = api("GET", "/docs/mockup")[1]["threads"]
    return [(t["written_on"]["file"], t["written_on"]["place"], t["now"]["state"]) for t in threads]


@WIDTHS
def test_a_comment_on_the_place_in_a_page(page: Page, server: Server, width: int) -> None:  # noqa: F811
    page_files(server.agent)
    page.set_viewport_size({"width": width, "height": 800})
    page.goto("/d/mockup")
    frame = page.frame_locator(".stage iframe")
    comment = page.get_by_role("button", name="Comment", exact=True)
    frame.get_by_text("More").click()
    frame.get_by_text("Settings", exact=True).last.click()
    page.wait_for_timeout(200)
    comment.click()
    choice = page.locator("aside label")
    expect(choice).to_contain_text("The page says")
    expect(choice.locator(".place")).to_have_text("b.html #settings")
    send(page, "Too dark")
    expect(page.locator("aside .where")).to_contain_text("b.html #settings, as the page said")
    page.get_by_label("Close discussion").click()
    comment.click()
    page.locator("aside label input").uncheck()
    send(page, "All of it")
    assert written(server.agent) == [("b.html", "#settings", "same"), (None, None, "document")]
    page_files(server.agent, base=1, more="Changed")
    page.goto("/d/mockup")
    page.get_by_role("button", name="Comments", exact=True).click()
    expect(page.locator(".panel .row").first).to_contain_text("The same file as in v1")


def test_a_page_that_changes_its_address_itself(page: Page, server: Server) -> None:  # noqa: F811
    script = "<script>onclick = () => history.pushState(null, '', '#/list?a=<b>')</script>"
    page_files(server.agent, script)
    page.goto("/d/mockup")
    page.frame_locator(".stage iframe").locator("h1").click()
    page.wait_for_timeout(200)
    page.get_by_role("button", name="Comment", exact=True).click()
    expect(page.locator("aside .place")).to_have_text("index.html #/list?a=%3Cb%3E")


def test_an_address_that_is_too_long_is_left_out(page: Page, server: Server) -> None:  # noqa: F811
    page_files(server.agent, "<script>location.hash = 'a'.repeat(200)</script>")
    page.goto("/d/mockup")
    expect(page.frame_locator(".stage iframe").locator("h1")).to_be_visible()
    page.wait_for_timeout(200)
    page.get_by_role("button", name="Comment", exact=True).click()
    expect(page.locator("aside .place")).to_have_text("index.html")


def test_a_draft_keeps_its_place(page: Page, server: Server) -> None:  # noqa: F811
    page_files(server.agent)
    page.goto("/d/mockup")
    frame = page.frame_locator(".stage iframe")
    expect(frame.locator("h1")).to_be_visible()
    comment = page.get_by_role("button", name="Comment", exact=True)
    comment.click()
    page.locator("textarea").fill("The title")
    page.get_by_role("button", name="Comments", exact=True).click()
    frame.get_by_text("More").click()
    page.wait_for_timeout(200)
    comment.click()
    expect(page.locator("aside .place")).to_have_text("index.html")
    expect(page.locator("textarea")).to_have_value("The title")
