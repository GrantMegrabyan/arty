import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from pages import BASE, Server
from playwright.sync_api import Browser, Error, Page, expect, sync_playwright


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
def server() -> Server:
    return Server()


@pytest.fixture
def page(browser: Browser, server: Server) -> Iterator[Page]:
    page = browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True)
    page.set_default_timeout(3000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/*", server.serve)
    yield page
    page.close()
    assert not errors
    assert not server.outside


def test_sign_in_search(page: Page, server: Server) -> None:
    server.signed_in = False
    page.goto(BASE + "/d/river")
    page.locator("[autocomplete=current-password]").fill("example")
    page.keyboard.press("Enter")
    expect(page.locator("main > h1")).to_have_text("A river at first light")
    page.get_by_text("‹ Documents").click()
    expect(page.locator(".waiting")).to_have_text("1 waiting")
    page.get_by_text("Load more").click()
    expect(page.locator(".row")).to_have_count(5)
    for term, count in [("night sky", 1), ("nothing", 0)]:
        page.get_by_role("searchbox").fill(term)
        page.keyboard.press("Enter")
        expect(page.locator(".row")).to_have_count(count)
    expect(page.locator(".empty")).to_be_visible()


@pytest.mark.parametrize("width", [360, 390, 1360])
def test_read(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(BASE + "/d/river")
    page.locator('[data-line="5"]').tap()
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
    page.goto(BASE + "/d/river")
    page.locator('[data-at="5"]').click()
    expect(page.locator(".notice")).to_contain_text("changed")
    expect(page.locator("aside small")).to_have_text("agent")
    page.get_by_text("Thread 2").click()
    expect(page.locator("aside small")).to_have_text("person")
    page.get_by_label("Previous thread").click()
    expect(page.locator(".notice")).to_be_visible()
    page.get_by_label("Next thread").click()
    page.get_by_text("Resolve", exact=True).click()
    page.wait_for_event("load")
    assert ("PATCH", "threads/6", {"resolved": True}) in server.calls
    expect(page.locator('[data-at="7"]')).to_have_count(0)
    page.get_by_label("Resolved").check()
    page.locator('[data-at="7"]').click()
    page.get_by_text("Reopen").click()
    page.wait_for_event("load")
    assert ("PATCH", "threads/3", {"resolved": False}) in server.calls
    page.get_by_label("Close discussion").click()
    page.locator("footer .excerpt").last.click()
    expect(page.locator("aside a")).to_have_attribute("href", "?version=1")
    page.locator("textarea").fill("Still relevant")
    page.get_by_text("Reply", exact=True).click()
    page.wait_for_event("load")
    assert any(path == "threads/4/comments" for _, path, _ in server.calls)


@pytest.mark.parametrize("selector", ['[data-line="1"]', ".bar button:last-child"])
def test_retry(page: Page, server: Server, selector: str) -> None:
    page.goto(BASE + "/d/river")
    page.locator(selector).click()
    page.locator("textarea").fill("My draft")
    page.reload()
    page.locator(selector).click()
    expect(page.locator("textarea")).to_have_value("My draft")
    server.fail = "docs/river/threads"
    page.locator(".primary").tap()
    expect(page.get_by_role("alert").last).to_have_text("Try again shortly.")
    server.fail = ""
    page.get_by_text("Retry").tap()
    page.wait_for_event("load")
    first, second = [data for method, _, data in server.calls if method == "POST"]
    assert first == second and first["request_id"] and first["version"] == 2
    assert first["body"] == "My draft"
    assert first.get("line") == (1 if "line" in selector else None)


def test_history_delete_and_refresh(page: Page, server: Server) -> None:
    page.goto(BASE + "/d/river")
    page.locator("select").select_option("1")
    page.locator(".mark").first.click()
    expect(page.locator("aside")).to_be_visible()
    expect(page.locator("textarea")).to_have_count(0)
    page.keyboard.press("Escape")
    page.get_by_text("Read the latest").click()
    expect(page.locator("select")).to_have_value("2")
    server.html += "<p>New text</p>"
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.get_by_text("Document updated", exact=False)).to_be_visible()
    page.locator("summary").click()
    page.once("dialog", lambda d: d.dismiss())
    page.get_by_text("Delete document").click()
    assert not any(m == "DELETE" for m, _, _ in server.calls)
    page.once(
        "dialog",
        lambda d: d.accept() if "all versions and all comments" in d.message else d.dismiss(),
    )
    page.get_by_text("Delete document").click()
    expect(page.locator("h1")).to_have_text("Documents")
    assert ("DELETE", "docs/river", {}) in server.calls


def test_settings(page: Page, server: Server) -> None:
    page.context.grant_permissions(["clipboard-write", "clipboard-read"])
    page.goto(BASE + "/settings")
    expect(page.get_by_text("Last used", exact=False)).to_be_visible()
    page.get_by_label("Agent name").fill("builder")
    page.get_by_text("Create token").click()
    page.get_by_text("Copy", exact=True).click()
    expect(page.get_by_text("Copied")).to_be_visible()
    assert page.evaluate("navigator.clipboard.readText()") == "sample only"
    page.get_by_text("Done").click()
    expect(page.get_by_text("sample only")).to_have_count(0)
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
    server.docs[0]["title"] = attack
    server.html += attack
    server.threads[0]["comments"][0]["html"] = attack
    server.threads[0]["comments"][0]["by"] = {"name": attack, "kind": "agent"}
    page.goto(BASE + "/d/river")
    page.locator(".mark").first.click()
    expect(page.locator("main > h1")).to_have_text(attack)
    expect(page.locator("main script,[onerror],img[src]")).to_have_count(0)
    expect(page.locator("a[href]").filter(has_text="click")).to_have_count(0)
    assert not page.evaluate("window.bad")


def test_selection_and_mobile_keyboard(page: Page) -> None:
    page.goto(BASE + "/d/river")
    block = page.locator('[data-line="1"]')
    block.evaluate("""e => {
        getSelection().selectAllChildren(e)
        e.click()
    }""")
    expect(page.locator("aside")).to_be_hidden()
    page.evaluate("getSelection().removeAllRanges()")
    block.tap()
    page.locator("textarea").focus()
    page.set_viewport_size({"width": 360, "height": 390})
    expect(page.locator("textarea")).to_be_in_viewport(ratio=1)
    expect(block).to_be_in_viewport()


def test_list_failure(page: Page, server: Server) -> None:
    server.fail = "docs"
    page.goto(BASE)
    expect(page.get_by_role("alert")).to_contain_text("Try again")
    server.fail = ""
    page.get_by_text("Retry").click()
    expect(page.locator(".row")).to_have_count(4)


def test_draft_after_publish(page: Page, server: Server) -> None:
    page.goto(BASE + "/d/river")
    page.locator(".mark").first.wait_for()
    page.evaluate("""sessionStorage.setItem("draft:river:1:12", JSON.stringify({
        version:1, line:12, body:"Earlier note", request_id:"sample"
    }))""")
    page.reload()
    page.get_by_text("Resume draft from v1").click()
    expect(page.locator("textarea")).to_have_value("Earlier note")
    page.locator("textarea").fill("Edited")
    page.locator(".primary").click()
    page.wait_for_event("load")
    data = next(data for method, _, data in server.calls if method == "POST")
    assert data["version"] == 1 and data["line"] == 12 and data["body"] == "Edited"


@pytest.mark.parametrize("width", [390, 1360])
def test_keep_place(page: Page, width: int) -> None:
    page.set_viewport_size({"width": width, "height": 844})
    page.goto(BASE + "/d/river")
    paragraph = page.locator('[data-line="80"]')
    paragraph.scroll_into_view_if_needed()
    page.reload()
    expect(paragraph).to_be_in_viewport()
    paragraph.click()
    page.locator("textarea").fill("This far down")
    page.locator(".primary").click()
    expect(page.locator("aside section")).to_contain_text("This far down")
    expect(paragraph).to_be_in_viewport(ratio=1)
    page.reload()
    expect(page.locator("aside section")).to_contain_text("This far down")
    expect(paragraph).to_be_in_viewport()


def test_step_by_keyboard(page: Page) -> None:
    page.goto(BASE + "/d/river")
    page.get_by_label("Next thread").press("Enter")
    page.keyboard.press("Enter")
    expect(page.locator(".selected")).to_have_attribute("data-line", "5")
    expect(page.get_by_label("Next thread")).to_be_focused()
    page.get_by_text("Thread 2").press("Enter")
    expect(page.get_by_text("Thread 2")).to_be_focused()


def test_refresh_with_fragment(page: Page, server: Server) -> None:
    page.goto(BASE + "/d/river#part")
    page.locator(".mark").first.wait_for()
    server.fail = "docs/river"
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.get_by_text("Try again shortly.")).to_be_visible()
    server.fail = ""
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.get_by_text("Try again shortly.")).to_have_count(0)
    server.html += "<p>New passage</p>"
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.get_by_text("Document updated", exact=False).click()
    expect(page.get_by_text("New passage")).to_be_visible()


def test_proxy_failure(page: Page, server: Server) -> None:
    server.fail = "proxy"
    page.goto(BASE)
    expect(page.get_by_role("alert")).to_contain_text("Please try again")
    expect(page.get_by_text("Retry")).to_be_visible()
