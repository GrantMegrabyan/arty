import os
from collections.abc import Iterator
from pathlib import Path
from threading import Thread
from wsgiref.simple_server import make_server

import pytest
from conftest import PASSWORD, Api, Client
from pages import RIVER, TITLE, Server, comment, comment_on_passage
from playwright.sync_api import Browser, Error, Page, Route, expect, sync_playwright

from arty.app import create_app


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Error as e:
            if "Executable doesn't exist" not in str(e) or os.getenv("CI"):
                raise
            shell = next(
                Path.home().glob(
                    ".cache/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell"
                ),
                None,
            )
            if not shell:
                pytest.skip("Run uv run playwright install chromium")
            browser = p.chromium.launch(executable_path=shell)
        yield browser
        browser.close()


@pytest.fixture
def server(client: Client, agent: Api) -> Iterator[Server]:
    with make_server("127.0.0.1", 0, client.app) as http:
        base = f"http://localhost:{http.server_port}"
        http.set_app(create_app(client.path, base))
        thread = Thread(target=http.serve_forever, args=(0.02,))
        thread.start()
        try:
            yield Server(base, agent)
        finally:
            http.shutdown()
            thread.join()


@pytest.fixture
def visitor(browser: Browser, server: Server) -> Iterator[Page]:
    context = browser.new_context(
        base_url=server.base, viewport={"width": 390, "height": 844}, has_touch=True
    )
    page = context.new_page()
    page.set_default_timeout(3000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/*", server.serve)
    yield page
    context.close()
    assert not errors
    assert not server.outside


@pytest.fixture
def page(visitor: Page, server: Server, owner: Api) -> Page:
    server.seed(owner)
    visitor.goto("/")
    visitor.locator("[autocomplete=current-password]").fill(PASSWORD)
    visitor.keyboard.press("Enter")
    visitor.locator(".row").first.wait_for()
    server.calls.clear()
    return visitor


def test_sign_in_search(visitor: Page, server: Server, owner: Api) -> None:
    page = visitor
    for n in range(50):
        title = "Mapping the night sky" if n == 0 else f"Field notes {n}"
        assert server.agent.publish(f"notes-{n}", title=title)[0] == 201
    server.seed(owner)
    page.goto("/d/river")
    page.locator("[autocomplete=current-password]").fill(PASSWORD)
    page.keyboard.press("Enter")
    expect(page.locator("header h1")).to_have_text("A river at first light")
    page.get_by_label("Documents", exact=True).click()
    expect(page.locator(".waiting")).to_have_text("1 waiting")
    page.get_by_text("Load more").click()
    expect(page.locator(".row")).to_have_count(51)
    for term, count in [("night sky", 1), ("nothing", 0)]:
        page.get_by_role("searchbox").fill(term)
        page.keyboard.press("Enter")
        expect(page.locator(".row")).to_have_count(count)
    expect(page.locator(".empty")).to_be_visible()


@pytest.mark.parametrize("width", [360, 390, 1360])
def test_read(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    page.goto("/d/river")
    comment_on_passage(page.locator('[data-line="5"]'))
    expect(page.locator("textarea")).to_be_visible()
    assert page.evaluate("""() => {
        const text=document.querySelector('.selected').getBoundingClientRect()
        const sheet=document.querySelector('aside').getBoundingClientRect()
        return text.top>0 && (text.bottom<=sheet.top || text.right<=sheet.left)
    }""")
    page.keyboard.press("Escape")
    for tag in ["h2", "li", "tr", "pre"]:
        page.locator("article " + tag).first.press("Enter")
        expect(page.locator("aside")).to_be_visible()
        page.keyboard.press("Escape")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    for selector in [".scroll", "pre"]:
        assert page.locator(selector).first.evaluate("e=>e.scrollWidth>e.clientWidth")
    page.get_by_text("field notes").tap()
    expect(page.locator("h1")).to_have_text("Settings")


def test_threads(page: Page, server: Server) -> None:
    page.goto("/d/river")
    page.locator('[data-at="5"]').click()
    expect(page.locator(".notice")).to_contain_text("changed")
    expect(page.locator("aside small")).to_have_text("agent")
    page.get_by_text("Thread 2").click()
    expect(page.locator("aside small")).to_have_text("person")
    page.get_by_label("Previous thread").click()
    expect(page.locator(".notice")).to_be_visible()
    page.get_by_label("Next thread").click()
    page.get_by_text("Resolve", exact=True).click()
    expect(page.get_by_text("Reopen", exact=True)).to_be_visible()
    assert ("PATCH", f"threads/{server.ids[5]}", {"resolved": True}) in server.calls
    expect(page.locator('[data-at="7"]')).to_have_count(0)
    page.get_by_label("Show resolved threads").click()
    page.locator('[data-at="7"]').click()
    page.get_by_text("Reopen").click()
    expect(page.get_by_text("Resolve", exact=True)).to_be_visible()
    assert ("PATCH", f"threads/{server.ids[2]}", {"resolved": False}) in server.calls
    page.get_by_label("Close discussion").click()
    page.locator("footer .excerpt").last.click()
    expect(page.locator("aside a")).to_have_attribute("href", "?version=1")
    page.locator("textarea").fill("Still relevant")
    page.get_by_text("Reply", exact=True).click()
    expect(page.locator("aside section").last).to_contain_text("Still relevant")
    assert any(path == f"threads/{server.ids[3]}/comments" for _, path, _ in server.calls)


@pytest.mark.parametrize("selector", ['[data-line="1"]', ".bar button:last-child"])
def test_retry(page: Page, server: Server, selector: str) -> None:
    page.goto("/d/river")

    def start() -> None:
        target = page.locator(selector)
        if "line" in selector:
            comment(target)
        else:
            target.click()

    start()
    page.locator("textarea").fill("My draft")
    page.reload()
    start()
    expect(page.locator("textarea")).to_have_value("My draft")
    server.fail = "docs/river/threads"
    page.locator(".primary").tap()
    expect(page.get_by_role("alert").last).to_have_text("Try again shortly.")
    server.fail = ""
    page.get_by_text("Retry").tap()
    expect(page.locator("aside section")).to_contain_text("My draft")
    first, second = [data for method, _, data in server.calls if method == "POST"]
    assert first == second and first["request_id"] and first["version"] == 2
    assert first["body"] == "My draft"
    assert first.get("line") == (1 if "line" in selector else None)


def test_history_delete_and_refresh(page: Page, server: Server) -> None:
    page.goto("/d/river")
    page.get_by_label("Version", exact=True).select_option("1")
    page.locator(".mark").first.click()
    expect(page.locator("aside")).to_be_visible()
    expect(page.locator("textarea")).to_have_count(0)
    page.keyboard.press("Escape")
    page.get_by_text("Read the latest").click()
    expect(page.get_by_label("Version", exact=True)).to_have_value("2")
    assert server.agent.publish("river", RIVER + "New text", 2)[0] == 200
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.get_by_text("Document updated", exact=False)).to_be_visible()
    page.get_by_label("Document menu").click()
    page.once("dialog", lambda d: d.dismiss())
    page.get_by_label("Delete document").click()
    assert not any(m == "DELETE" for m, _, _ in server.calls)
    page.get_by_label("Document menu").click()
    page.once(
        "dialog",
        lambda d: d.accept() if "all versions and all comments" in d.message else d.dismiss(),
    )
    page.get_by_label("Delete document").click()
    expect(page.locator("h1")).to_have_text("Documents")
    assert ("DELETE", "docs/river", {}) in server.calls


def test_settings(page: Page, server: Server) -> None:
    page.context.grant_permissions(["clipboard-write", "clipboard-read"])
    page.goto("/settings")
    expect(page.get_by_text("Last used", exact=False)).to_be_visible()
    page.get_by_label("Agent name").fill("builder")
    page.get_by_text("Create token").click()
    page.get_by_text("Copy", exact=True).click()
    expect(page.get_by_text("Copied")).to_be_visible()
    shown = page.locator("dialog pre").inner_text()
    assert shown and page.evaluate("navigator.clipboard.readText()") == shown
    page.get_by_text("Done").click()
    expect(page.locator("dialog pre")).to_have_count(0)
    page.once("dialog", lambda d: d.accept())
    page.get_by_text("Revoke").first.click()
    expect(page.get_by_text("Revoke")).to_have_count(1)
    assert ("DELETE", "tokens/2", {}) in server.calls
    page.get_by_text("Sign out").click()
    expect(page.locator("input[type=password]")).to_be_visible()


def test_hostile(page: Page, server: Server) -> None:
    attack = (
        '<script>window.bad=true</script><img src="https://remote.example.com/x" '
        'onerror="window.bad=true"><a href="java&#10;script:alert(1)">click</a>'
    )
    markdown = attack + "\n\n[bad](javascript:alert(1)) ![photo](https://remote.example.com/x)"
    assert server.agent.publish("bad", markdown, title=attack)[0] == 201
    assert (
        server.agent(
            "POST",
            "/docs/bad/threads",
            dict(version=1, line=1, body=markdown, request_id="hostile"),
        )[0]
        == 201
    )
    page.goto("/d/bad")
    page.locator(".mark").first.click()
    for selector in ["article", ".snippet", "aside section"]:
        expect(page.locator(selector)).to_contain_text("<script>")
        photos = page.locator(selector + " a").filter(has_text="photo")
        expect(photos.first).to_have_attribute("rel", "noopener noreferrer")
        for photo in photos.all():
            expect(photo).to_have_attribute("rel", "noopener noreferrer")
    expect(page.locator("a[href^='javascript:']")).to_have_count(0)
    expect(page.locator("header h1")).to_have_text(attack)
    expect(page.locator("main script,[onerror],img[src]")).to_have_count(0)
    expect(page.locator("a[href]").filter(has_text="click")).to_have_count(0)
    assert not page.evaluate("window.bad")

    # Also exercise the browser's guard if unsafe HTML ever reaches it.
    def unsafe(route: Route) -> None:
        response = route.fetch()
        doc = response.json()
        doc["html"] += attack
        comment = doc["threads"][0]["comments"][0]
        comment["html"] = attack
        comment["by"]["name"] = attack
        route.fulfill(response=response, json=doc)

    page.route("**/docs/bad?html=1", unsafe)
    page.reload()
    expect(page.locator("aside .author")).to_contain_text(attack)
    expect(page.locator("main script,[onerror],img[src]")).to_have_count(0)
    expect(page.locator("a[href]").filter(has_text="click")).to_have_count(0)
    assert not page.evaluate("window.bad")


def test_selection_and_mobile_keyboard(page: Page) -> None:
    page.goto("/d/river")
    block = page.locator('[data-line="1"]')
    block.evaluate("""e => {
        getSelection().selectAllChildren(e)
        e.click()
    }""")
    expect(page.locator("aside")).to_be_hidden()
    page.evaluate("getSelection().removeAllRanges()")
    comment(block)
    page.locator("textarea").focus()
    page.set_viewport_size({"width": 360, "height": 390})
    expect(page.locator("textarea")).to_be_in_viewport(ratio=1)
    expect(block).to_be_in_viewport()


def test_list_failure(page: Page, server: Server) -> None:
    server.fail = "docs"
    page.goto("/")
    expect(page.get_by_role("alert")).to_contain_text("Try again")
    server.fail = ""
    page.get_by_text("Retry").click()
    expect(page.locator(".row")).to_have_count(1)


def test_draft_after_publish(page: Page, server: Server) -> None:
    page.goto("/d/river")
    page.locator(".mark").first.wait_for()
    page.evaluate("""sessionStorage.setItem("draft:river:1:12", JSON.stringify({
        version:1, line:12, body:"Earlier note", request_id:"sample"
    }))""")
    page.reload()
    page.get_by_text("Resume draft from v1").click()
    expect(page.locator("textarea")).to_have_value("Earlier note")
    page.locator("textarea").fill("Edited")
    page.locator(".primary").click()
    expect(page.locator("aside section")).to_contain_text("Edited")
    data = next(data for method, _, data in server.calls if method == "POST")
    assert data["version"] == 1 and data["line"] == 12 and data["body"] == "Edited"


@pytest.mark.parametrize("width", [390, 1360])
def test_keep_place(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    page.goto("/d/river")
    paragraph = page.locator('[data-line="80"]')
    paragraph.scroll_into_view_if_needed()
    page.reload()
    expect(paragraph).to_be_in_viewport()
    comment(paragraph)
    page.locator("textarea").fill("This far down")
    page.locator(".primary").click()
    expect(page.locator("aside section")).to_contain_text("This far down")
    expect(paragraph).to_be_in_viewport(ratio=1)
    page.reload()
    expect(page.locator("aside section")).to_contain_text("This far down")
    expect(paragraph).to_be_in_viewport()


def test_step_by_keyboard(page: Page) -> None:
    page.goto("/d/river")
    page.get_by_label("Next thread").press("Enter")
    page.keyboard.press("Enter")
    expect(page.locator(".selected")).to_have_attribute("data-line", "5")
    expect(page.get_by_label("Next thread")).to_be_focused()
    page.get_by_text("Thread 2").press("Enter")
    expect(page.get_by_text("Thread 2")).to_be_focused()


def test_refresh_with_fragment(page: Page, server: Server) -> None:
    page.goto("/d/river#part")
    page.locator(".mark").first.wait_for()
    server.fail = "events"
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.get_by_text("Try again shortly.")).to_be_visible()
    server.fail = ""
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.get_by_text("Try again shortly.")).to_have_count(0)
    assert server.agent.publish("river", RIVER + "New passage", 2)[0] == 200
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.get_by_text("Document updated", exact=False).click()
    expect(page.get_by_text("New passage")).to_be_visible()


