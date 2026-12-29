"""Reading an HTML page: the frame, the question before it, and the comments over it."""

import json
import time

import pytest
from conftest import Api
from pages import Server
from playwright.sync_api import Page, Route, expect
from test_pages import browser, page, server, visitor  # noqa: F401

HTML = "<!doctype html><title>Mockup</title><h1>Settings</h1><p id=v>One"
CAUTION = "Do not type anything private into this page"
ONCE, ALWAYS = "Show this page", "Show all pages in this browser"
LINE = "This page could send out what you type."
ASKED = 8000  # arty itself waits up to 5 seconds for its test frames.
WIDTHS = pytest.mark.parametrize("width", [390, 1360])


def publish(api: Api, html: str = HTML, base: int = 0) -> None:
    body = {"title": "Settings page", "files": {"index.html": html}, "base": base}
    assert api("PUT", "/docs/mockup", body)[0] in (200, 201)


@pytest.fixture
def mockup(page: Page, server: Server) -> Page:  # noqa: F811
    publish(server.agent)
    return page


def answer(message: str) -> str:
    return f'<script>parent.postMessage({message}, "*")</script>'


def said(answers: str, found: str) -> str:
    return f'{{arty: "check", answers: {answers}, found: {found}}}'


IN_TURN, ALL = '"10101010"', '"11111111"'
BLOCKED, SENT = said(IN_TURN, "false"), said(ALL, "true")


def answers(page: Page, tested: str, control: str) -> None:  # noqa: F811
    def reply(route: Route) -> None:
        message = tested if "/index.html" in route.request.url else control
        route.fulfill(body=answer(message), content_type="text/html")

    page.route("**/page/check/*.html", reply)


@WIDTHS
def test_a_browser_that_holds_the_page_shows_it(mockup: Page, server: Server, width: int) -> None:  # noqa: F811
    mockup.set_viewport_size({"width": width, "height": 800})
    mockup.goto("/d/mockup")
    frame = mockup.locator(".stage iframe")
    expect(mockup.frame_locator(".stage iframe").locator("h1")).to_have_text("Settings")
    expect(frame).to_have_attribute("sandbox", "allow-scripts allow-forms")
    expect(mockup.get_by_text("arty never asks for your password here")).to_be_attached()
    expect(mockup.get_by_text(CAUTION)).to_be_hidden()
    expect(mockup.get_by_text(ONCE)).to_have_count(0)
    expect(mockup.get_by_text(LINE)).to_be_hidden()
    expect(mockup.locator("iframe")).to_have_count(1)
    box = frame.bounding_box()
    assert box and box["width"] == width and box["x"] == 0 and box["height"] > 680
    assert box["y"] + box["height"] == 800
    assert mockup.evaluate("document.documentElement.scrollHeight <= innerHeight")


@pytest.mark.parametrize(
    ("tested", "control"),
    [
        (SENT, SENT),
        (BLOCKED, BLOCKED),
        (said(IN_TURN, "true"), SENT),
        (said(ALL, "false"), SENT),
        (said('"10111111"', "false"), SENT),
        (said('"00000000"', "false"), SENT),
        (BLOCKED, said(ALL, "false")),
        (BLOCKED, said('"11111110"', "true")),
        (BLOCKED.replace("}", ", more: 1}"), SENT),
        (said(IN_TURN, "0"), SENT),
        (said("10101010", "false"), SENT),
        (BLOCKED.replace("check", "other"), SENT),
        ("null", SENT),
    ],
)
def test_an_unclear_answer_asks_first(mockup: Page, tested: str, control: str) -> None:
    asked: list[str] = []
    mockup.on("request", lambda r: asked.append(r.url) if "/page/mockup" in r.url else None)
    answers(mockup, tested, control)
    mockup.goto("/d/mockup")
    show = mockup.get_by_role("button", name=ONCE)
    expect(show).to_be_visible(timeout=ASKED)
    expect(mockup.get_by_text(CAUTION)).to_be_hidden()
    assert not asked and mockup.locator(".stage iframe").count() == 0
    show.click()
    expect(mockup.frame_locator(".stage iframe").locator("h1")).to_have_text("Settings")
    expect(mockup.get_by_text(CAUTION)).to_be_visible()
    assert len(asked) == 1


