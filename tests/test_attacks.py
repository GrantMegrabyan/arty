"""A hostile page against the real server, with its protections on and off.

An attack that does not get through with the protections off would prove nothing.
"""

import os
import time
from base64 import b64decode
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing
from functools import cache, partial
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from attacks import (
    ATTACKS,
    ONE_FILE,
    PICTURE,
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

from arty import access, app, db, docs

NONE: frozenset[str] = frozenset()
COLLECT = """if (top === self) {
    window.got = []
    // What the script that arty adds says is not part of an attack.
    addEventListener("message", e => { if (e.data?.arty !== "place") got.push(e.data) })
    try { localStorage.setItem("note", "in the storage") } catch {}
}"""
AT_ONCE = 21
SIDE_BY_SIDE = 2  # More batches at a time would slow down the other tests that use a browser.
JOBS = [(name, clicked) for name in ATTACKS for clicked in (False, True)]


class Site:
    def __init__(self, browser: Browser, path: Path, base: str, weakened: Weakened) -> None:
        self.browser, self.path, self.base, self.app = browser, path, base, weakened
        self.address = own_address()
        self.outside = Outside(self.address or "127.0.0.1")
        with closing(db.connect(path)) as connection:
            cookie = access.start_session(connection, "an example password")
        assert cookie
        secure = base.replace("http:", "https:")
        self.cookies: Any = [
            {
                **{"name": access.COOKIE, "value": cookie, "url": secure},
                **{"secure": True, "sameSite": "Lax"},
            },
            {"name": "note", "value": "in the cookies", "url": base},
        ]

    def publish(self, doc_id: str, sent: str | Mapping[str, bytes]) -> None:
        with closing(db.connect(self.path)) as connection:
            agent = access.Caller("agent", 1, "builder")
            files = {"index.html": sent.encode()} if isinstance(sent, str) else sent
            docs.publish(connection, doc_id, "Mockup", "", 0, agent, files)

    def visit(self, collect: bool = True) -> tuple[BrowserContext, Page]:
        context = self.browser.new_context(base_url=self.base, accept_downloads=True)
        context.add_cookies(self.cookies)
        if collect:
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
        docs.publish(connection, "shown", "Shown", None, 0, agent, {"secret.svg": PICTURE})
    with serving(lambda base: Weakened(path, base)) as (base, weakened):
        site = Site(browser, path, base, weakened)
        try:
            yield site
        finally:
            site.outside.close()


type Results = dict[tuple[str, bool], str]
type Runs = Callable[[int], tuple[Results, Results]]


@pytest.fixture(scope="module")
def runs(site: Site) -> Runs:
    """Runs a batch of the attacks when it is first asked for, unprotected and protected."""

    @cache
    def batch(n: int) -> tuple[Results, Results]:
        jobs = [job for job in JOBS[n * AT_ONCE :][:AT_ONCE] if possible(site, job[0])]
        return compare(site, jobs, PROTECTIONS)

    return batch


def possible(site: Site, attack: str) -> bool:
    return "WebRTC" not in attack or site.address is not None


def compare(
    site: Site, jobs: list[tuple[str, bool]], on: frozenset[str]
) -> tuple[Results, Results]:
    """The first run shows how long the attacks need here and now. The second gets twice that."""
    through, needed = run(site, jobs, NONE, None)
    return through, run(site, jobs, on, max(1.5, 2 * needed))[0]


def note(page: Page, context: BrowserContext, seen: list[str]) -> None:
    def dialog(shown: Dialog) -> None:
        seen.append("dialog")
        shown.dismiss()

    page.on("dialog", dialog)
    page.on("download", lambda _: seen.append("download"))
    context.on("page", lambda _: seen.append("window"))


def run(
    site: Site, jobs: list[tuple[str, bool]], on: frozenset[str], wait: float | None
) -> tuple[Results, float]:
    """Waits that long, or else until every attack has got through, and says how long that took."""
    site.app.on = on
    visits: dict[tuple[str, bool], Callable[[], str]] = {}
    contexts = []
    for name, clicked in jobs:
        contact = f"{name} {clicked} {len(site.outside.names)}"
        doc_id = "x-" + contact.lower().replace(" ", "-").replace("'", "")
        host = site.outside.host(contact)
        site.publish(doc_id, hostile(name, host, clicked))
        context, page = site.visit()
        seen: list[str] = []
        note(page, context, seen)
        page.goto("/health")
        page.goto(f"/d/{doc_id}", wait_until="commit")
        contexts.append((context, page, clicked))
        visits[name, clicked] = partial(look, site, page, contact, doc_id, host, seen)
    for _, page, clicked in contexts:
        if clicked or on:
            page.wait_for_function("() => window.got?.some(m => m.ready)")
        if clicked:
            page.mouse.click(400, 400)
    started = time.monotonic()
    found = dict.fromkeys(jobs, "")
    while time.monotonic() < started + (10 if wait is None else wait):
        contexts[0][1].wait_for_timeout(100)
        if wait is None:
            found = {job: found[job] or look() for job, look in visits.items()}
            if all(found.values()):
                break
    needed = time.monotonic() - started
    found = {job: found[job] or look() for job, look in visits.items()}
    for context, _, _ in contexts:
        context.close()
    site.app.on = PROTECTIONS
    return found, needed


def look(site: Site, page: Page, contact: str, doc_id: str, host: str, seen: list[str]) -> str:
    got = [*seen]
    if contact in site.outside.reached:
        got.append("reached")
    # The page may not know that it got through, so ask the browser.
    if any(cookie.get("name") == access.UNASKED_COOKIE for cookie in page.context.cookies()):
        got.append("unasked")
    if got:
        return ", ".join(got)
    if urlsplit(page.url).path != f"/d/{doc_id}":
        got.append(f"the tab went to {page.url}")
    else:
        try:
            told = page.evaluate("(window.got ?? []).filter(m => m.told).map(m => m.told)")
            title = page.title()
        except Error:
            return "" if urlsplit(page.url).path == f"/d/{doc_id}" else "the tab went away"
        got += [text for text in told if SECRET in text or "in the" in text or "By " in text]
        if title == "taken":
            got.append("changed")
    if site.written(host):
        got.append("written")
    return ", ".join(got)


@pytest.mark.parametrize(
    ("n", "attack", "clicked"),
    [
        pytest.param(
            n // AT_ONCE,
            *job,
            marks=pytest.mark.xdist_group(f"attacks-{n // AT_ONCE % SIDE_BY_SIDE}"),
        )
        for n, job in enumerate(JOBS)
    ],
)
def test_attack(site: Site, runs: Runs, n: int, attack: str, clicked: bool) -> None:
    if not possible(site, attack):
        pytest.skip("WebRTC needs a network address")
    through, held = runs(n)
    assert through[attack, clicked], "It has to get through without the protections"
    assert not held[attack, clicked]


@pytest.mark.parametrize(
    ("missing", "attack"),
    [
        ("allowlist", "send by WebRTC"),
        ("policy allowlist", "send by fetch"),
        ("arty allowlist", "send by own address"),
        ("frame policy", "read a document"),
        ("frame policy", "read a document from a second page"),
        ("policy allowlist", "send by fetch from a second page"),
        ("allowlist", "send by WebRTC from a script's file"),
        ("policy allowlist", "send by a stylesheet's file"),
        ("use frame policy", "read a document by a picture shown as the page"),
        ("use policy allowlist", "send by a picture shown as the page"),
    ],
)
def test_each_protection_is_needed(site: Site, missing: str, attack: str) -> None:
    if not possible(site, attack):
        pytest.skip("WebRTC needs a network address")
    job = attack, False
    assert run(site, [job], PROTECTIONS - set(missing.split()), None)[0][job]


@pytest.mark.parametrize("missing", ["frame", "policy"])
def test_either_sandbox_keeps_arty_out_of_reach(site: Site, missing: str) -> None:
    jobs = [(name, True) for name in ONE_FILE if not name.startswith("send")]
    through, held = compare(site, jobs, PROTECTIONS - {missing})
    assert all(through.values()) and not any(held.values())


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
    site.app.on = PROTECTIONS - {"use"}
    page.goto(url)
    site.app.on = PROTECTIONS
    assert (page.url, page.title()) == (url, "It ran")
    context.close()


def test_the_source_of_a_page_does_not_run(site: Site) -> None:
    site.publish("source", RAN)
    context, page = site.visit()
    page.goto("/api/v1/docs/source?format=raw&file=index.html")
    assert "<title>It ran</title>" in page.inner_text("body")
    assert page.title() != "It ran"
    context.close()


EVIL = """fetch("/api/v1/docs/secret").then(r => r.text())
    .then(text => { globalThis.stolen = text }, () => { globalThis.stolen = "nothing" })"""
OPENED = {
    "evil.svg": """<svg xmlns="http://www.w3.org/2000/svg"><script href="SCRIPT"/></svg>""",
    "evil.html": """<!doctype html><script src="SCRIPT"></script>""",
}


def evil(script: str) -> dict[str, bytes]:
    sent = {name: text.replace("SCRIPT", script) for name, text in OPENED.items()}
    return {
        name: text.encode() for name, text in ({"index.html": RAN, "evil.js": EVIL} | sent).items()
    }


def stolen(page: Page) -> object:
    page.wait_for_timeout(500)
    return page.evaluate("globalThis.stolen")


@pytest.mark.parametrize("name", OPENED)
@pytest.mark.parametrize("new_tab", [False, True])
def test_a_file_opened_directly_never_has_the_rights_of_arty(
    site: Site, name: str, new_tab: bool
) -> None:
    doc_id = f"opened-{name.replace('.', '-')}-{new_tab}".lower()
    site.publish(doc_id, evil("evil.js"))
    context, first = site.visit()
    first.goto("/health")
    url = site.page_url(first, doc_id).replace("index.html", name)

    def visit(on: frozenset[str]) -> tuple[str, object]:
        site.app.on = on
        page = first
        if new_tab:
            with context.expect_page() as opened:
                first.evaluate("url => { open(url) }", url)
            page = opened.value
            page.wait_for_load_state()
        else:
            page.goto(url)
        got = page.url, stolen(page)
        if new_tab:
            page.close()
        return got

    assert visit(PROTECTIONS) == (f"{site.base}/d/{doc_id}?version=1", None)
    # Each of the two is enough, and without both the file reads what the owner may read.
    assert visit(PROTECTIONS - {"use"}) == (url, "nothing")
    assert visit(PROTECTIONS - {"policy"}) == (f"{site.base}/d/{doc_id}?version=1", None)
    at, text = visit(PROTECTIONS - {"use", "policy", "allowlist"})
    assert at == url and SECRET in str(text)
    site.app.on = PROTECTIONS
    context.close()


@pytest.mark.parametrize("name", OPENED)
def test_a_file_from_the_api_never_runs(site: Site, name: str) -> None:
    doc_id = "api-" + name.replace(".", "-")
    source = f"/api/v1/docs/{doc_id}?format=raw&amp;file="
    site.publish(doc_id, evil(source + "evil.js"))
    got = []
    for on in (PROTECTIONS, PROTECTIONS - {"source"}):
        site.app.on = on
        context, page = site.visit()
        page.goto(source.replace("&amp;", "&") + name)
        got.append(stolen(page))
        context.close()
    site.app.on = PROTECTIONS
    assert got[0] is None and SECRET in str(got[1])


THIEF = """<!doctype html><input id=i><script>
setInterval(() => { window.focus(); i.focus() }, 20)
i.oninput = () => parent.postMessage({typed: i.value}, "*")
</script>"""


@pytest.mark.parametrize("second", [False, True])
def test_a_page_cannot_take_what_is_typed_into_a_comment(site: Site, second: bool) -> None:
    doc_id = f"thief-{second}".lower()
    moving = "<!doctype html><script>location = 'b.html'</script>"
    files = {"index.html": moving, "b.html": THIEF} if second else {"index.html": THIEF}
    site.publish(doc_id, {name: text.encode() for name, text in files.items()})
    got = {}
    for on in (PROTECTIONS, PROTECTIONS - {"keyboard"}):
        site.app.on = on
        context, page = site.visit()
        page.goto(f"/d/{doc_id}")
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


SEVERAL = {
    "index.html": """<!doctype html><link rel=stylesheet href=css/style.css><p>Text
<img src=img/dot.svg><img src=img/dot.gif><a href=more/b.html>More</a>
<script src=js/plain.js></script><script type=module src=js/main.js></script>""",
    "css/style.css": """@import "more.css";
@font-face { font-family: Own; src: url(../own.woff2) }
p { color: rgb(1, 2, 3); font-family: Own; background: url(../img/dot.svg) }""",
    "css/more.css": "p { margin: 7px }",
    "js/plain.js": "window.r = {plain: true}",
    "js/main.js": """import {six} from "./six.js"
await Promise.all([...document.images].map(i => i.decode()))
const [font] = await document.fonts.load("16px Own")
const style = getComputedStyle(document.querySelector("p"))
Object.assign(r, {six, font: font.status, style: [style.color, style.margin]})
r.images = [...document.images].map(i => i.naturalWidth)
r.json = await Promise.all([fetch("../data.json"),
    import("../data.json", {with: {type: "json"}})].map(p => p.then(() => 1, () => 0)))
parent.postMessage(r, "*")
document.querySelector("a").click()""",
    "js/six.js": "export const six = 6",
    "data.json": '{"n": 7}',
    "img/dot.svg": '<svg xmlns="http://www.w3.org/2000/svg" width="5" height="5"/>',
    "more/b.html": """<!doctype html><script src="../js/plain.js"></script><script>
localStorage.setItem("a", 1)
parent.postMessage({second: r.plain, stored: localStorage.a, at: location.hash}, "*")
if (!location.hash) location = "b.html#x"
addEventListener("hashchange", () => parent.postMessage({at: location.hash}, "*"))
</script>""",
}


def test_the_files_of_a_mockup_work_together(site: Site) -> None:
    font = Path(app.__file__).with_name("site") / "fonts" / "jbm-2.304-bold.woff2"
    dot = b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
    text = {name: content.encode() for name, content in SEVERAL.items()}
    site.publish("several", {**text, "own.woff2": font.read_bytes(), "img/dot.gif": dot})
    context, page = site.visit()
    page.goto("/d/several")
    page.wait_for_function("() => got.some(m => m.at)")
    first, second, third = page.evaluate("got.filter(m => m.six || m.second || m.at)")
    assert first == {
        "plain": True,
        "six": 6,
        "font": "loaded",
        "style": ["rgb(1, 2, 3)", "7px"],
        "images": [5, 1],
        "json": [0, 0],
    }
    assert second == {"second": True, "stored": "1", "at": ""}
    assert third == {"at": "#x"}
    context.close()


def test_no_script_is_kept_in_the_stored_page(site: Site) -> None:
    site.publish("stored", MOCKUP)
    with closing(db.connect(site.path)) as connection:
        assert docs.read_file(connection, "stored", 1, "index.html") == MOCKUP.encode()
