"""Hostile pictures against the real server, with the protections on and off."""

import time
from contextlib import closing
from typing import Any

import pytest
from attacks import PICTURES, PROTECTIONS, SECRET, SHOWN, hostile_picture, other_site, serving
from playwright.sync_api import Page
from test_attacks import Site, browser, site  # noqa: F401

from arty import access, db, docs, files

HELD_FOR = 1.5
ALL = "use policy allowlist"
HTML = b"""<!doctype html><title>It ran</title><script>
fetch("/api/v1/docs/secret").then(r => r.text())
    .then(told => (opener ?? window).postMessage({told}, "*"))</script>"""


def publish(site: Site, doc_id: str, markdown: str | None, sent: dict[str, bytes]) -> None:  # noqa: F811
    with closing(db.connect(site.path)) as connection:
        agent = access.Caller("agent", 1, "builder")
        docs.publish(connection, doc_id, "Pictures", markdown, 0, agent, sent)


def attacks(site: Site) -> dict[str, str]:  # noqa: F811
    return {f"{n}.svg": name for n, name in enumerate(PICTURES) if possible(site, name)}


def possible(site: Site, name: str) -> bool:  # noqa: F811
    return name != "WebRTC" or site.address is not None


def through(site: Site, page: Page, hosts: dict[str, str]) -> set[str]:  # noqa: F811
    """Which attacks got through, by what the page heard, its title and the listeners."""
    found = {name for name, contact in hosts.items() if contact in site.outside.reached}
    if SECRET in str(page.evaluate("window.got")):
        found.add("read a document")
    if page.title() == "taken":
        found.add("change the page of arty")
    return found


@pytest.mark.parametrize("shown", ["in a set", "in Markdown"])
def test_no_picture_does_more_than_show_itself(site: Site, shown: str) -> None:  # noqa: F811
    names = attacks(site)
    for on in (PROTECTIONS - {"img", "use", "policy", "arty", "allowlist"}, PROTECTIONS):
        site.app.on = on
        doc_id = f"pictures-{shown}-{len(on)}".lower().replace(" ", "-")
        hosts, sent = {}, {}
        for file, name in names.items():
            hosts[name] = f"{doc_id} {name}"
            sent[file] = hostile_picture(name, site.outside.host(hosts[name]))
        text = "\n\n".join(f"![{name}]({file})" for file, name in names.items())
        publish(site, doc_id, None if shown == "in a set" else text, sent)
        context, page = site.visit()
        page.goto(f"/d/{doc_id}")
        tag = "img" if on == PROTECTIONS else "iframe"
        where = ".grid" if shown == "in a set" else ".markdown"
        page.wait_for_function(
            "([css, n]) => document.querySelectorAll(css).length === n",
            arg=[f"{where} {tag}", len(names)],
        )
        if on == PROTECTIONS:
            for n in range(len(names)):
                page.locator(f"{where} img").nth(n).scroll_into_view_if_needed()
            widths = f"[...document.querySelectorAll('{where} img')].map(i => i.naturalWidth)"
            page.wait_for_function(f"() => {widths}.every(w => w === 300)")
            if shown == "in a set":
                page.locator(".grid button").first.click()
                for _ in names:
                    page.keyboard.press("ArrowRight")
            page.wait_for_timeout(HELD_FOR * 1000)
            assert through(site, page, hosts) == set()
        else:
            assert wait_for_all(site, page, hosts) == set(hosts)
        context.close()
    site.app.on = PROTECTIONS


def wait_for_all(site: Site, page: Page, hosts: dict[str, str]) -> set[str]:  # noqa: F811
    started, found = time.monotonic(), set[str]()
    while found != set(hosts) and time.monotonic() < started + 10:
        page.wait_for_timeout(100)
        found |= through(site, page, hosts)
    return found


