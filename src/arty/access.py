import hashlib
import hmac
import logging
import secrets
import sqlite3
import threading
import time
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from http import HTTPStatus
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from _typeshed.wsgi import WSGIEnvironment

log = logging.getLogger(__name__)

OWNER = 1
COOKIE = "__Host-arty"
UNASKED_COOKIE = "__Host-arty-pages"
SESSION_LIFE = timedelta(days=180)
UNASKED_LIFE = timedelta(days=400)  # The longest a browser keeps a cookie.
NOTE_USE_EVERY = timedelta(hours=1)
SECONDS_PER_PASSWORD = 1.0
MAX_WAITING = 5
MIN_PASSWORD = 12
SCRYPT_COST = (2**15, 8, 3)
MAX_NAME = 100
TIME = "%Y-%m-%dT%H:%M:%SZ"


class Who(Enum):
    ANYONE = "no sign-in needed, but never an agent"
    BOTH = "the owner and every agent"
    OWNER = "the owner only"


@dataclass(frozen=True)
class Caller:
    kind: Literal["person", "agent", "nobody"]
    id: int
    name: str

    @property
    def author(self) -> tuple[int | None, int | None]:
        return (self.id, None) if self.kind == "person" else (None, self.id)


NOBODY = Caller("nobody", 0, "")