@WIDTHS
def test_the_question_can_be_answered_for_good(mockup: Page, server: Server, width: int) -> None:  # noqa: F811
    publish_other = {"title": "Other", "files": {"index.html": HTML}, "base": 0}
    assert server.agent("PUT", "/docs/other", publish_other)[0] == 201
    mockup.set_viewport_size({"width": width, "height": 800})
    answers(mockup, SENT, SENT)
    shown = mockup.frame_locator(".stage iframe").locator("h1")
    mockup.goto("/d/mockup")
    mockup.get_by_role("button", name=ONCE).click(timeout=ASKED)
    expect(shown).to_have_text("Settings")
    expect(mockup.get_by_text(LINE)).to_be_hidden()
    mockup.reload()
    mockup.get_by_role("button", name=ALWAYS).click(timeout=ASKED)
    for doc_id in ("mockup", "other"):
        if doc_id == "other":
            mockup.goto("/d/other")
        expect(shown).to_have_text("Settings")
        line = mockup.get_by_text(LINE)
        expect(line).to_be_visible()
        expect(mockup.get_by_text(CAUTION)).to_be_hidden()
        expect(mockup.get_by_role("button", name=ALWAYS)).to_have_count(0)
        said, frame = line.bounding_box(), mockup.locator(".stage iframe").bounding_box()
        assert said and frame and said["y"] + said["height"] <= frame["y"]
        assert frame["y"] + frame["height"] == 800
        assert mockup.evaluate("document.documentElement.scrollWidth <= innerWidth")
    [kept] = [c for c in mockup.context.cookies() if c.get("name") == "__Host-arty-pages"]
    assert kept["httpOnly"] and kept["secure"] and kept["expires"] > time.time() + 399 * 86400
    assert "arty" not in mockup.evaluate("document.cookie + JSON.stringify(localStorage)")

    mockup.get_by_role("button", name="Ask again").click()
    expect(mockup.get_by_role("button", name=ONCE)).to_be_visible(timeout=ASKED)
    expect(mockup.locator(".stage iframe")).to_have_count(0)
    expect(mockup.get_by_text(LINE)).to_be_hidden()
    mockup.goto("/d/mockup")
    expect(mockup.get_by_role("button", name=ONCE)).to_be_visible(timeout=ASKED)


def test_a_lasting_answer_that_fails_shows_nothing(mockup: Page, server: Server) -> None:  # noqa: F811
    answers(mockup, SENT, SENT)
    mockup.goto("/d/mockup")
    always = mockup.get_by_role("button", name=ALWAYS)
    expect(always).to_be_visible(timeout=ASKED)
    server.fail = "pages-unasked"
    always.click()
    expect(mockup.get_by_role("alert").first).to_have_text("Try again shortly.")
    expect(always).to_be_enabled()
    expect(mockup.locator(".stage iframe")).to_have_count(0)
    expect(mockup.get_by_text(LINE)).to_be_hidden()


def test_a_page_opens_at_once_after_the_lasting_answer(mockup: Page) -> None:
    """The check still runs, and the line goes if the browser turns out to hold the page."""
    mockup.evaluate("""fetch("/api/v1/pages-unasked", {method: "PUT", body: "{}",
        headers: {"Content-Type": "application/json"}})""")
    waiting: list[Route] = []
    mockup.route("**/page/check/*.html", waiting.append)
    mockup.goto("/d/mockup")
    expect(mockup.frame_locator(".stage iframe").locator("h1")).to_have_text("Settings")
    expect(mockup.get_by_text(LINE)).to_be_visible()
    assert len(waiting) == 2
    for route in waiting:
        route.continue_()
    expect(mockup.get_by_text(LINE)).to_be_hidden()


def test_a_late_answer_does_not_undo_ask_again(mockup: Page) -> None:
    answers(mockup, SENT, SENT)
    mockup.goto("/d/mockup")
    mockup.get_by_role("button", name=ALWAYS).click(timeout=ASKED)
    expect(mockup.get_by_text(LINE)).to_be_visible()
    late: list[Route] = []
    mockup.route("**/docs/mockup?late", late.append)
    mockup.evaluate("""() => {
        window.late = fetch("/api/v1/docs/mockup?late").then(r => r.json())
            .then(doc => doc.page_unasked)
    }""")
    while not late:
        mockup.wait_for_timeout(20)
    # The server answers it with the old cookie, and the browser hears that after Ask again.
    response = late[0].fetch()
    mockup.get_by_role("button", name="Ask again").click()
    expect(mockup.get_by_role("button", name=ONCE)).to_be_visible(timeout=ASKED)
    late[0].fulfill(response=response)
    assert mockup.evaluate("late") is True
    mockup.goto("/d/mockup")
    expect(mockup.get_by_role("button", name=ONCE)).to_be_visible(timeout=ASKED)


