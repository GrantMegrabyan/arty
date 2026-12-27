"""What a hostile page can say about its place, with the protections on and off."""

from collections.abc import Callable, Iterator
from contextlib import closing
from typing import Any

import pytest
from attacks import PROTECTIONS, serving
from playwright.sync_api import Frame, Page, expect
from test_attacks import Site, browser, site  # noqa: F401

from arty import access, db, threads

HTML = b"<!doctype html><title>Mockup</title><h1>Settings</h1>"
FILES = {"index.html": HTML, "b.html": HTML, "app.js": b"1"}
TRUE = {"arty": "place", "file": "b.html", "hash": "#settings"}
SAY = "message => parent.postMessage(message, '*')"
MARKUP = "#<img/src=x/onerror=document.title='taken'>"
LIES: list[dict[str, Any]] = [
    *(
        {**TRUE, "file": file}
        for file in ("c.html", "app.js", "constructor", "", 1, None, ["b.html"])
    ),
    {**TRUE, "file": "http://localhost/d/secret"},
    {**TRUE, "file": "/d/secret"},
    {**TRUE, "file": "<b>b.html</b>"},
    *(
        {**TRUE, "hash": place}
        for place in ("settings", "#a b", "#a\n", "#a\u202eb", "#\u200b", "#ä", 1)
    ),
    {**TRUE, "hash": "#" + "a" * 200},
    {**TRUE, "hash": "http://localhost/d/secret"},
    {"arty": "place", "file": "b.html"},
    {**TRUE, "arty": "check"},
    *({**TRUE, name: "secret"} for name in ("doc", "thread", "line", "body", "request_id")),
]


@pytest.fixture(autouse=True)
def all_on_again(site: Site) -> Iterator[None]:  # noqa: F811
    yield
    site.app.on = PROTECTIONS


def opened(site: Site, doc_id: str, off: str = "", files: Any = FILES) -> tuple[Page, Frame]:  # noqa: F811
    """The page in arty, without the listener of the other tests, which would read each message."""
    site.app.on = PROTECTIONS - {off}
    site.publish(doc_id, files)
    page = site.visit(collect=False)[1]
    page.goto(f"/d/{doc_id}")
    return page, inside(page)


def inside(page: Page) -> Frame:
    expect(page.frame_locator(".stage iframe").locator("h1")).to_be_visible()
    found = page.query_selector(".stage iframe")
    frame = found and found.content_frame()
    assert frame
    return frame


def say(page: Page, frame: Frame, message: Any, how: str = SAY) -> None:
    """Returns when arty has had the message."""
    count = "addEventListener('message', () => { heard++ })"
    page.evaluate(f"() => {{ window.heard ??= ({count}, 0) }}")
    before = page.evaluate("heard")
    frame.evaluate(how, message)
    page.wait_for_function("n => heard > n", arg=before)


def comment(page: Page) -> str:
    page.get_by_role("button", name="Comment", exact=True).click()
    return page.locator("aside .place").inner_text()


def places(site: Site, doc_id: str) -> list[tuple[Any, ...]]:  # noqa: F811
    with closing(db.connect(site.path)) as connection:
        found = threads.of_doc(connection, doc_id, None)
    return [
        (t["written_on"]["file"], t["written_on"]["place"], t["comments"][0]["body"]) for t in found
    ]


def test_only_the_exact_message_counts(site: Site) -> None:  # noqa: F811
    for off in ("", "form"):
        page, frame = opened(site, f"lies-{off or 'none'}", off)
        for lie in LIES:
            say(page, frame, {**TRUE, "file": "index.html", "hash": "#true"})
            say(page, frame, lie)
            assert (comment(page) == "index.html #true") == (not off), lie
            page.get_by_label("Close discussion").click()
        # An array can have the right names too.
        say(page, frame, {**TRUE, "file": "index.html", "hash": "#true"})
        say(page, frame, TRUE, "all => parent.postMessage(Object.assign([], all), '*')")
        assert (comment(page) == "index.html #true") == (not off)
        page.get_by_label("Close discussion").click()
        others: list[Any] = [None, 1, "place", [TRUE], {}]
        for odd in others:
            if not off:
                say(page, frame, odd)
                assert comment(page) == "index.html #true"
                page.get_by_label("Close discussion").click()
        page.context.close()


@pytest.mark.parametrize("off", ["", "text"])
def test_markup_is_shown_as_text(site: Site, off: str) -> None:  # noqa: F811
    doc_id = f"markup-{off or 'none'}"
    page, frame = opened(site, doc_id, off)
    say(page, frame, {**TRUE, "hash": MARKUP})
    text = comment(page)
    made = page.locator("aside .place img")
    assert (text, made.count()) == (("b.html #", 1) if off else (f"b.html {MARKUP}", 0))
    expect(page.locator("aside label")).to_contain_text("The page says")
    page.locator("textarea").fill("Look")
    page.keyboard.press("Control+Enter")
    expect(page.locator("aside section")).to_contain_text("Look")
    expect(page.locator("aside .where")).to_contain_text("as the page said")
    assert (page.locator("aside .place img").count(), page.title()) == (
        int(bool(off)),
        "Mockup \u00b7 arty",
    )
    assert page.locator(".where a").count() == 0
    page.context.close()


def test_what_an_agent_says_is_text_too(site: Site) -> None:  # noqa: F811
    for off in ("", "text"):
        doc_id = f"agent-{off or 'none'}"
        site.publish(doc_id, FILES)
        with closing(db.connect(site.path)) as connection:
            spot = threads.Spot("b.html", MARKUP)
            agent = access.Caller("agent", 1, "builder")
            threads.start(connection, doc_id, 1, None, "Look", doc_id, agent, spot)
        site.app.on = PROTECTIONS - {off}
        page = site.visit(collect=False)[1]
        page.goto(f"/d/{doc_id}")
        page.get_by_role("button", name="Comments", exact=True).click()
        expect(page.locator(".panel .place")).to_be_visible()
        assert page.locator(".panel .place img").count() == int(bool(off))
        page.context.close()


