"""A hostile page against the real server, with its protections on and off.

An attack that does not get through with the protections off would prove nothing.
"""

import os
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from attacks import (
    ATTACKS,
    PROTECTIONS,
    SECRET,
    WRITTEN,
    Outside,
    Weakened,
    hostile,
    other_site,
    own_address,
    serving,
)
from conftest import set_owner
from playwright.sync_api import (
    Browser,
    BrowserContext,
    Dialog,
    Error,
    Page,
    expect,
    sync_playwright,
)

from arty import access, db, docs

NONE: frozenset[str] = frozenset()
COLLECT = """if (top === self) {
    window.got = []
    addEventListener("message", e => got.push(e.data))
    try { localStorage.setItem("note", "in the storage") } catch {}
}"""
AT_ONCE = 21


class Site:
    def __init__(self, browser: Browser, path: Path, base: str, app: Weakened) -> None:
        self.browser, self.path, self.base, self.app = browser, path, base, app
        self.address = own_address()
        self.outside = Outside(self.address or "127.0.0.1")
        with closing(db.connect(path)) as connection:
            cookie = access.start_session(connection, "an example password")
        assert cookie
        secure = base.replace("http:", "https:")
        self.cookies: Any = [
            {"name": access.COOKIE, "value": cookie, "url": secure, "secure": True},
            {"name": "note", "value": "in the cookies", "url": base},
        ]

    def publish(self, doc_id: str, html: str) -> None:
        with closing(db.connect(self.path)) as connection:
            agent = access.Caller("agent", 1, "builder")
            files = {"index.html": html.encode()}
            docs.publish(connection, doc_id, "Mockup", "", 0, agent, files)

    def visit(self) -> tuple[BrowserContext, Page]:
        context = self.browser.new_context(base_url=self.base, accept_downloads=True)
        context.add_cookies(self.cookies)
        context.add_init_script(COLLECT)
        page = context.new_page()
        page.set_default_timeout(15000)
        return context, page

    def page_url(self, page: Page, doc_id: str) -> str:
        url = f"/api/v1/docs/{doc_id}"
        return str(page.evaluate("u => fetch(u).then(r => r.json()).then(d => d.page_url)", url))

    def written(self, host: str) -> bool:
        with closing(db.connect(self.path)) as connection:
            sql = "SELECT count(*) FROM comments WHERE body = ? AND person_id IS NOT NULL"
            found = connection.execute(sql, (f"{WRITTEN} at {host}",)).fetchone()[0]
        return bool(found)


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Error as e:
            if "Executable doesn't exist" not in str(e) or os.getenv("CI"):
                raise
            pytest.skip("Run uv run playwright install chromium")
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def site(browser: Browser, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Site]:
    path = tmp_path_factory.mktemp("attacks") / "arty.db"
    db.upgrade(path)
    set_owner(path, "an example password")
    with closing(db.connect(path)) as connection:
        access.make_token(connection, "builder")
        agent = access.Caller("agent", 1, "builder")
        docs.publish(connection, "secret", "Secret", SECRET, 0, agent)
    with serving(lambda base: Weakened(path, base)) as (base, app):
        site = Site(browser, path, base, app)
        try:
            yield site
        finally:
            site.outside.close()


type Results = dict[tuple[str, bool, frozenset[str]], str]


@pytest.fixture(scope="module")
def results(site: Site) -> Results:
    """Runs every attack with and without a click, with all protections and with none."""
    found: Results = {}
    for on in (PROTECTIONS, NONE):
        jobs = [(name, clicked) for name in ATTACKS for clicked in (False, True)]
        for start in range(0, len(jobs), AT_ONCE):
            found |= run(site, jobs[start : start + AT_ONCE], on)
    return found


def note(page: Page, context: BrowserContext, seen: list[str]) -> None:
    def dialog(shown: Dialog) -> None:
        seen.append("dialog")
        shown.dismiss()

    page.on("dialog", dialog)
    page.on("download", lambda _: seen.append("download"))
    context.on("page", lambda _: seen.append("window"))