def test_proxy_failure(page: Page, server: Server) -> None:
    server.fail = "proxy"
    page.goto("/")
    expect(page.get_by_role("alert")).to_contain_text("Please try again")
    expect(page.get_by_text("Retry")).to_be_visible()


def test_another_thread(page: Page) -> None:
    page.goto("/d/river")
    marker = page.locator('[data-at="1"]')
    marker.tap()
    page.locator("textarea").fill("Unfinished reply")
    page.get_by_text("New thread").tap()
    expect(page.locator("textarea")).to_be_focused()
    page.locator("textarea").fill("What time was sunrise?")
    page.locator(".primary").tap()
    expect(marker).to_have_text("2")
    expect(page.locator("aside section")).to_contain_text("What time was sunrise?")
    page.get_by_text("Thread 1").click()
    expect(page.locator("textarea")).to_have_value("Unfinished reply")


@pytest.mark.parametrize("width", [390, 1360])
@pytest.mark.parametrize("dark", [False, True])
def test_discussion(visitor: Page, agent: Api, width: int, dark: bool) -> None:
    page = visitor
    page.set_viewport_size({"width": width, "height": 844})
    page.emulate_media(color_scheme="dark" if dark else "light")
    text = RIVER.split("Site |")[0]
    assert agent.publish("river", text, title=TITLE)[0] == 201
    page.goto("/")
    page.locator("[autocomplete=current-password]").fill(PASSWORD)
    page.keyboard.press("Enter")
    page.get_by_role("searchbox").fill("river")
    page.keyboard.press("Enter")
    page.wait_for_url("**/?q=river")
    page.get_by_text(TITLE).tap()
    comment(page.locator('[data-line="5"]'))
    question = "Did we record on both banks?"
    page.locator("textarea").fill(question)
    page.locator(".primary").tap()
    expect(page.locator("aside section")).to_contain_text(question)
    (event,) = agent("GET", "/events")[1]["events"]
    assert event["comment"]["body"] == question
    assert event["thread"]["written_on"]["line"] == 5
    path = "/threads/" + event["thread"]["id"]
    answer = "Yes, three sites on each bank. I added that detail."
    assert agent("POST", path + "/comments", dict(body=answer, request_id="reply"))[0] == 201
    revised = text.replace("along the water", "along the water, three on each bank")
    assert agent.publish("river", revised, 1, TITLE)[0] == 200
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    refresh = page.get_by_text("Document updated", exact=False)
    assert refresh.evaluate("""e => {
        const button = e.getBoundingClientRect()
        const panel = document.querySelector("aside").getBoundingClientRect()
        return button.right <= panel.left || button.bottom <= panel.top
    }""")
    refresh.tap()
    expect(page.locator("article")).to_contain_text("three on each bank")
    expect(page.locator("aside")).to_contain_text(answer)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    expect(page.get_by_text("New thread")).to_be_in_viewport(ratio=1)
    page.get_by_text("Resolve", exact=True).tap()
    expect(page.locator(".bar")).to_contain_text("0 open")
    assert agent("GET", path)[1]["resolved"]


