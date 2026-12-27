import hashlib
import hmac
import json
import re
import secrets
import time
from pathlib import Path

from arty import docs

KEY_LIFE = 12 * 60 * 60
KEY = re.compile("([a-z0-9-]{1,80})[.]([0-9]{1,18})[.]([0-9]{1,18})[.]([0-9a-f]{64})")
SITE = Path(__file__).with_name("site")
STORAGE = (SITE / "storage.js").read_text()
PLACE = (SITE / "place.js").read_text()
CHECK = """<!doctype html><script>
const ask = url => fetch(url, {mode: "no-cors", cache: "no-store"}).then(() => 1, () => 0)
const wait = new Promise(done => setTimeout(done, 1000, false))
const found = new Promise((done, failed) => {
    const c = new RTCPeerConnection
    c.onicecandidate = e => { if (e.candidate?.candidate) done(true) }
    c.createDataChannel("")
    c.createOffer().then(offer => c.setLocalDescription(offer)).catch(failed)
}).catch(() => false);
(async () => {
    let answers = ""
    for (let n = 0; n < 4; n++) answers += await ask("ALLOWED") + "" + await ask("REFUSED")
    parent.postMessage({arty: "check", answers, found: await Promise.race([found, wait])}, "*")
})()
</script>"""
CHECKS = ("index.html", "control.html")


class Keys:
    def __init__(self) -> None:
        self.secret = secrets.token_bytes(32)

    def make(self, doc_id: str, version: int, files: dict[str, str]) -> str:
        named = f"{doc_id}.{version}.{int(time.time()) + KEY_LIFE}"
        return f"{named}.{self.sign(named, files)}"

    def opens(self, key: str, files: dict[str, str]) -> bool:
        named, _, signature = key.rpartition(".")
        end = int(named.rpartition(".")[2])
        return hmac.compare_digest(signature, self.sign(named, files)) and time.time() < end

    def sign(self, named: str, files: dict[str, str]) -> str:
        # An id can be used again after a deletion, so the key also names what the files hold.
        signed = json.dumps([named, files]).encode()
        return hmac.new(self.secret, signed, hashlib.sha256).hexdigest()


def named_in(key: str) -> tuple[str, int] | None:
    found = KEY.fullmatch(key)
    return (found[1], int(found[2])) if found and docs.valid_id(found[1]) else None


def headers(base_url: str, key: str, media: str) -> dict[str, str]:
    """The same for every file, since an SVG picture is a document with scripts too."""
    own = f"{base_url}/page/{key}/"
    return {
        "Content-Type": media,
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


def picture_address(doc_id: str, version: int, file_hash: str, name: str) -> str:
    # An id can be used again after a deletion, so the address also names what the file holds.
    return f"/picture/{doc_id}/{version}/{file_hash}/{name}"


def picture_headers(media: str) -> dict[str, str]:
    """For a picture in arty's own page. The policy counts if it is ever opened by itself."""
    return {
        "Content-Type": media,
        "Content-Security-Policy": (
            "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; "
            "form-action 'none'; base-uri 'none'; frame-ancestors 'none'; sandbox"
        ),
        "Connection-Allowlist": "(response-origin)",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Referrer-Policy": "no-referrer",
        "X-DNS-Prefetch-Control": "off",
    }


def check(name: str, base_url: str) -> tuple[bytes, dict[str, str]]:
    allowed, refused = f"{base_url}/health", f"{base_url}/page/check/refused"
    html = CHECK.replace("ALLOWED", allowed).replace("REFUSED", refused)
    return html.encode(), {
        "Content-Type": "text/html; charset=utf-8",
        "Content-Security-Policy": (
            f"default-src 'none'; script-src 'unsafe-inline'; connect-src {allowed} {refused}; "
            f"form-action 'none'; base-uri 'none'; frame-ancestors {base_url}; "
            "sandbox allow-scripts"
        ),
        "Referrer-Policy": "no-referrer",
        **({"Connection-Allowlist": f'("{allowed}")'} if name == "index.html" else {}),
    }


def served(name: str, data: bytes) -> bytes:
    return with_scripts(name, data.decode()) if name.endswith(".html") else data


def with_scripts(name: str, html: str) -> bytes:
    """A name cannot end the script, since files.valid_name allows only few characters."""
    at, scripts = after_doctype(html), STORAGE + ";" + PLACE.replace("NAME", name)
    return f"{html[:at]}<script>{scripts}</script>{html[at:]}".encode()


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