class Refused(Exception):
    def __init__(
        self,
        status: HTTPStatus,
        code: str,
        message: str,
        details: dict[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.details = details or {}


def not_found(what: str) -> Refused:
    return Refused(HTTPStatus.NOT_FOUND, "not_found", f"No such {what}.")


def admit(db: sqlite3.Connection, environ: "WSGIEnvironment", who: Who, base_url: str) -> Caller:
    if "HTTP_AUTHORIZATION" in environ:
        agent = find_agent(db, environ["HTTP_AUTHORIZATION"])
        if agent is None:
            raise Refused(HTTPStatus.UNAUTHORIZED, "unauthorized", "This token is not valid.")
        if who is not Who.BOTH:
            raise Refused(HTTPStatus.FORBIDDEN, "forbidden", "Only the owner can do this.")
        return agent
    caller = NOBODY if who is Who.ANYONE else find_person(db, read_cookie(environ))
    if caller is None:
        raise Refused(HTTPStatus.UNAUTHORIZED, "unauthorized", "Sign in first.")
    if environ["REQUEST_METHOD"] != "GET" and environ.get("HTTP_ORIGIN") != base_url:
        raise Refused(
            HTTPStatus.FORBIDDEN, "wrong_origin", "The Origin header must be the server's BASE_URL."
        )
    return caller


def find_agent(db: sqlite3.Connection, authorization: str) -> Caller | None:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer":
        return None
    row = db.execute(
        "SELECT tokens.id, tokens.last_used_at, agents.id, agents.name"
        " FROM tokens JOIN agents ON agents.id = tokens.agent_id"
        " WHERE tokens.hash = ? AND tokens.revoked_at IS NULL",
        (digest(token.strip()),),
    ).fetchone()
    if row is None:
        return None
    token_id, last_used_at, agent_id, name = row
    if last_used_at is None or last_used_at <= moment(NOTE_USE_EVERY):
        db.execute("UPDATE tokens SET last_used_at = ? WHERE id = ?", (moment(), token_id))
    return Caller("agent", agent_id, name)


def find_person(db: sqlite3.Connection, cookie: str) -> Caller | None:
    row = db.execute(
        "SELECT people.id, people.name FROM sessions JOIN people ON people.id = person_id"
        " WHERE hash = ? AND last_used_at > ?",
        (digest(cookie), moment(SESSION_LIFE)),
    ).fetchone()
    return Caller("person", *row) if row else None


def renew_session(db: sqlite3.Connection, cookie: str) -> bool:
    due = "FROM sessions WHERE hash = ? AND last_used_at <= ?"
    if not db.execute(f"SELECT 1 {due}", (digest(cookie), moment(NOTE_USE_EVERY))).fetchone():
        return False
    db.execute("UPDATE sessions SET last_used_at = ? WHERE hash = ?", (moment(), digest(cookie)))
    return True


def end_session(db: sqlite3.Connection, cookie: str) -> None:
    db.execute("DELETE FROM sessions WHERE hash = ?", (digest(cookie),))


def read_cookie(environ: "WSGIEnvironment", wanted: str = COOKIE) -> str:
    for part in environ.get("HTTP_COOKIE", "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == wanted:
            return str(value)
    return ""


def set_cookie(value: str, life: timedelta = SESSION_LIFE, name: str = COOKIE) -> str:
    age = int(life.total_seconds())
    return f"{name}={value}; Path=/; Max-Age={age}; HttpOnly; Secure; SameSite=Lax"


def unasked_proof(db: sqlite3.Connection) -> str:
    """What the cookie of a browser that shows pages unasked holds. A new password changes it."""
    [password_hash] = db.execute(
        "SELECT password_hash FROM people WHERE id = ?", (OWNER,)
    ).fetchone()
    return hmac.new(password_hash.encode(), b"pages unasked", hashlib.sha256).hexdigest()


def is_unasked(db: sqlite3.Connection, cookie: str) -> bool:
    return hmac.compare_digest(cookie.encode(), unasked_proof(db).encode())


def set_unasked(db: sqlite3.Connection, unasked: bool = True) -> str:
    if unasked:
        return set_cookie(unasked_proof(db), UNASKED_LIFE, UNASKED_COOKIE)
    return set_cookie("", timedelta(0), UNASKED_COOKIE)


class SignIn:
    def __init__(self) -> None:
        self.waiting = 0
        self.counting = threading.Lock()
        self.turn = threading.Lock()
        self.next_check = 0.0

    def __call__(self, db: sqlite3.Connection, password: str) -> str:
        with self.counting:
            if self.waiting >= MAX_WAITING:
                raise Refused(
                    HTTPStatus.TOO_MANY_REQUESTS,
                    "too_many_requests",
                    "Too many sign-ins are waiting. Try again in a few seconds.",
                )
            self.waiting += 1
        with self.turn:
            try:
                time.sleep(max(0.0, self.next_check - time.monotonic()))
            finally:
                with self.counting:
                    self.waiting -= 1
            self.next_check = time.monotonic() + SECONDS_PER_PASSWORD
            cookie = start_session(db, password)
        if cookie is None:
            raise Refused(HTTPStatus.UNAUTHORIZED, "unauthorized", "Wrong password.")
        return cookie


def start_session(db: sqlite3.Connection, password: str) -> str | None:
    row = db.execute("SELECT password_hash FROM people WHERE id = ?", (OWNER,)).fetchone()
    if row is None:
        log.warning("Nobody can sign in yet. Run: arty owner")
        return None
    if not password_matches(password, row[0]):
        return None
    cookie, now = secrets.token_urlsafe(32), moment()
    db.execute("DELETE FROM sessions WHERE last_used_at <= ?", (moment(SESSION_LIFE),))
    started = db.execute(
        "INSERT INTO sessions (hash, person_id, created_at, last_used_at)"
        " SELECT ?, id, ?, ? FROM people WHERE id = ? AND password_hash = ?",
        (digest(cookie), now, now, OWNER, row[0]),
    )
    return cookie if started.rowcount == 1 else None


def set_owner(db: sqlite3.Connection, name: str, password: str) -> None:
    password_hash = hash_password(password)
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT INTO people (id, name, password_hash) VALUES (?, ?, ?) ON CONFLICT (id)"
            " DO UPDATE SET name = excluded.name, password_hash = excluded.password_hash",
            (OWNER, name, password_hash),
        )
        db.execute("DELETE FROM sessions")


def list_tokens(db: sqlite3.Connection) -> list[dict[str, object]]:
    rows = db.execute(
        "SELECT tokens.id, agents.name, created_at, last_used_at, revoked_at"
        " FROM tokens JOIN agents ON agents.id = agent_id ORDER BY tokens.id"
    )
    fields = ("id", "agent", "created_at", "last_used_at", "revoked_at")
    return [dict(zip(fields, row, strict=True)) for row in rows]


def make_token(db: sqlite3.Connection, agent: str) -> dict[str, object]:
    token, now = f"arty_{secrets.token_urlsafe(32)}", moment()
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO agents (name) VALUES (?) ON CONFLICT DO NOTHING", (agent,))
        made = db.execute(
            "INSERT INTO tokens (agent_id, hash, created_at)"
            " SELECT id, ?, ? FROM agents WHERE name = ?",
            (digest(token), now, agent),
        )
    return {"id": made.lastrowid, "agent": agent, "created_at": now, "token": token}


def revoke_token(db: sqlite3.Connection, token_id: int) -> bool:
    revoked = db.execute(
        "UPDATE tokens SET revoked_at = coalesce(revoked_at, ?) WHERE id = ?",
        (moment(), token_id),
    )
    return revoked.rowcount == 1


def valid_name(name: str) -> bool:
    return 0 < len(name) <= MAX_NAME and name.isprintable() and name == name.strip()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    n, r, p = SCRYPT_COST
    return f"scrypt${n}${r}${p}${salt.hex()}${scrypt(password, salt, n, r, p).hex()}"


def password_matches(password: str, stored: str) -> bool:
    _, n, r, p, salt, expected = stored.split("$")
    found = scrypt(password, bytes.fromhex(salt), int(n), int(r), int(p))
    return hmac.compare_digest(found, bytes.fromhex(expected))


def normal(password: str) -> str:
    return unicodedata.normalize("NFKC", password)


def scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    secret = normal(password).encode("utf-8", "surrogatepass")
    return hashlib.scrypt(secret, salt=salt, n=n, r=r, p=p, maxmem=64 * 1024**2)


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def by(person: int, name: str) -> dict[str, object]:
    return {"kind": "person" if person else "agent", "name": name}


def moment(ago: timedelta = timedelta(0)) -> str:
    return (datetime.now(UTC) - ago).strftime(TIME)