def test_clear_earlier_draft(page: Page, server: Server) -> None:
    page.goto("/d/river")
    comment(page.locator('[data-line="1"]'))
    page.locator("textarea").fill("A draft")
    assert server.agent.publish("river", RIVER + "New text", 2)[0] == 200
    page.reload()
    resume = page.get_by_text("Resume draft from v2")
    resume.tap()
    page.locator("textarea").fill("")
    page.keyboard.press("Escape")
    expect(resume).to_have_count(0)
    expect(page.locator("aside")).to_be_hidden()


@pytest.mark.parametrize("width", [390, 1360])
def test_reader_tools(page: Page, server: Server, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    page.context.grant_permissions(["clipboard-write", "clipboard-read"])
    attack = '<script>window.bad=true</script>\n\n<img src="/x" onerror="window.bad=true">'
    assert server.agent.publish("sample", attack)[0] == 201
    assert server.agent.publish("sample", "Latest", 1)[0] == 200
    page.goto("/d/sample")

    def use_tool(label: str) -> None:
        if width == 390:
            page.get_by_label("Document menu").tap()
        page.get_by_label(label).tap()

    page.get_by_label("Show Markdown source").tap()
    page.get_by_label("Version", exact=True).select_option("1")
    source = page.locator(".source")
    expect(source).to_be_visible()
    assert "view=source" in page.url and "version=1" in page.url
    page.reload()
    expect(source.locator("span").first).to_have_text("1\n2\n3")
    assert source.locator("span").last.text_content() == attack
    expect(source.locator("script,img")).to_have_count(0)
    assert not page.evaluate("window.bad")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    page.get_by_label("Copy Markdown").tap()
    expect(page.get_by_role("status")).to_have_text("Copied")
    assert page.evaluate("navigator.clipboard.readText()") == attack
    page.get_by_label("Copy link").tap()
    page.wait_for_function("async () => await navigator.clipboard.readText() === location.href")

    with page.expect_popup() as popup:
        use_tool("Open plain text")
    raw = popup.value
    assert raw.evaluate("document.contentType") == "text/plain"
    assert raw.locator("body").inner_text() == attack
    assert not raw.evaluate("window.bad")
    raw.close()
    expect(page.get_by_label("Download Markdown")).to_have_attribute("download", "")
    with page.expect_download() as download:
        use_tool("Download Markdown")
    assert download.value.suggested_filename == "sample.md"
    assert download.value.path().read_bytes() == attack.encode()

    with page.expect_download() as shortcut:
        page.keyboard.press("d")
    assert shortcut.value.suggested_filename == "sample.md"
    assert shortcut.value.path().read_bytes() == attack.encode()
    with page.expect_popup() as opened:
        page.keyboard.press("r")
    assert opened.value.locator("body").inner_text() == attack
    opened.value.close()
    use_tool("Keyboard shortcuts")
    expect(page.get_by_role("dialog")).to_contain_text("Switch view")
    page.keyboard.press("Escape")
    page.keyboard.press("?")
    page.get_by_text("Close", exact=True).tap()
    page.emulate_media(color_scheme="dark")
    dark = page.evaluate("getComputedStyle(document.documentElement).backgroundColor")
    use_tool("Change theme")
    light = page.evaluate("getComputedStyle(document.documentElement).backgroundColor")
    assert light != dark
    page.keyboard.press("t")
    page.reload()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    page.emulate_media(color_scheme="light")
    assert page.evaluate("getComputedStyle(document.documentElement).backgroundColor") == dark
    page.get_by_label("Show rendered document").tap()
    page.keyboard.press("t")
    assert page.evaluate("getComputedStyle(document.documentElement).backgroundColor") == light
    assert "version=1" in page.url and "view=" not in page.url
    expect(page.locator("article")).to_contain_text("<script>")


@pytest.mark.parametrize("width", [390, 1360])
def test_switch_at_passage(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    page.goto("/d/river")
    paragraph = page.locator('[data-line="60"]')
    paragraph.evaluate("e => e.scrollIntoView()")
    before = page.evaluate("scrollY")
    page.keyboard.press("m")
    expect(page.locator(".source")).to_be_visible()
    assert page.locator(".source span").first.evaluate("""e => {
        const y = e.getBoundingClientRect().top + 59 * parseFloat(getComputedStyle(e).lineHeight)
        return y >= 0 && y < innerHeight
    }""")
    page.keyboard.press("m")
    expect(paragraph).to_be_in_viewport()
    assert page.evaluate("scrollY") == before
    comment(paragraph)
    field = page.locator("textarea")
    field.press_sequentially("mclrdt?")
    expect(field).to_have_value("mclrdt?")
    expect(page.locator("dialog")).to_be_hidden()
    page.get_by_label("Show Markdown source").tap()
    page.keyboard.press("m")
    comment(paragraph)
    expect(field).to_have_value("mclrdt?")


def test_rotate_in_source(page: Page) -> None:
    page.goto("/d/river")
    paragraph = page.locator('[data-line="60"]')
    paragraph.evaluate("e => e.scrollIntoView()")
    page.keyboard.press("m")
    page.set_viewport_size({"width": 844, "height": 390})
    page.keyboard.press("m")
    expect(paragraph).to_be_in_viewport(ratio=1)


@pytest.mark.parametrize("width", [390, 1360])
def test_delete_error_at_passage(page: Page, server: Server, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    page.goto("/d/river")
    page.locator('[data-line="80"]').evaluate("e => e.scrollIntoView()")
    server.fail = "docs/river"
    if width == 390:
        page.get_by_label("Document menu").tap()
    page.once("dialog", lambda d: d.accept())
    page.get_by_label("Delete document").tap()
    expect(page.get_by_text("Try again shortly.").first).to_be_in_viewport(ratio=1)


@pytest.mark.parametrize("width", [390, 1360])
def test_send_in_place(page: Page, server: Server, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    page.goto("/d/river")
    comment(page.locator('[data-line="40"]'))
    page.evaluate("window.initial = document.querySelector('article')")
    y = page.evaluate("scrollY")
    field = page.locator("textarea")
    expect(page.locator(".submit")).to_contain_text("⌘/Ctrl + Enter")
    field.fill("  ")
    field.press("Control+Enter")
    field.fill("One question")
    field.dispatch_event("keydown", {"key": "Enter", "metaKey": True, "isComposing": True})
    field.dispatch_event("keydown", {"key": "Enter", "ctrlKey": True, "repeat": True})
    expect(field).to_be_editable()
    assert not any(m == "POST" for m, _, _ in server.calls)

    held: list[Route] = []
    page.route("**/docs/river/threads?*", lambda route: held.append(route))
    field.press("Meta+Enter")
    expect(page.locator(".pending")).to_contain_text("Sending…One question")
    field.press("Meta+Enter")
    assert len(held) == 1
    first = held[0]
    assert first.fetch().status == 201
    first.abort()
    expect(page.locator(".composer .error")).to_be_visible()
    expect(field).to_have_value("One question")
    page.unroute("**/docs/river/threads?*")
    field.press("Control+Enter")
    expect(page.locator("aside section")).to_contain_text("One question")
    assert [data for m, _, data in server.calls if m == "POST"] == [first.request.post_data_json]
    # In the margin, the comment on the words has a note of its own beside that on the passage.
    expect(page.locator('[data-at="40"]')).to_have_text(["2"] if width == 390 else ["1", "1"])
    expect(field).to_be_focused()
    field.fill("A reply")
    field.press("Meta+Enter")
    expect(page.locator("aside section").last).to_contain_text("A reply")
    field.fill("Keep me")
    for action, label in [("Resolve", "Reopen"), ("Reopen", "Resolve")]:
        page.get_by_text(action, exact=True).click()
        expect(page.get_by_text(label, exact=True)).to_be_focused()
        expect(field).to_have_value("Keep me")
    page.get_by_text("New thread").click()
    expect(field).to_be_focused()
    assert page.evaluate("scrollY") == y
    assert page.evaluate("window.initial.isConnected")
    page.keyboard.press("Escape")
    page.keyboard.press("?")
    expect(page.locator("dialog")).to_contain_text("⌘/Ctrl + Enter")


@pytest.mark.parametrize("width", [390, 1360])
def test_live_pages(page: Page, server: Server, owner: Api, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    library = page.context.new_page()
    library.set_viewport_size({"width": width, "height": 844})
    library.goto("/")
    search = library.get_by_role("searchbox")
    search.fill("unfinished")
    page.goto("/d/river")
    page.locator('[data-at="40"]').click()
    field = page.locator("textarea")
    field.fill("My draft")
    field.evaluate("e => e.setSelectionRange(1, 4)")
    y = page.evaluate("scrollY")
    page.evaluate("window.first = document.querySelector('aside section')")
    target = "/threads/" + server.ids[-1]
    answer = "Both banks. <script>bad()</script>"
    assert server.agent("POST", target + "/comments", dict(body=answer, request_id="a"))[0] == 201
    assert server.agent.publish("birds", title="Birds")[0] == 201
    expect(page.locator("aside section").last).to_contain_text(answer)
    expect(page.locator("aside script")).to_have_count(0)
    expect(library.get_by_text("Birds")).to_be_visible()
    expect(library.locator(".waiting")).to_have_text("2 waiting")
    expect(search).to_have_value("unfinished")
    assert owner("PATCH", target, {"resolved": True})[0] == 200
    assert server.agent.publish("river", "Introduction\n\n" + RIVER, 2, TITLE)[0] == 200
    expect(page.locator('[data-at="40"]')).to_have_count(0)
    expect(page.get_by_text("Reopen")).to_be_visible()
    expect(page.get_by_text("Document updated", exact=False)).to_be_visible()
    expect(library.locator(".waiting")).to_have_text("1 waiting")
    expect(page.get_by_label("Version", exact=True)).to_have_value("2")
    expect(field).to_have_value("My draft")
    expect(field).to_be_focused()
    assert field.evaluate("e => [e.selectionStart, e.selectionEnd]") == [1, 4]
    assert page.evaluate("window.first.isConnected")
    assert page.evaluate("scrollY") == y
    field.press("Control+Enter")
    expect(page.locator('[data-at="40"]')).to_have_text("1")
    expect(page.locator("aside section").last).to_contain_text("My draft")
    library.close()


@pytest.mark.parametrize("width", [390, 1360])
def test_live_version(page: Page, server: Server, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    page.goto("/d/river?view=source")
    source = page.locator(".source span").last
    source.evaluate("e => {scrollTo(0,500); getSelection().selectAllChildren(e)}")
    position = page.evaluate("scrollY")
    assert server.agent.publish("river", "Replacement", 2)[0] == 200
    expect(page.get_by_text("Document updated", exact=False)).to_be_visible()
    assert page.evaluate("scrollY") == position
    assert "Listening at dawn" in page.evaluate("getSelection().toString()")
    expect(source).to_be_visible()
    page.get_by_label("Version", exact=True).select_option("1")
    expect(page.get_by_label("Version", exact=True)).to_have_value("1")
    assert server.agent.publish("river", "Another", 3)[0] == 200
    expect(page.get_by_text("Document updated", exact=False)).to_be_visible()
    expect(page.get_by_label("Version", exact=True)).to_have_value("1")
    expect(source).to_contain_text("five sites")


@pytest.mark.parametrize("width", [390, 1360])
def test_restart_and_sign_out(page: Page, client: Client, agent: Api, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    page.unroute("**/*")
    with make_server("127.0.0.1", 0, client.app) as http:
        base = f"http://localhost:{http.server_port}"
        http.set_app(create_app(client.path, base))
        thread = Thread(target=http.serve_forever, args=(0.02,))
        thread.start()
        try:
            page.goto(base + "/d/river#part")
            comment(page.locator('[data-line="1"]'))
            page.locator("textarea").fill("Still here")
        finally:
            http.shutdown()
            thread.join()
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.get_by_text("Updates delayed", exact=False)).to_be_visible()
    with make_server("127.0.0.1", http.server_port, create_app(client.path, base)) as restarted:
        thread = Thread(target=restarted.serve_forever, args=(0.02,))
        thread.start()
        try:
            data = dict(version=2, line=1, body="Another thread", request_id="new")
            assert agent("POST", "/docs/river/threads", data)[0] == 201
            expect(page.locator('[data-at="1"]')).to_have_text("2", timeout=8000)
            expect(page.get_by_text("Updates delayed", exact=False)).to_have_count(0)
            page.context.clear_cookies()
            expect(page.get_by_text("Sign-in ended", exact=False)).to_be_visible()
            expect(page.locator("textarea")).to_have_value("Still here")
            assert (
                page.evaluate("""async () => {
                let calls = 0
                window.fetch = () => calls++
                window.dispatchEvent(new Event("focus"))
                return calls
            }""")
                == 0
            )
            page.get_by_text("Sign in again").click()
            expect(page.locator("[autocomplete=current-password]")).to_be_visible()
        finally:
            restarted.shutdown()
            thread.join()


@pytest.mark.parametrize("width", [390, 1360])
def test_resume_long_discussion(page: Page, server: Server, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    target = "/threads/" + server.ids[0] + "/comments"
    for i in range(18):
        data = dict(body=f"Recording number {i}", request_id=f"recording-{i}")
        assert server.agent("POST", target, data)[0] == 201
    page.goto("/d/river")
    page.locator('[data-at="1"]').click()
    discussion = page.locator(".conversation")
    discussion.evaluate("""e => {
        e.scrollTop = 320
        getSelection().selectAllChildren(e.querySelectorAll("section p")[5])
        Object.defineProperty(document, "hidden", {value:true, configurable:true})
        document.dispatchEvent(new Event("visibilitychange"))
    }""")
    assert server.agent("POST", target, dict(body="Final recording", request_id="final"))[0] == 201
    page.evaluate("""() => {
        delete document.hidden
        document.dispatchEvent(new Event("visibilitychange"))
    }""")
    expect(discussion.locator("section").last).to_contain_text("Final recording")
    assert discussion.evaluate("e => e.scrollTop") == 320
    assert page.evaluate("getSelection().toString()") == "Recording number 4"


@pytest.mark.parametrize("width", [390, 1360])
def test_resume_after_second_publication(page: Page, server: Server, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    page.goto("/d/river")
    comment(page.locator('[data-line="40"]'))
    page.locator("textarea").fill("On recording 40")
    assert server.agent.publish("river", RIVER + "Notes", 2, TITLE)[0] == 200
    page.goto("/d/river")
    resume = page.get_by_text("Resume draft from v2")
    expect(resume).to_be_visible()
    y = page.locator("article").evaluate("e => e.getBoundingClientRect().top")
    assert server.agent.publish("river", "Earlier\n\n" * 4 + RIVER, 3, TITLE)[0] == 200
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.get_by_text("Document updated", exact=False)).to_be_visible()
    assert page.locator("article").evaluate("e => e.getBoundingClientRect().top") == y
    resume.tap()
    page.locator("textarea").press("Meta+Enter")
    expect(page.locator("aside section")).to_contain_text("On recording 40")
    expect(page.locator("aside blockquote")).to_contain_text("Recording 40")
    expect(page.locator("article .selected")).to_have_count(0)
    expect(page.locator('[data-at="48"]')).to_have_count(0)


@pytest.mark.parametrize("width", [390, 1360])
def test_second_thread_keeps_place(page: Page, server: Server, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    page.goto("/d/river")
    page.locator('[data-at="1"]').click()
    page.locator("textarea").fill("Partway through")
    positions = """() => ["aside section", "textarea"].map(
        s => document.querySelector(s).getBoundingClientRect().top)"""
    before = page.evaluate(positions)
    data = dict(version=2, line=1, body="Follow-up", request_id="second")
    assert server.agent("POST", "/docs/river/threads", data)[0] == 201
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.get_by_text("Thread 2")).to_be_visible()
    assert page.evaluate(positions) == before
    expect(page.locator("textarea")).to_be_focused()


@pytest.mark.parametrize("width", [390, 1360])
def test_live_list_focus(
    page: Page, server: Server, owner: Api, width: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    # Keep all three documents in the same group to exercise reordering by date.
    assert owner("PATCH", "/threads/" + server.ids[1], {"resolved": True})[0] == 200
    monkeypatch.setattr("arty.docs.moment", lambda: "2099-01-01T00:00:00Z")
    assert server.agent.publish("birds", title="Birds")[0] == 201
    assert server.agent.publish("wind", title="Wind")[0] == 201
    page.goto("/")
    river = page.locator('a[href="/d/river"]')
    river.focus()
    expect(page.locator(".row").first).to_contain_text("Wind")
    assert owner("DELETE", "/docs/wind")[0] == 204
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator(".row").first).to_contain_text("Birds")
    expect(river).to_be_focused()
    assert server.agent.publish("river", RIVER, 2, "New title")[0] == 200
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator(".row").first).to_contain_text("New title")
    expect(river).to_be_focused()


@pytest.mark.parametrize("width", [390, 1360])
def test_first_thread_during_draft(page: Page, server: Server, owner: Api, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    page.goto("/d/river")
    comment(page.locator('[data-line="44"]'))
    field = page.locator("textarea")
    field.fill("Still writing")
    positions = """() => ["aside blockquote", "textarea"].map(
        s => document.querySelector(s).getBoundingClientRect().top)"""
    before = page.evaluate(positions)
    data = dict(version=2, line=44, body="A new thread", request_id="first")
    status, thread = server.agent("POST", "/docs/river/threads", data)
    assert status == 201
    tab = page.get_by_text("Thread 1")
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(tab).to_be_visible()
    assert page.evaluate(positions) == before
    assert owner("PATCH", "/threads/" + thread["id"], {"resolved": True})[0] == 200
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(tab).to_have_count(0)
    assert page.evaluate(positions) == before
    expect(field).to_be_focused()
    expect(field).to_have_value("Still writing")


PAPERS = {
    "automatic": "rgb(253, 253, 252)",
    "light": "rgb(253, 253, 252)",
    "dark": "rgb(23, 23, 22)",
    "catppuccin": "rgb(239, 241, 245)",
    "latte": "rgb(239, 241, 245)",
    "frappe": "rgb(48, 52, 70)",
    "macchiato": "rgb(36, 39, 58)",
    "mocha": "rgb(30, 30, 46)",
}


def test_theme_before_paint(visitor: Page) -> None:
    page = visitor
    page.emulate_media(color_scheme="light")
    page.add_init_script("""new MutationObserver((_, observer) => {
        if (document.querySelector('link[rel=stylesheet]')) {
            window.beforeStyle = document.documentElement.dataset.theme
            observer.disconnect()
        }
    }).observe(document, {childList:true, subtree:true})""")
    page.goto("/")
    picker = page.get_by_role("combobox", name="Theme")
    expect(picker).to_have_value("automatic")
    for choice, paper in PAPERS.items():
        picker.select_option(choice)
        page.reload()
        expect(picker).to_have_value(choice)
        assert page.evaluate("window.beforeStyle") == (
            "latte" if choice == "catppuccin" else choice
        )
        expect(page.locator("html")).to_have_css("background-color", paper)
    page.evaluate("localStorage.setItem('theme','unknown')")
    page.reload()
    expect(picker).to_have_value("automatic")
    assert page.evaluate("window.beforeStyle") == "automatic"


def test_theme_pages(page: Page) -> None:
    for url, ready in [
        ("/", ".row"),
        ("/settings", "nav"),
        ("/d/river", "article"),
        ("/d/river?view=source", ".source"),
        ("/d/missing", ".error"),
    ]:
        page.goto(url)
        page.locator(ready).first.wait_for()
        if page.locator("header").count():
            page.get_by_label("Document menu").tap()
        picker = page.get_by_role("combobox", name="Theme")
        expect(picker).to_be_in_viewport()
        for choice, paper in PAPERS.items():
            page.emulate_media(color_scheme="light")
            picker.select_option(choice)
            expect(page.locator("html")).to_have_css("background-color", paper)
            page.emulate_media(color_scheme="dark")
            expected = {"automatic": "dark", "catppuccin": "mocha"}.get(choice, choice)
            expect(page.locator("html")).to_have_css("background-color", PAPERS[expected])


def test_theme_in_discussion(page: Page) -> None:
    other = page.context.new_page()
    other.goto("/")
    page.goto("/d/river")
    page.locator('[data-at="20"]').tap()
    field = page.locator("textarea")
    field.fill("Along the shore")
    field.evaluate("e=>e.setSelectionRange(2,6)")
    y = page.evaluate("scrollY")
    page.get_by_label("Document menu").tap()
    picker = page.get_by_role("combobox", name="Theme")
    picker.press("End")
    expect(other.get_by_role("combobox", name="Theme")).to_have_value("mocha")
    expect(field).to_have_value("Along the shore")
    assert field.evaluate("e=>[e.selectionStart,e.selectionEnd]") == [2, 6]
    assert page.evaluate("scrollY") == y
    block = page.locator(".selected")
    block.evaluate("e=>getSelection().selectAllChildren(e)")
    picker.click()
    page.keyboard.press("ArrowUp")
    page.keyboard.press("Enter")
    expect(picker).to_have_value("macchiato")
    assert page.evaluate("getSelection().toString()") == block.inner_text()
    other.evaluate("localStorage.removeItem('theme')")
    expect(picker).to_have_value("automatic")
    other.close()


def test_theme_contrast(page: Page, server: Server) -> None:
    def luminance(rgb: str) -> float:
        def linear(channel: str) -> float:
            value = int(channel) / 255
            return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

        red, green, blue = map(linear, rgb.removeprefix("rgb(").removesuffix(")").split(","))
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    path = "/threads/" + server.ids[1] + "/comments"
    reply = dict(body="See [`sample`](/settings)", request_id="example")
    assert server.agent("POST", path, reply)[0] == 201
    page.set_viewport_size({"width": 1360, "height": 844})
    page.goto("/d/river")
    page.locator('[data-at="5"]').click()
    page.locator("textarea").fill("A reply")
    for choice in PAPERS:
        page.get_by_role("combobox", name="Theme").select_option(choice)
        pairs = page.evaluate("""() => {
            const root = getComputedStyle(document.documentElement)
            const pairs = {}
            for (const selector of ['article', '.kicker .author', '.kicker time', '.selected',
                    'article a', 'aside a code', 'th', 'pre .k', '.notice', '.notice a',
                    '.mark', 'textarea',
                    '.composer .primary', '.submit span', '.icon', '.active']) {
                let node = document.querySelector(selector)
                const color = getComputedStyle(node).color
                while (getComputedStyle(node).backgroundColor === 'rgba(0, 0, 0, 0)')
                    node = node.parentElement
                pairs[selector] = [color, getComputedStyle(node).backgroundColor]
            }
            if (root.getPropertyValue('--overlay')) {
                const field = document.querySelector('textarea')
                pairs.border = [getComputedStyle(field).borderColor, root.backgroundColor]
                pairs.scrollbar = root.scrollbarColor.match(/rgb\\([^)]+\\)/g)
            }
            return pairs
        }""")
        for element, (foreground, background) in pairs.items():
            low, high = sorted(map(luminance, (foreground, background)))
            minimum = 3 if element in ("border", "scrollbar") else 4.5
            assert (high + 0.05) / (low + 0.05) >= minimum, (
                choice,
                element,
                foreground,
                background,
            )


def test_awaiting_first(page: Page, server: Server, owner: Api) -> None:
    assert server.agent.publish("wind", title="A" * 160)[0] == 201
    page.reload()
    expect(page.locator(".group")).to_have_text(["Awaiting you", "Nothing for you to do"])
    expect(page.locator(".row").first).to_contain_text(TITLE)
    expect(page.locator(".summary")).to_have_text("1 note awaits you")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    assert owner("PATCH", "/threads/" + server.ids[1], {"resolved": True})[0] == 200
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator(".group")).to_have_text(["Nothing for you to do"])
    expect(page.locator(".summary")).to_have_text("0 notes await you")


def test_margin_notes(page: Page) -> None:
    page.set_viewport_size({"width": 1140, "height": 900})
    page.goto("/d/river")
    first = page.locator(".notes").first
    expect(first).to_contain_text("Could we compare both banks?")
    expect(first).to_have_css("width", "320px")
    expect(page.locator("article")).to_have_css("width", "684px")
    assert page.evaluate("""() => {
        const nodes = [...document.querySelectorAll(".notes")].map(n=>n.getBoundingClientRect())
        const block = document.querySelector("[data-line]").getBoundingClientRect()
        return nodes.length > 10 && Math.abs(nodes[0].top - block.top) <= 5 &&
            nodes.every((n,i) => n.left >= block.right && n.right <= innerWidth &&
                (!i || n.top >= nodes[i-1].bottom))
    }""")
    page.set_viewport_size({"width": 1139, "height": 900})
    expect(page.locator('[data-line="1"] + .notes')).to_be_visible()
    page.set_viewport_size({"width": 390, "height": 844})
    page.locator(".note-title").first.press("Enter")
    expect(page.locator('[data-line="1"] + .notes textarea')).to_have_css("font-size", "16px")
    page.keyboard.press("Escape")
    expect(page.locator("article pre code").first).to_have_css("font-variant-ligatures", "normal")
    expect(page.locator("article")).to_have_css("font-variant-ligatures", "none")
    assert page.evaluate("""document.fonts.check('15px "JetBrains Mono"')""")


def test_table_note(page: Page, server: Server) -> None:
    page.goto("/d/river")
    row = page.locator("tbody tr[data-line]").first
    row.press("Enter")
    field = page.locator("textarea")
    field.fill("Just this row")
    page.set_viewport_size({"width": 390, "height": 480})
    expect(page.locator("aside.pinned")).to_be_visible()
    assert page.locator("aside").evaluate("""panel => {
        const r = panel.getBoundingClientRect()
        for (let y = r.top + 8; y < r.bottom - 8; y += 16)
            for (let x = r.left + 8; x < r.right - 8; x += 16)
                if (!panel.contains(document.elementFromPoint(x, y))) return false
        return true
    }""")
    page.locator("textarea").press("Meta+Enter")
    expect(page.locator(".note-row aside section")).to_contain_text("Just this row")
    page.keyboard.press("Escape")
    expect(page.locator(".note-row .snippet")).to_contain_text("Just this row")
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    assert [data["line"] for m, _, data in server.calls if m == "POST"] == [
        int(row.get_attribute("data-line") or "0")
    ]


@pytest.mark.parametrize("width", [390, 1440])
def test_live_note_focus(page: Page, server: Server, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 900})
    page.goto("/d/river")
    target = "/threads/" + server.ids[0] + "/comments"
    for selector in [".mark", ".note-title"]:
        control = page.locator(selector).first
        control.focus()
        answer = "Update for " + selector
        data = dict(body=answer, request_id=selector)
        assert server.agent("POST", target, data)[0] == 201
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(page.locator(".notes").first).to_contain_text(answer)
        expect(control).to_be_focused()


def test_list_item_in_margin(page: Page, server: Server) -> None:
    assert server.agent.publish("walk", "# Walk\n\n- Start here")[0] == 201
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto("/d/walk")
    item = page.locator("li")
    item.press("Enter")
    expect(page.locator("aside")).to_be_visible()
    assert item.evaluate("""item => {
        const text = item.getBoundingClientRect()
        const note = document.querySelector("aside").getBoundingClientRect()
        return note.left > text.right && Math.abs(note.top - text.top) <= 5
    }""")


@pytest.mark.parametrize("width,height", [(390, 844), (375, 667)])
def test_phone_composer(page: Page, width: int, height: int) -> None:
    page.set_viewport_size(dict(width=width, height=height))
    page.goto("/d/river")
    comment_on_passage(page.locator('[data-line="44"]'))
    field = page.get_by_role("textbox", name="Write a comment…")
    expect(field).to_have_css("font-size", "16px")
    expect(page.locator(".submit span")).to_be_hidden()
    expect(page.locator(".selected")).to_be_in_viewport(ratio=1)
    quote = page.locator("aside blockquote")
    expect(quote).to_be_hidden()
    field.focus()
    page.set_viewport_size(dict(width=width, height=400))
    expect(quote).to_be_in_viewport(ratio=1)
    assert quote.evaluate("e => e.clientHeight === 3 * parseFloat(getComputedStyle(e).lineHeight)")
    initial = field.evaluate("e => e.clientHeight")
    field.fill("Another observation.\n" * 30)
    assert field.evaluate("e => e.scrollHeight > e.clientHeight")
    assert field.evaluate("e => e.clientHeight") > initial
    for control in [field, page.locator(".submit button"), page.get_by_label("Close discussion")]:
        expect(control).to_be_in_viewport(ratio=1)
    field.fill("Short")
    assert field.evaluate("e => e.clientHeight") == initial


def test_panned_phone_reply(page: Page, server: Server) -> None:
    for i in range(6):
        data = dict(body=f"Another recording {i}", request_id=f"clip-{i}")
        assert server.agent("POST", "/threads/" + server.ids[0] + "/comments", data)[0] == 201
    page.goto("/d/river")
    page.locator('[data-at="1"]').tap()
    field = page.get_by_role("textbox", name="Write a reply…")
    field.focus()
    page.evaluate("""() => {
        Object.defineProperty(visualViewport, "height", {value:400})
        visualViewport.dispatchEvent(new Event("resize"))
        Object.defineProperty(visualViewport, "offsetTop", {value:80})
        visualViewport.dispatchEvent(new Event("scroll"))
    }""")
    initial = field.evaluate("e => e.clientHeight")
    field.fill("More detail\n" * 20)
    assert field.evaluate("e => e.clientHeight") > initial
    expect(page.locator("aside section p").last).to_be_in_viewport(ratio=1)
    assert page.locator("aside").evaluate("""e => {
        const r = e.getBoundingClientRect()
        return r.top >= 80 && r.bottom === 480 &&
            e.querySelector(".submit").getBoundingClientRect().bottom <= r.bottom
    }""")
    data = dict(body="One more clip", request_id="extra")
    assert server.agent("POST", "/threads/" + server.ids[0] + "/comments", data)[0] == 201
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    latest = page.locator("aside section p").last
    expect(latest).to_have_text("One more clip")
    expect(latest).to_be_in_viewport(ratio=1)
    expect(field).to_be_focused()


@pytest.mark.parametrize("target", ["document", "list"])
def test_phone_standalone_comment(page: Page, target: str) -> None:
    page.goto("/d/river")
    if target == "document":
        page.locator(".bar").get_by_role("button", name="Comment").tap()
    else:
        page.locator("article li").first.press("Enter")
    field = page.get_by_role("textbox", name="Write a comment…")
    field.focus()
    for height in (844, 667, 400):
        page.set_viewport_size(dict(width=390, height=height))
        if height == 400:
            expect(page.locator("aside.compact")).to_be_visible()
        for draft in ("Short", "Another observation.\n" * 30):
            field.fill(draft)
            expect(page.locator(".submit button")).to_be_in_viewport(ratio=1)
            assert page.locator("aside").evaluate("""panel => {
                const send = panel.querySelector(".submit button").getBoundingClientRect()
                return panel.getBoundingClientRect().bottom - send.bottom < 12
            }""")