@pytest.mark.parametrize("losses", [1, 2, 8])
def test_lost_requests_are_no_proof(mockup: Page, losses: int) -> None:
    """In a browser that does not know the header and is slow to find an address with WebRTC."""
    lost: list[str] = []

    def unknown(route: Route) -> None:
        response = route.fetch(headers={**route.request.headers, "sec-fetch-dest": "iframe"})
        assert response.status == 200
        headers = {k: v for k, v in response.headers.items() if k != "connection-allowlist"}
        route.fulfill(response=response, headers=headers)

    def lose(route: Route) -> None:
        if "/index.html" in (route.request.frame.url or "") and len(lost) < losses:
            lost.append(route.request.url)
            route.abort("connectionreset")
        else:
            route.continue_()

    mockup.add_init_script("""if (location.pathname === "/page/check/index.html")
        RTCPeerConnection.prototype.createOffer = () => new Promise(() => {})""")
    mockup.route("**/page/check/index.html", unknown)
    mockup.route("**/health", lose)
    mockup.route("**/page/check/refused", lose)
    mockup.goto("/d/mockup")
    expect(mockup.get_by_role("button", name=ONCE)).to_be_visible(timeout=ASKED)
    assert len(lost) == losses


def test_only_the_test_frame_is_heard(mockup: Page) -> None:
    def silent(route: Route) -> None:
        route.fulfill(body="", content_type="text/html")

    mockup.route("**/page/check/index.html", silent)
    mockup.add_init_script(f"if (top === self) setInterval(() => postMessage({BLOCKED}, '*'), 50)")
    mockup.goto("/d/mockup")
    expect(mockup.get_by_role("button", name=ONCE)).to_be_visible(timeout=ASKED)


def test_show_anyway_takes_a_new_address(mockup: Page) -> None:
    def stale(route: Route) -> None:
        response = route.fetch()
        doc = response.json()
        doc["page_url"] = doc["page_url"].replace("mockup.1.", "mockup.1.1")
        route.fulfill(response=response, body=json.dumps(doc))

    answers(mockup, SENT, SENT)
    mockup.route("**/docs/mockup?html=1", stale)
    mockup.goto("/d/mockup")
    mockup.get_by_role("button", name=ONCE).click(timeout=ASKED)
    expect(mockup.frame_locator(".stage iframe").locator("h1")).to_have_text("Settings")


@WIDTHS
def test_comments_open_over_the_page(mockup: Page, server: Server, width: int) -> None:  # noqa: F811
    mockup.set_viewport_size({"width": width, "height": 800})
    mockup.goto("/d/mockup")
    frame = mockup.locator(".stage iframe")
    before = frame.bounding_box()
    mockup.evaluate("window.kept = document.querySelector('.stage iframe')")
    toggle = mockup.get_by_role("button", name="Comments", exact=True)
    expect(mockup.locator(".panel")).to_be_hidden()
    mockup.get_by_role("button", name="Comment", exact=True).click()
    mockup.locator("textarea").fill("The title is too large")
    mockup.locator(".primary").click()
    expect(mockup.locator("aside section")).to_contain_text("The title is too large")
    assert frame.bounding_box() == before
    assert ("line" not in server.calls[-1][2]) or server.calls[-1][2]["line"] is None
    [thread] = server.agent("GET", "/docs/mockup")[1]["threads"]
    reply = {"body": "Smaller now", "request_id": "r"}
    assert server.agent("POST", f"/threads/{thread['id']}/comments", reply)[0] == 201
    mockup.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(mockup.locator("aside section").last).to_contain_text("Smaller now")
    toggle.click()
    expect(mockup.locator(".panel")).to_be_hidden()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    toggle.click()
    mockup.locator(".panel .excerpt").click()
    mockup.get_by_role("button", name="Resolve", exact=True).click()
    expect(mockup.get_by_role("button", name="Reopen", exact=True)).to_be_visible()
    assert mockup.evaluate("kept === document.querySelector('.stage iframe') && kept.isConnected")


def test_the_page_can_be_used_again_after_a_comment(mockup: Page, server: Server) -> None:  # noqa: F811
    publish(server.agent, "<!doctype html><input autofocus style='width: 100%'>", 1)
    mockup.set_viewport_size({"width": 1360, "height": 800})
    mockup.goto("/d/mockup")
    field = mockup.frame_locator(".stage iframe").locator("input")
    field.fill("Before")
    mockup.get_by_role("button", name="Comment", exact=True).click()
    mockup.locator("textarea").fill("A comment")
    mockup.locator(".panel .conversation").click()
    mockup.locator("textarea").press("End")
    mockup.mouse.click(300, 55)
    # Until a frame without inert is drawn, Chrome 158 sends clicks to arty and not to the page.
    mockup.evaluate(
        "() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
    )
    mockup.mouse.click(300, 55)
    mockup.keyboard.type(" and after")
    expect(field).to_have_value("Before and after")
    expect(mockup.locator("textarea")).to_have_value("A comment")


