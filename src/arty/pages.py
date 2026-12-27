import hashlib
import hmac
import re
import secrets
import time
from pathlib import Path

from arty import docs

INDEX = "index.html"
MAX_HTML = 1024 * 1024
KEY_LIFE = 12 * 60 * 60
KEY = re.compile("([a-z0-9-]{1,80})[.]([0-9]{1,18})[.]([0-9]{1,18})[.]([0-9a-f]{64})")
SITE = Path(__file__).with_name("site")
STORAGE = (SITE / "storage.js").read_text()
CHECKS = {"index.html": {"Connection-Allowlist": "()"}, "control.html": {}}


class Keys:
    def __init__(self) -> None:
        self.secret = secrets.token_bytes(32)

    def make(self, doc_id: str, version: int) -> str:
        named = f"{doc_id}.{version}.{int(time.time()) + KEY_LIFE}"
        return f"{named}.{self.sign(named)}"

    def opens(self, key: str) -> tuple[str, int] | None:
        found = KEY.fullmatch(key)
        if not found:
            return None
        named, _, signature = key.rpartition(".")
        if not hmac.compare_digest(signature, self.sign(named)):
            return None
        return (found[1], int(found[2])) if time.time() < int(found[3]) else None

    def sign(self, named: str) -> str:
        return hmac.new(self.secret, named.encode(), hashlib.sha256).hexdigest()


def named_in(key: str) -> tuple[str, int] | None:
    found = KEY.fullmatch(key)
    return (found[1], int(found[2])) if found and docs.valid_id(found[1]) else None


def headers(base_url: str, key: str) -> dict[str, str]:
    own = f"{base_url}/page/{key}/"
    return {
        "Content-Type": "text/html; charset=utf-8",
        "Content-Security-Policy": (
            f"default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' {own}; "
            f"style-src 'unsafe-inline' {own}; img-src data: blob: {own}; font-src data: {own}; "
            f"media-src data: blob: {own}; connect-src 'none'; frame-src 'none'; "
            f"form-action 'none'; base-uri 'none'; frame-ancestors {base_url}; "
            "sandbox allow-scripts allow-forms"
        ),
        "Connection-Allowlist": "(response-origin)",
        "Access-Control-Allow-Origin": "*",
        "Referrer-Policy": "no-referrer",
        "X-DNS-Prefetch-Control": "off",
    }


def check(name: str, base_url: str) -> tuple[bytes, dict[str, str]]:
    health = f"{base_url}/health"
    html = (
        f'<!doctype html><script>fetch("{health}", {{mode: "no-cors", cache: "no-store"}})'
        ".then(() => true, () => false)"
        '.then(sent => parent.postMessage({arty: "check", sent}, "*"))</script>'
    )
    return html.encode(), {
        "Content-Type": "text/html; charset=utf-8",
        "Content-Security-Policy": (
            f"default-src 'none'; script-src 'unsafe-inline'; connect-src {health}; "
            f"form-action 'none'; base-uri 'none'; frame-ancestors {base_url}; "
            "sandbox allow-scripts"
        ),
        "Referrer-Policy": "no-referrer",
        **CHECKS[name],
    }


def with_storage(html: str) -> bytes:
    at = after_doctype(html)
    return f"{html[:at]}<script>{STORAGE}</script>{html[at:]}".encode()


def after_doctype(html: str) -> int:
    """Where a script can go without putting the page in quirks mode."""
    at = 1 if html.startswith("\ufeff") else 0
    start = at
    while True:
        while html[at : at + 1] in (" ", "\t", "\n", "\r", "\f"):
            at += 1
        if html.startswith("<!--", at):
            end = html.find("-->", at + 2)
            at = end + 3
        elif html.startswith("<?", at) or html[at : at + 9].lower() == "<!doctype":
            end = html.find(">", at)
            if end >= 0 and html[at + 1] == "!":
                return end + 1
            at = end + 1
        else:
            return start
        if end < 0:
            return start
