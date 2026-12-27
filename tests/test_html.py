import hmac
import threading
import time
from hashlib import sha256
from typing import Any

import pytest
from conftest import BASE_URL, Api, Client

from arty import files, pages
from arty.app import MAX_DOCUMENT_BODY

HTML = "<!doctype html><title>Settings</title><p>Größe"
HASH = sha256(HTML.encode()).hexdigest()


def publish(
    api: Api, doc: str = "mockup", html: object = HTML, base: int = 0, title: str = "Settings"
) -> tuple[int, Any]:
    return api("PUT", f"/docs/{doc}", {"title": title, "files": {"index.html": html}, "base": base})


def get(client: Client, url: str, dest: str | None = "iframe") -> tuple[int, bytes, dict[str, str]]:
    started: list[Any] = []
    environ = {"REQUEST_METHOD": "GET", "PATH_INFO": url.removeprefix(BASE_URL)}
    if dest:
        environ["HTTP_SEC_FETCH_DEST"] = dest
    body = b"".join(client.app(environ, lambda *given: started.extend(given)))  # type: ignore[arg-type]
    return int(started[0][:3]), body, dict(started[1])


def page_url(owner: Api, doc: str = "mockup", version: int = 1) -> str:
    return str(owner("GET", f"/docs/{doc}?version={version}")[1]["page_url"])


def test_publishing_and_reading(client: Client, agent: Api, owner: Api) -> None:
    status, made = publish(agent)
    assert (status, made["version"], made["url"]) == (201, 1, f"{BASE_URL}/d/mockup")
    for caller in (agent, owner):
        doc = caller("GET", "/docs/mockup")[1]
        assert (doc["kind"], doc["markdown"]) == ("page", "")
        assert doc["files"] == {"index.html": {"sha256": HASH}}
        assert ("page_url" in doc) == (caller is owner)
    assert page_url(owner).startswith(f"{BASE_URL}/page/mockup.1.")
    assert [d["id"] for d in agent("GET", "/docs?q=größe")[1]["docs"]] == ["mockup"]
    assert client.rows("SELECT type, version FROM events") == [("published", 1)]


@pytest.mark.parametrize(
    ("output", "disposition"),
    [("raw", None), ("download", 'attachment; filename="mockup.html"')],
)
@pytest.mark.parametrize("file", ["", "&file=index.html"])
def test_the_source_is_never_a_page(
    client: Client, token: str, agent: Api, output: str, disposition: str | None, file: str
) -> None:
    publish(agent)
    publish(agent, html="New", base=1)
    status, body, headers = client.request(
        "GET", f"/docs/mockup?format={output}&version=1{file}", authorization=f"Bearer {token}"
    )
    assert (status, body) == (200, HTML.encode())
    assert headers["Content-Type"] == "text/plain; charset=utf-8"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers.get("Content-Disposition") == disposition


def test_a_file_that_is_not_there(agent: Api) -> None:
    publish(agent)
    agent.publish("text")
    assert agent("GET", "/docs/mockup?format=raw&file=other.html")[0] == 404
    assert agent("GET", "/docs/text?format=raw&file=index.html")[0] == 404
    assert agent("GET", "/docs/mockup?file=index.html")[0] == 400


def test_versions_and_repeats(client: Client, agent: Api, owner: Api) -> None:
    publish(agent)
    before = client.everything()
    for base in (0, 1, 7):
        assert publish(agent, base=base)[1]["version"] == 1
    assert client.everything() == before
    status, body = publish(agent, html="New", base=0)
    assert (status, body["error"]["latest"]) == (409, 1)
    assert client.everything() == before
    assert publish(agent, html="New", base=1)[1]["version"] == 2
    assert publish(agent, base=2)[1]["version"] == 3
    assert publish(agent, base=3, title="Other")[1]["version"] == 4
    assert client.rows("SELECT count(*) FROM files") == [(2,)]
    assert get(client, page_url(owner, version=2))[1].endswith(b"New")
    assert [v["n"] for v in agent("GET", "/docs/mockup/versions")[1]["versions"]] == [4, 3, 2, 1]


def test_a_document_keeps_its_kind(client: Client, agent: Api) -> None:
    publish(agent)
    agent.publish("text")
    before = client.everything()
    for base in (0, 1):
        status, body = agent.publish("mockup", "Text", base)
        assert (status, body["error"]["code"]) == (422, "invalid")
        assert "HTML page" in body["error"]["message"]
        assert publish(agent, "text", base=base)[0] == 422
    assert client.everything() == before


