"""Browser fixtures use the same API as an agent to prepare documents."""

from typing import Any
from urllib.parse import urlsplit

from conftest import Api
from playwright.sync_api import Locator, Route, expect

TITLE = "A river at first light"
RIVER = (
    """At first light, the river is almost silent. A recorder on the
north bank catches the first calls before anyone reaches the footbridge.
## Listening at dawn

We sampled the same ten minutes at six sites along the water.
The most useful comparison came from two bends less than a mile apart.
- Start half an hour before sunrise.
- Keep the microphone clear of reeds.

See the [field notes](/settings) for details.

Site | Observations
--- | ---:
West | WIDE

```python
return WIDE
```

""".replace("WIDE", "sample_" * 24)
    + "".join(
        f"Recording {n}. Wind across the water drowned out the quieter "
        "calls, but the blackbirds came through clearly.\n\n"
        for n in range(20, 100, 2)
    )
)


def comment(block: Locator) -> None:
    """Select a passage and press the button that appears."""
    offer = block.page.get_by_label("Comment on selection")
    block.select_text()
    offer.click()
    expect(offer).to_be_hidden()


def comment_on_passage(block: Locator) -> None:
    """A comment on the whole passage, which only the keyboard starts."""
    block.press("Enter")
    expect(block.page.locator("aside strong")).to_contain_text("Comment on passage")


class Server:
    def __init__(self, base: str, agent: Api) -> None:
        self.base = base
        self.agent = agent
        self.calls: list[tuple[str, str, Any]] = []
        self.fail = ""
        self.outside: list[str] = []
        self.ids: list[str] = []

    def seed(self, owner: Api) -> None:
        first = RIVER.replace("six sites", "five sites").replace(
            "Keep the microphone clear of reeds.", "Inspect the bridge."
        )
        assert self.agent.publish("river", first, title=TITLE)[0] == 201
        for i, line in enumerate([1, 5, 7, 8, None, 5, *range(20, 42, 2)]):
            author = self.agent if i == 1 else owner
            body = "Could we compare both banks?" if i != 1 else "The second recording is ready."
            status, thread = author(
                "POST",
                "/docs/river/threads",
                dict(version=1, line=line, body=body, request_id=str(i)),
            )
            assert status == 201
            self.ids.append(thread["id"])
        assert owner("PATCH", "/threads/" + self.ids[2], {"resolved": True})[0] == 200
        assert self.agent.publish("river", RIVER, 1, TITLE)[0] == 200

    def serve(self, route: Route) -> None:
        request = route.request
        url = urlsplit(request.url)
        if not request.url.startswith(self.base + "/"):
            self.outside.append(request.url)
            route.abort()
            return
        path = url.path.removeprefix("/api/v1/")
        if url.path.startswith("/api/v1/"):
            self.calls.append((request.method, path, request.post_data_json or {}))
        if self.fail == "proxy" and path == "docs":
            route.fulfill(status=502, body="<html>Bad gateway</html>")
        elif self.fail and self.fail == path:
            route.fulfill(
                status=429, json={"error": {"code": "busy", "message": "Try again shortly."}}
            )
        else:
            route.continue_()