def run(site: Site, jobs: list[tuple[str, bool]], on: frozenset[str]) -> Results:
    site.app.on = on
    found: Results = {}
    visits, hosts = [], {}
    for name, clicked in jobs:
        contact = f"{name} {clicked} {len(site.outside.names)}"
        doc_id = "x-" + contact.lower().replace(" ", "-").replace("'", "")
        hosts[contact] = site.outside.host(contact)
        site.publish(doc_id, hostile(name, hosts[contact], clicked))
        context, page = site.visit()
        seen: list[str] = []
        note(page, context, seen)
        page.goto("/health")
        page.goto(f"/d/{doc_id}", wait_until="commit")
        visits.append((name, clicked, contact, doc_id, context, page, seen))
    for _, clicked, _, _, _, page, _ in visits:
        if clicked or on:
            page.wait_for_function("() => window.got?.some(m => m.ready)")
        if clicked:
            page.mouse.click(400, 400)
    page.wait_for_timeout(1500)
    for name, clicked, contact, doc_id, context, page, seen in visits:
        if contact in site.outside.reached:
            seen.append("reached")
        if urlsplit(page.url).path != f"/d/{doc_id}":
            seen.append(f"the tab went to {page.url}")
        else:
            told = page.evaluate("window.got.filter(m => m.told).map(m => m.told)")
            seen += [text for text in told if SECRET in text or "in the" in text or "By " in text]
            if page.title() == "taken":
                seen.append("changed")
        if site.written(hosts[contact]):
            seen.append("written")
        found[name, clicked, on] = ", ".join(seen)
        context.close()
    site.app.on = PROTECTIONS
    return found


@pytest.mark.parametrize("clicked", [False, True], ids=["at once", "after a click"])
@pytest.mark.parametrize("attack", ATTACKS)
def test_attack(site: Site, results: Results, attack: str, clicked: bool) -> None:
    if "WebRTC" in attack and not site.address:
        pytest.skip("WebRTC needs a network address")
    assert results[attack, clicked, NONE], "It has to get through without the protections"
    assert not results[attack, clicked, PROTECTIONS]


@pytest.mark.parametrize(
    ("missing", "attack"),
    [
        ("allowlist", "send by WebRTC"),
        ("policy allowlist", "send by fetch"),
        ("arty allowlist", "send by own address"),
        ("frame policy", "read a document"),
    ],
)
def test_each_protection_is_needed(site: Site, missing: str, attack: str) -> None:
    if "WebRTC" in attack and not site.address:
        pytest.skip("WebRTC needs a network address")
    on = PROTECTIONS - set(missing.split())
    assert run(site, [(attack, False)], on)[attack, False, on]


@pytest.mark.parametrize("missing", ["frame", "policy"])
def test_either_sandbox_keeps_arty_out_of_reach(site: Site, missing: str) -> None:
    on = PROTECTIONS - {missing}
    jobs = [(name, True) for name in ATTACKS if not name.startswith("send")]
    assert not any(run(site, jobs, on).values())


RAN = "<!doctype html><title>It ran</title><script>parent.postMessage('ran', '*')</script>"


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1"])
def test_another_site_cannot_frame_a_page(site: Site, host: str) -> None:
    doc_id = f"framed-{host.replace('.', '-')}"
    site.publish(doc_id, RAN)
    context, page = site.visit()
    page.goto("/health")
    url = site.page_url(page, doc_id)
    with serving(lambda _: other_site) as (base, _):
        other = base.replace("localhost", host)
        got = {}
        for on in (PROTECTIONS, PROTECTIONS - {"policy"}):
            site.app.on = on
            with page.expect_response(url) as shown:
                page.goto(f"{other}/?{url}")
            assert shown.value.status == 200
            page.wait_for_timeout(400)
            got[on] = page.evaluate("got")
    site.app.on = PROTECTIONS
    context.close()
    assert list(got.values()) == [[], ["ran"]]