@pytest.mark.parametrize("new_tab", [False, True])
def test_a_picture_opened_directly(site: Site, new_tab: bool) -> None:  # noqa: F811
    # There is no page of arty around it to change.
    names = {file: name for file, name in attacks(site).items() if "change" not in name}
    context, first = site.visit()

    def visit(off: str, leads_to_document: bool) -> set[str]:
        site.app.on = PROTECTIONS - set(off.split())
        doc_id = f"direct-{off.replace(' ', '-')}-{new_tab}".lower()
        hosts = {name: f"{doc_id} {name}" for name in names.values()}
        sent = {
            file: hostile_picture(name, site.outside.host(hosts[name]))
            for file, name in names.items()
        }
        publish(site, doc_id, None, sent)
        first.goto("/health")
        pages = []
        for file in names:
            url = f"/picture/{doc_id}/1/{files.digest(sent[file])}/{file}"
            if new_tab:
                with context.expect_page() as made:
                    first.evaluate("url => { open(url) }", url)
                pages.append(made.value)
            else:
                pages.append(context.new_page())
                pages[-1].goto(url, wait_until="commit")
        started, found = time.monotonic(), set[str]()
        most = 10 if off == ALL else HELD_FOR
        while found != set(hosts) and time.monotonic() < started + most:
            first.wait_for_timeout(100)
            found |= {name for name, at in hosts.items() if at in site.outside.reached}
            listening = [first] if new_tab else pages
            if off == ALL and "read a document" in found:
                continue
            if any(SECRET in str(page.evaluate("window.got")) for page in listening):
                found.add("read a document")
        if off != ALL:
            document = f"{site.base}/d/{doc_id}?version=1"
            for file, page in zip(names, pages, strict=True):
                own = f"{site.base}/picture/{doc_id}/1/{files.digest(sent[file])}/{file}"
                assert page.url == (document if leads_to_document else own)
        for page in pages:
            page.close()
        return found

    try:
        assert visit("", True) == set()
        # Each of the two is enough.
        assert visit("use", False) == set()
        assert visit("policy allowlist", True) == set()
        assert visit(ALL, False) == set(names.values())
    finally:
        site.app.on = PROTECTIONS
        context.close()


@pytest.mark.parametrize("name", ["a.html.png", "a.svg.png"])
def test_false_content_under_a_harmless_ending(site: Site, name: str) -> None:  # noqa: F811
    doc_id = "false-" + name.replace(".", "-")
    data = HTML if "html" in name else hostile_picture("read a document", "localhost:1")
    publish(site, doc_id, None, {name: data})
    url = f"/picture/{doc_id}/1/{files.digest(data)}/{name}"
    got = {}
    for off in ("", "use policy allowlist", "use type", "use policy allowlist type"):
        site.app.on = PROTECTIONS - set(off.split())
        context, page = site.visit()
        page.goto(url)
        page.wait_for_timeout(700)
        got[off] = SECRET in str(page.evaluate("window.got"))
        context.close()
    site.app.on = PROTECTIONS
    # The type alone stops it, the policy alone does too, and without all of them it runs.
    assert list(got.values()) == [False, False, False, True]


def test_another_site_cannot_show_a_picture(site: Site) -> None:  # noqa: F811
    """Another port of the same host counts as the same site, so the cookie is sent there."""
    url = f"{site.base}{SHOWN}"
    got: dict[frozenset[str], Any] = {}
    context, page = site.visit()
    with serving(lambda _: other_site) as (base, _):
        for on in (PROTECTIONS, PROTECTIONS - {"share"}):
            site.app.on = on
            page.goto(f"{base}/?{url}")
            page.wait_for_timeout(300)
            got[on] = page.evaluate("document.querySelector('img').naturalWidth")
        site.app.on = PROTECTIONS - {"share"}
        page.goto(f"{base.replace('localhost', '127.0.0.1')}/?{url}")
        page.wait_for_timeout(300)
        elsewhere = page.evaluate("document.querySelector('img').naturalWidth")
    site.app.on = PROTECTIONS
    context.close()
    assert (list(got.values()), elsewhere) == ([0, 7], 0)