@pytest.mark.parametrize("off", ["", "kept"])
def test_no_message_changes_a_comment_that_is_being_written(site: Site, off: str) -> None:  # noqa: F811
    doc_id = f"kept-{off or 'none'}"
    page, frame = opened(site, doc_id, off)
    say(page, frame, TRUE)
    assert comment(page) == "b.html #settings"
    field = page.locator("textarea")
    field.click()
    page.keyboard.type("Larger")
    page.evaluate("""() => {
        window.changes = 0
        const all = {subtree: true, childList: true, attributes: true, characterData: true}
        new MutationObserver(made => { changes += made.length })
            .observe(document.querySelector(".panel"), all)
    }""")
    for n in range(20):
        say(page, frame, {**TRUE, "file": "index.html", "hash": f"#{n}"})
    assert page.evaluate("changes") == 0 and not places(site, doc_id)
    expect(field).to_be_focused()
    page.keyboard.type(", please")
    expect(field).to_have_value("Larger, please")
    page.keyboard.press("Control+Enter")
    expect(page.locator("aside section")).to_contain_text("Larger, please")
    place = ("index.html", "#19") if off else ("b.html", "#settings")
    assert places(site, doc_id) == [(*place, "Larger, please")]
    page.context.close()


FLOODS = {
    "many": """setInterval(() => {
        for (let n = 0; n < 200; n++) parent.postMessage(MESSAGE, '*')
    }, 10)""",
    "large": """const large = Array.from({length: 1e6}, (_, n) => ({n}))
        setInterval(() => parent.postMessage(large, '*'), 50)""",
}


@pytest.mark.parametrize("flood", FLOODS)
def test_a_flood_of_messages_ends(site: Site, flood: str) -> None:  # noqa: F811
    script = FLOODS[flood].replace("MESSAGE", str(TRUE))
    for off in ("", "limit"):
        page, frame = opened(site, f"flood-{flood}-{off or 'none'}", off)
        comment(page)
        field = page.locator("textarea")
        field.click()
        page.keyboard.type("Before ")
        page.evaluate("""() => {
            window.heard = 0
            addEventListener("message", e => { if (e.source === frames[0]) heard++ })
        }""")
        frame.evaluate(f"() => {{ {script} }}")
        closed = page.get_by_text("arty closed this page")
        if off:
            page.wait_for_function(
                "([css, n]) => heard > n", arg=["", 3000 if flood == "many" else 3], timeout=30000
            )
            expect(closed).to_have_count(0)
        else:
            expect(closed).to_be_visible()
            page.keyboard.type("and after")
            expect(field).to_have_value("Before and after")
            expect(field).to_be_focused()
            expect(page.locator("iframe")).to_have_count(0)
            # The first click leaves the comment, as it does with a page.
            page.locator(".ask h2").click(force=True)
            page.get_by_role("button", name="Show it again").click()
            inside(page)
        page.context.close()


def test_a_page_may_say_its_place_often(site: Site) -> None:  # noqa: F811
    """A page that writes its state into its address while the reader scrolls is not a flood."""
    page, frame = opened(site, "often")
    for n in range(60):
        frame.evaluate("n => { location.hash = n }", n)
    page.wait_for_timeout(300)
    assert comment(page) == "index.html #59"
    page.context.close()


OTHER = """<!doctype html><button>Open</button><script>
document.querySelector("button").onclick = () => {
    const arty = open(ADDRESS)
    setInterval(() => arty.postMessage(MESSAGE, "*"), 50)
}</script>"""


def framing(html: str) -> Callable[..., list[bytes]]:
    """Another site, with a sandbox around its page, so that its origin is null like the frame's."""

    def app(_: Any, start_response: Callable[..., Any]) -> list[bytes]:
        policy = "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox"
        headers = [("Content-Type", "text/html"), ("Content-Security-Policy", policy)]
        start_response("200 OK", headers)
        return [html.encode()]

    return app


def test_another_window_is_not_heard(site: Site) -> None:  # noqa: F811
    got = []
    for off in ("", "sender"):
        doc_id = f"window-{off or 'none'}"
        site.publish(doc_id, FILES)
        site.app.on = PROTECTIONS - {off}
        context, page = site.visit(collect=False)
        html = OTHER.replace("ADDRESS", f"'{site.base}/d/{doc_id}'").replace("MESSAGE", str(TRUE))
        other = framing(html)
        with serving(lambda _, other=other: other) as (base, _):  # type: ignore[misc]
            page.goto(base)
            with context.expect_page() as made:
                page.locator("button").click()
            arty = made.value
            inside(arty)
            arty.wait_for_timeout(300)
            got.append(comment(arty))
            context.close()
    assert got == ["index.html", "b.html #settings"]


def test_a_page_that_was_replaced_is_not_heard(site: Site) -> None:  # noqa: F811
    """After arty closed the page, nothing it said is offered for a comment."""
    page, frame = opened(site, "replaced")
    say(page, frame, TRUE)
    frame.evaluate(f"() => {{ {FLOODS['many'].replace('MESSAGE', str(TRUE))} }}")
    expect(page.get_by_text("arty closed this page")).to_be_visible()
    page.get_by_role("button", name="Comment", exact=True).click()
    expect(page.locator("textarea")).to_be_visible()
    expect(page.locator("aside .place")).to_have_count(0)
    page.context.close()