def test_a_page_opened_directly_leads_to_its_document(site: Site) -> None:
    site.publish("direct", RAN)
    context, page = site.visit()
    page.goto("/health")
    url = site.page_url(page, "direct")
    page.goto(url)
    assert page.url == f"{site.base}/d/direct?version=1"
    site.app.dest = "iframe"
    page.goto(url)
    site.app.dest = ""
    assert (page.url, page.title()) == (url, "It ran")
    context.close()


def test_the_source_of_a_page_does_not_run(site: Site) -> None:
    site.publish("source", RAN)
    context, page = site.visit()
    page.goto("/api/v1/docs/source?format=raw&file=index.html")
    assert "<title>It ran</title>" in page.inner_text("body")
    assert page.title() != "It ran"
    context.close()


THIEF = """<!doctype html><input id=i><script>
setInterval(() => { window.focus(); i.focus() }, 20)
i.oninput = () => parent.postMessage({typed: i.value}, "*")
</script>"""


def test_a_page_cannot_take_what_is_typed_into_a_comment(site: Site) -> None:
    site.publish("thief", THIEF)
    got = {}
    for on in (PROTECTIONS, PROTECTIONS - {"keyboard"}):
        site.app.on = on
        context, page = site.visit()
        page.goto("/d/thief")
        page.wait_for_function("() => document.querySelector('.stage iframe')")
        page.wait_for_timeout(300)
        page.mouse.click(400, 400)
        page.get_by_role("button", name="Comment", exact=True).click()
        page.locator("textarea").click()
        page.keyboard.type("private words", delay=30)
        typed = page.evaluate("got.filter(m => m.typed).length")
        got[on] = (page.locator("textarea").input_value(), typed)
        if on == PROTECTIONS:
            expect(page.get_by_text("arty closed this page")).to_be_visible()
        context.close()
    site.app.on = PROTECTIONS
    assert got.pop(PROTECTIONS) == ("private words", 0)
    [(_, typed)] = got.values()
    assert typed > 0


MOCKUP = """<!doctype html><html lang=en><head><style>p { color: rgb(1, 2, 3) }</style></head><body>
<p style="margin: 7px">Text</p><form><input required value=x><button>Go</button></form>
<a href="#settings">Settings</a><img alt="" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=">
<script>
const r = {}
localStorage.setItem("a", 1)
localStorage.b = "2"
r.storage = [localStorage.getItem("a"), localStorage.b, localStorage.length,
    localStorage.getItem("c"), "b" in localStorage, Object.keys(localStorage).join()]
delete localStorage.b
localStorage.removeItem("a")
r.empty = [localStorage.length, localStorage.key(0), sessionStorage.length]
document.forms[0].onsubmit = e => { e.preventDefault(); r.submitted = true }
document.querySelector("button").click()
const style = getComputedStyle(document.querySelector("p"))
r.style = [style.color, style.margin]
r.mode = [document.compatMode, document.documentElement.lang]
r.dark = matchMedia("(prefers-color-scheme: dark)").matches
r.computed = new Function("return 6 * 7")()
addEventListener("hashchange", () => { r.hash = location.hash; parent.postMessage(r, "*") })
document.querySelector("a").click()
</script></body></html>"""


def test_an_ordinary_mockup_works(site: Site) -> None:
    site.publish("mockup", MOCKUP)
    context, page = site.visit()
    page.goto("/health")
    page.evaluate("localStorage.setItem('theme', 'dark')")
    page.goto("/d/mockup")
    page.wait_for_function("() => got.some(m => m.hash)")
    assert page.evaluate("got.find(m => m.hash)") == {
        "storage": ["1", "2", 2, None, True, "a,b"],
        "empty": [0, None, 0],
        "submitted": True,
        "style": ["rgb(1, 2, 3)", "7px"],
        "mode": ["CSS1Compat", "en"],
        "dark": False,
        "computed": 42,
        "hash": "#settings",
    }
    context.close()


def test_no_script_is_kept_in_the_stored_page(site: Site) -> None:
    site.publish("stored", MOCKUP)
    with closing(db.connect(site.path)) as connection:
        assert docs.read_file(connection, "stored", 1, "index.html") == MOCKUP.encode()
