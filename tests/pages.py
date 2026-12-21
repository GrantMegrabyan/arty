"""An in-memory server for Playwright. All requests stay in the browser test."""

from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Route

SITE = Path(__file__).parents[1] / "src/arty/site"
BASE = "https://example.com"
AT = "2026-03-11T14:30:00Z"
AGENT = dict(name="builder", kind="agent")
SAM = dict(name="Sam", kind="person")
POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
)
HTML = (
    """
<p data-line="1">At first light, the river is almost silent. A recorder on the
north bank catches the first calls before anyone reaches the footbridge.</p>
<h2 data-line="3">Listening at dawn</h2>
<p data-line="5">We sampled the same ten minutes at six sites along the water.
The most useful comparison came from two bends less than a mile apart.</p>
<ul><li data-line="7">Start half an hour before sunrise.</li>
<li data-line="8">Keep the microphone clear of reeds.</li></ul>
<p data-line="10">See the <a href="/settings">field notes</a> for details.</p>
<table><thead><tr data-line="12"><th>Site</th><th>Observations</th></tr></thead>
<tbody><tr data-line="14"><td>West</td><td>WIDE</td></tr></tbody></table>
<pre data-line="16"><code><span class="k">return</span> WIDE</code></pre>
""".replace("WIDE", "sample_" * 24)
    + "".join(
        f'<p data-line="{n}">Recording {n}. Wind across the water drowned out the quieter '
        "calls, but the blackbirds came through clearly.</p>"
        for n in range(20, 100)
    )
)


def thread(n: int, line: int | None, state: str = "same") -> dict[str, Any]:
    body = "Could we compare both banks?" if n != 2 else "Yes, the second recording is ready."
    return dict(
        id=str(n),
        doc="river",
        resolved=n == 3,
        written_on=dict(version=1, line=line, quote="We sampled six sites." if line else None),
        now=dict(
            state=state,
            line=None if state == "removed" else line,
            text="We sampled six sites." if line else None,
        ),
        comments=[
            dict(id=str(n), by=AGENT if n == 2 else SAM, at=AT, body=body, html=f"<p>{body}</p>")
        ],
    )


class Server:
    def __init__(self) -> None:
        self.signed_in = True
        self.calls: list[tuple[str, str, Any]] = []
        self.fail = ""
        self.outside: list[str] = []
        self.docs = [
            dict(
                id="river" if not i else f"notes-{i}",
                title=title,
                version=2,
                updated_at=AT,
                by=AGENT,
                open=2 if i else 16,
                waiting_for_you=int(i == 0),
            )
            for i, title in enumerate(
                [
                    "A river at first light",
                    "The orchard census",
                    "Mapping the night sky",
                    "Notes from the north trail",
                    "A winter planting guide",
                ]
            )
        ]
        self.threads = [
            thread(1, 1),
            thread(2, 5, "changed"),
            thread(3, 7),
            thread(4, 8, "removed"),
            thread(5, None, "document"),
            thread(6, 5),
            *(thread(n, n * 2) for n in range(10, 21)),
        ]
        self.html = HTML
        self.tokens = [dict(id=1, agent="builder", created_at=AT, last_used_at=AT, revoked_at=None)]

    def serve(self, route: Route) -> None:
        request = route.request
        url = urlsplit(request.url)
        if url.netloc != "example.com":
            self.outside.append(request.url)
            route.abort()
            return
        if not url.path.startswith("/api/v1/"):
            file = url.path.removeprefix("/site/")
            if file not in {"app.js", "reader.js", "style.css"}:
                file = "index.html"
            route.fulfill(path=SITE / file, headers={"Content-Security-Policy": POLICY})
            return
        path = url.path[8:]
        method = request.method
        data = request.post_data_json or {}
        self.calls.append((method, path, data))
        query = parse_qs(url.query)
        if self.fail == "proxy" and path == "docs":
            route.fulfill(status=502, body="<html>Bad gateway</html>")
        elif self.fail == path:
            route.fulfill(
                status=429, json={"error": {"code": "busy", "message": "Try again shortly."}}
            )
        elif path == "session":
            self.signed_in = method == "POST"
            route.fulfill(status=204)
        elif not self.signed_in:
            route.fulfill(status=401, json={"error": {"message": "Sign in."}})
        elif path == "me":
            route.fulfill(json=SAM)
        elif path == "docs":
            words = query.get("q", [""])[0].lower().split()
            matches = [d for d in self.docs if all(w in str(d["title"]).lower() for w in words)]
            start = int(query.get("before", ["0"])[0])
            route.fulfill(
                json={
                    "docs": matches[start : start + 4],
                    "next": "4" if len(matches) > start + 4 else None,
                }
            )
        elif method == "DELETE":
            route.fulfill(status=204)
        elif path.endswith("/versions"):
            route.fulfill(
                json={"versions": [dict(n=n, title="River", by=AGENT, at=AT) for n in (2, 1)]}
            )
        elif method == "GET" and path.startswith("docs/"):
            doc = next(d for d in self.docs if d["id"] == path[5:])
            result = dict(doc, latest=2, at=AT, markdown="", threads=self.threads)
            result["version"] = int(query.get("version", ["2"])[0])
            if query.get("html") == ["1"]:
                result["html"] = self.html
            route.fulfill(json=result)
        elif path == "tokens":
            if method == "GET":
                route.fulfill(json={"tokens": self.tokens})
            else:
                route.fulfill(
                    status=201,
                    json=dict(id=2, agent=data["agent"], created_at=AT, token="sample only"),
                )
        elif path.startswith("threads/") or path.endswith("/threads"):
            if path.endswith("/threads"):
                item = thread(
                    100 + len(self.threads),
                    data.get("line"),
                    "same" if "line" in data else "document",
                )
                item["comments"] = []
                self.threads.append(item)
            else:
                item = next(t for t in self.threads if t["id"] == path.split("/")[1])
            item["resolved"] = data.get("resolved", False)
            if method == "POST":
                item["comments"].append(
                    dict(id="new", by=SAM, at=AT, body=data["body"], html=escape(data["body"]))
                )
            route.fulfill(status=200 if method == "PATCH" else 201, json=item)
        else:
            route.fulfill(status=404, json={"error": {"message": "Missing."}})