@pytest.mark.parametrize(
    "files",
    [
        *(None, [], "x", {}, {"other.html": "x"}, {"index.html": None}, {"index.html": "\ud800"}),
        {"index.html": {"sha256": HASH}},
        {"index.html": {"sha256": HASH.upper()}},
        {"index.html": {"sha256": HASH, "more": 1}},
        {"index.html": "x", "dot.png": "x"},
    ],
)
def test_bad_files(client: Client, agent: Api, files: object) -> None:
    status, body = agent("PUT", "/docs/a", {"title": "T", "files": files, "base": 0})
    assert (status, body["error"]["code"]) == (422, "invalid")
    assert client.rows("SELECT * FROM docs") == []


def test_markdown_and_files_do_not_mix(agent: Api) -> None:
    body = {"title": "T", "files": {"index.html": "x"}, "markdown": "x", "base": 0}
    assert agent("PUT", "/docs/a", body)[0] == 422


def test_the_largest_page(agent: Api) -> None:
    assert publish(agent, html="\x01" * files.MAX_TEXT)[0] == 201
    assert publish(agent, "b", "é" * (files.MAX_TEXT // 2) + "x")[0] == 413
    assert 6 * files.MAX_TEXT < MAX_DOCUMENT_BODY


def test_comments_are_on_the_whole_page(agent: Api, owner: Api) -> None:
    publish(agent)
    comment = {"version": 1, "body": "Good", "request_id": "1"}
    status, thread = owner("POST", "/docs/mockup/threads", comment)
    assert (status, thread["now"]["state"]) == (201, "document")
    assert owner("POST", "/docs/mockup/threads", {**comment, "line": 1})[0] == 422
    publish(agent, html="New", base=1)
    [kept] = agent("GET", "/docs/mockup")[1]["threads"]
    assert (kept["id"], kept["now"]["state"]) == (thread["id"], "document")


def test_deleting_a_page_deletes_its_files(client: Client, agent: Api, owner: Api) -> None:
    publish(agent)
    publish(agent, html="Only here", base=1)
    publish(agent, "other")
    url = page_url(owner)
    assert owner("DELETE", "/docs/mockup")[0] == 204
    assert client.rows("SELECT hash FROM files") == [(HASH,)]
    assert client.rows("SELECT doc_id FROM version_files") == [("other",)]
    assert get(client, url)[0] == 404


def test_the_headers_of_a_page(client: Client, agent: Api, owner: Api) -> None:
    publish(agent)
    url = page_url(owner)
    status, body, headers = get(client, url)
    own = url.removesuffix("index.html")
    assert status == 200
    assert headers["Content-Security-Policy"] == (
        f"default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' {own}; "
        f"style-src 'unsafe-inline' {own}; img-src data: blob: {own}; font-src data: {own}; "
        f"media-src data: blob: {own}; connect-src 'none'; frame-src 'none'; "
        f"form-action 'none'; base-uri 'none'; frame-ancestors {BASE_URL}; "
        "sandbox allow-scripts allow-forms"
    )
    assert headers["Connection-Allowlist"] == "(response-origin)"
    assert headers["Access-Control-Allow-Origin"] == "*"
    assert headers["Content-Type"] == "text/html; charset=utf-8"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Cache-Control"] == "no-store"
    assert "Set-Cookie" not in headers
    assert body.startswith(b"<!doctype html><script>")
    assert body.endswith(HTML.removeprefix("<!doctype html>").encode())


@pytest.mark.parametrize("dest", [None, "empty", "embed", "object", "frame", "script", ""])
def test_a_page_is_only_for_a_frame(client: Client, agent: Api, owner: Api, dest: str) -> None:
    publish(agent)
    for url in (page_url(owner), "/page/check/index.html", "/page/check/control.html"):
        status, body, headers = get(client, url, dest)
        assert (status, headers["Content-Type"]) == (403, "application/json")
        assert b"Settings" not in body


def test_an_address_opened_directly(client: Client, agent: Api, owner: Api) -> None:
    publish(agent)
    status, body, headers = get(client, page_url(owner), "document")
    assert (status, body) == (303, b"")
    assert headers["Location"] == f"{BASE_URL}/d/mockup?version=1"
    for path in ("/page/", "/page/check/index.html", "/page//evil.example.com/index.html"):
        assert get(client, path, "document")[0] == 403


def test_a_key_opens_one_version_of_one_document(client: Client, agent: Api, owner: Api) -> None:
    publish(agent)
    publish(agent, html="Two", base=1)
    publish(agent, "other", "Other")
    url = page_url(owner)
    assert get(client, url)[1].endswith(HTML.removeprefix("<!doctype html>").encode())
    key = url.removeprefix(f"{BASE_URL}/page/").removesuffix("/index.html")
    doc_id, version, end, signature = key.split(".")
    other = page_url(owner, "other").split("/")[-2].split(".")[3]
    changed = [
        ("other", version, end, signature),
        (doc_id, "2", end, signature),
        (doc_id, version, str(int(end) + 1), signature),
        (doc_id, version, end, signature[:-1] + ("0" if signature[-1] != "0" else "1")),
        (doc_id, version, end, other),
        (doc_id, version, end, ""),
        (doc_id, version, end),
    ]
    for parts in changed:
        assert get(client, f"/page/{'.'.join(parts)}/index.html")[0] == 404
    for name in ("", "other.html", "../index.html", "index.html/"):
        assert get(client, f"/page/{key}/{name}")[0] == 404
    assert get(Client(client.path), url)[0] == 404


def test_a_key_ends_with_its_document(client: Client, agent: Api, owner: Api) -> None:
    publish(agent)
    url = page_url(owner)
    assert owner("DELETE", "/docs/mockup")[0] == 204
    assert get(client, url)[0] == 404
    publish(agent, html="Another page under the same id")
    assert get(client, url)[0] == 404
    assert get(client, page_url(owner))[0] == 200


def test_a_page_replaced_while_it_is_read(
    client: Client, agent: Api, owner: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    publish(agent)
    url = page_url(owner)
    opens = pages.Keys.opens

    def replace() -> None:
        assert owner("DELETE", "/docs/mockup")[0] == 204
        assert publish(agent, html="Replaced")[0] == 201

    replacing = threading.Thread(target=replace)

    def slow(keys: pages.Keys, key: str, files: dict[str, str]) -> bool:
        opened = opens(keys, key, files)
        if not replacing.ident:
            replacing.start()
            replacing.join(0.5)
        return opened

    monkeypatch.setattr(pages.Keys, "opens", slow)
    status, body, _ = get(client, url)
    replacing.join()
    assert (status, b"Replaced" in body) == (200, False)
    assert get(client, url)[0] == 404


def test_only_the_signature_stops_a_changed_key(
    client: Client, agent: Api, owner: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    publish(agent)
    publish(agent, html="Two", base=1)
    url = page_url(owner).replace("mockup.1.", "mockup.2.")
    assert get(client, url)[0] == 404
    monkeypatch.setattr(hmac, "compare_digest", lambda *_: True)
    assert get(client, url)[1].endswith(b"Two")


def test_a_key_expires(
    client: Client, agent: Api, owner: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    publish(agent)
    url, now = page_url(owner), time.time()
    for hours, status in ((11.9, 200), (12.1, 404)):
        monkeypatch.setattr(time, "time", lambda later=hours: now + later * 3600)
        assert get(client, url)[0] == status
    assert get(client, url, "document")[0] == 303
    assert get(client, page_url(owner))[0] == 200


def test_the_test_frames(client: Client) -> None:
    answers = {name: get(client, f"/page/check/{name}.html") for name in ("index", "control")}
    (_, tested, headers), (_, control, others) = answers.values()
    assert tested == control
    assert headers.pop("Connection-Allowlist") == f'("{BASE_URL}/health")'
    assert headers == others
    assert "sandbox allow-scripts" in headers["Content-Security-Policy"]
    assert get(client, "/page/check/other.html")[0] == 404


@pytest.mark.parametrize(
    ("before", "after"),
    [
        *(("<!DOCTYPE html>", "<html>"), ("\ufeff \n<!doctype html>", "x"), ("", "<p>")),
        ("<!-- a > b --><!---->\n<!doctype html>", "<!doctype html>"),
        *(("<!--><!doctype html>", "x"), ('<?xml version="1.0"?><!doctype html>', "x")),
        *(("", "<!-- never closed <!doctype html>"), ("", "<!doctype html"), ("", "")),
        ("", "<!--a--><p><!doctype html>"),
    ],
)
def test_where_the_added_script_goes(before: str, after: str) -> None:
    place = pages.PLACE.replace("NAME", "more/b.html")
    script = f"<script>{pages.STORAGE};{place}</script>"
    assert pages.with_scripts("more/b.html", before + after).decode() == before + script + after


def test_many_comments_before_the_page_take_no_time() -> None:
    started = time.monotonic()
    pages.with_scripts("index.html", "<!---->" * (files.MAX_TEXT // 7))
    assert time.monotonic() - started < 5