@WIDTHS
def test_full_screen_keeps_the_bar(mockup: Page, width: int) -> None:
    mockup.set_viewport_size({"width": width, "height": 800})
    mockup.goto("/d/mockup")
    expect(mockup.locator(".stage iframe")).to_be_visible()
    mockup.get_by_role("button", name="Full screen", exact=True).click()
    leave = mockup.get_by_role("button", name="Leave full screen", exact=True)
    expect(leave).to_be_visible()
    expect(mockup.locator("header")).to_be_in_viewport(ratio=1)
    leave.click()
    expect(mockup.get_by_role("button", name="Full screen", exact=True)).to_be_visible()


def test_an_older_version_and_an_update(mockup: Page, server: Server) -> None:  # noqa: F811
    mockup.goto("/d/mockup")
    shown = mockup.frame_locator(".stage iframe").locator("#v")
    expect(shown).to_have_text("One")
    publish(server.agent, HTML.replace("One", "Two"), 1)
    mockup.evaluate("window.dispatchEvent(new Event('focus'))")
    mockup.get_by_text("Read latest", exact=False).click()
    expect(shown).to_have_text("Two")
    mockup.get_by_label("Version", exact=True).select_option("1")
    expect(shown).to_have_text("One")
    expect(mockup.get_by_role("button", name="Comment", exact=True)).to_have_count(0)
    expect(mockup.get_by_text("Older version", exact=False)).to_be_attached()


def test_the_tools_fit_a_page(mockup: Page) -> None:
    mockup.set_viewport_size({"width": 1360, "height": 800})
    mockup.goto("/d/mockup?view=source")
    expect(mockup.locator(".stage iframe")).to_be_visible()
    expect(mockup.get_by_label("Copy Markdown")).to_be_hidden()
    mockup.locator("header h1").click()
    mockup.keyboard.press("m")
    expect(mockup.locator(".stage iframe")).to_be_visible()
    raw = mockup.get_by_label("Open HTML source")
    expect(raw).to_have_attribute("href", "/api/v1/docs/mockup?version=1&format=raw")
    with mockup.expect_download() as download:
        mockup.get_by_label("Download HTML").click()
    assert download.value.suggested_filename == "mockup.html"


@WIDTHS
def test_dropping_the_files_of_an_older_version(mockup: Page, server: Server, width: int) -> None:  # noqa: F811
    mockup.set_viewport_size({"width": width, "height": 800})
    label = "Drop the files of this version"
    comment = {"version": 1, "body": "Too large", "request_id": "dropping"}
    assert server.agent("POST", "/docs/mockup/threads", comment)[0] == 201
    publish(server.agent, HTML.replace("One", "Two"), 1)
    mockup.goto("/d/mockup")
    expect(mockup.locator(".stage iframe")).to_be_visible()
    expect(mockup.get_by_label(label)).to_have_count(0)
    mockup.goto("/d/mockup?version=1")
    expect(mockup.locator(".stage iframe")).to_be_visible()
    if width == 390:
        mockup.get_by_label("Document menu").click()
    mockup.once("dialog", lambda dialog: dialog.dismiss())
    mockup.get_by_label(label).click()
    assert server.agent("GET", "/docs/mockup?version=1")[1]["files"]
    if width == 390:
        mockup.get_by_label("Document menu").click()
    mockup.once("dialog", lambda dialog: dialog.accept())
    mockup.get_by_label(label).click()
    expect(mockup.get_by_text("The files of this version were dropped")).to_be_visible()
    assert server.agent("GET", "/docs/mockup?version=1")[1]["files"] == {}
    if width == 390:
        mockup.get_by_label("Document menu").click()
    for gone in (label, "Open HTML source", "Download HTML"):
        expect(mockup.get_by_label(gone)).to_be_hidden()
    expect(mockup.locator("iframe")).to_have_count(0)
    expect(mockup.get_by_label("Delete document")).to_be_visible()
    if width == 390:
        mockup.get_by_label("Document menu").click()
    mockup.get_by_role("button", name="Comments", exact=True).click()
    expect(mockup.locator(".panel")).to_contain_text("Too large")


def test_files_dropped_while_the_page_loads(mockup: Page, server: Server) -> None:  # noqa: F811
    publish(server.agent, HTML.replace("One", "Two"), 1)
    answers(mockup, SENT, SENT)
    mockup.goto("/d/mockup?version=1")
    show = mockup.get_by_role("button", name=ONCE)
    expect(show).to_be_visible(timeout=ASKED)
    status = mockup.evaluate(
        "fetch('/api/v1/docs/mockup/versions/1/files', {method: 'DELETE'}).then(r => r.status)"
    )
    assert status == 204
    show.click()
    expect(mockup.get_by_text("The files of this version were dropped")).to_be_visible()
