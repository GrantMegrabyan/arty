import argparse
import fcntl
import getpass
import logging
import os
import re
import signal
import sqlite3
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

import waitress

from arty import access, db, files
from arty.app import MAX_DOCUMENT_BODY, create_app

THREADS = 2 * (access.MAX_WAITING + 1)
MAX_REQUEST = MAX_DOCUMENT_BODY + 1
SWEEP_EVERY = 60 * 60

log = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(prog="arty")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="start the server").set_defaults(run=serve)
    commands.add_parser(
        "owner", help="set the owner's name and password, and sign every device out"
    ).set_defaults(run=owner)
    commands.add_parser(
        "tokens", help="list the agents' tokens that work, without their secret part"
    ).set_defaults(run=tokens)
    for name, run, metavar, kind, text in (
        ("token", token, "NAME", str, "make a token for the agent NAME and print it"),
        ("revoke", revoke, "ID", str, "revoke the token that has this ID in the list of tokens"),
        ("backup", backup, "FILE", Path, "copy the database to FILE, also while the server runs"),
        (
            "restore",
            restore,
            "FILE",
            Path,
            "put the backup FILE in place of the database, with the server stopped",
        ),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("argument", metavar=metavar, type=kind)
        command.set_defaults(run=run)
    os.umask(0o077)
    given = parser.parse_args()
    if "argument" in given:
        given.run(given.argument)
    else:
        given.run()


def serve() -> None:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    host = os.environ.get("HOST") or "127.0.0.1"
    port = os.environ.get("PORT") or "8080"
    if not (port.isdecimal() and int(port) <= 65535):
        sys.exit(f"arty: PORT must be a number from 0 to 65535, not {port!r}")
    base_url = origin(os.environ.get("BASE_URL") or "")
    if base_url is None:
        sys.exit(
            "arty: BASE_URL must be the address in the browser, such as https://docs.example.com:"
            " https, or http for localhost only, and nothing after the host and port"
        )

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    with open_database() as database:
        threading.Thread(target=keep_sweeping, args=(database,), daemon=True).start()
        waitress.serve(
            create_app(database, base_url),
            host=host,
            port=int(port),
            threads=THREADS,
            max_request_body_size=MAX_REQUEST,
        )


def keep_sweeping(database: Path) -> None:
    while True:
        try:
            with closing(db.connect(database)) as connection:
                files.sweep(connection)
        except sqlite3.Error:
            log.exception("The uploads nobody uses could not be removed")
        time.sleep(SWEEP_EVERY)


def owner() -> None:
    with open_database() as database:
        set_owner(database)


def set_owner(database: Path) -> None:
    print(f"This sets the owner in {database.absolute()} and signs every device out.")
    try:
        name = input("Name: ").strip()
        if not access.valid_name(name):
            sys.exit(f"arty: the name must be 1 to {access.MAX_NAME} printable characters")
        password = getpass.getpass(f"Password, {access.MIN_PASSWORD} characters or more: ")
        if min(len(password), len(access.normal(password))) < access.MIN_PASSWORD:
            sys.exit(f"arty: the password needs {access.MIN_PASSWORD} characters or more")
        if getpass.getpass("The same password again: ") != password:
            sys.exit("arty: the passwords differ, so nothing was changed")
    except (EOFError, KeyboardInterrupt):
        sys.exit("\narty: stopped, so nothing was changed")
    with closing(db.connect(database)) as connection:
        access.set_owner(connection, name, password)
    print("Done. Sign in with the new password.")


def token(agent: str) -> None:
    if not access.valid_name(agent):
        sys.exit(
            f"arty: the agent's name must be 1 to {access.MAX_NAME} printable characters,"
            " with no space at either end"
        )
    with existing_database() as connection:
        made = access.make_token(connection, agent)
        others = sum(t["agent"] == agent for t in working_tokens(connection)) - 1
    print(f"Made token {made['id']} for {agent}.", file=sys.stderr)
    if others > 0:
        print(
            f"Tokens made for {agent} before that still work: {others}."
            " To revoke one, find its ID with arty tokens and run arty revoke ID.",
            file=sys.stderr,
        )
    print(made["token"])


def tokens() -> None:
    with existing_database() as connection:
        working = working_tokens(connection)
    row = "{:<6}  {:<20}  {:<20}  {}"
    print(row.format("ID", "MADE", "LAST USED", "AGENT"))
    for t in working:
        print(
            row.format(
                *map(str, (t["id"], t["created_at"], t["last_used_at"] or "never", t["agent"]))
            )
        )


def revoke(token_id: str) -> None:
    with existing_database() as connection:
        found = next((t for t in working_tokens(connection) if str(t["id"]) == token_id), None)
        if found is None:
            sys.exit("arty: no working token has this ID. To see them all, run arty tokens")
        access.revoke_token(connection, int(token_id))
    print(f"Revoked token {token_id} of {found['agent']}.")


def working_tokens(connection: sqlite3.Connection) -> list[dict[str, object]]:
    return [t for t in access.list_tokens(connection) if t["revoked_at"] is None]


def backup(target: Path) -> None:
    database = database_path()
    try:
        db.backup(database, target)
    except (db.BadDatabaseError, db.NewerDatabaseError, sqlite3.Error, OSError) as error:
        sys.exit(f"arty: no backup of {database.absolute()} was made: {error}")
    print(f"Copied {database.absolute()} to {target.absolute()}.")


def restore(source: Path) -> None:
    database = database_path()
    try:
        with locked(database, fcntl.LOCK_EX):
            kept = db.restore(source, database)
    except (db.BadDatabaseError, db.NewerDatabaseError, sqlite3.Error, OSError) as error:
        sys.exit(f"arty: {database.absolute()} was not replaced: {error}")
    print(f"Restored {database.absolute()} from {source.absolute()}.")
    if kept:
        print(f"What was there before is kept as {kept.absolute()}.")
    print(
        "The password, sign-ins and tokens are those of the backup."
        " If you have changed the password or revoked a token since, do it again."
    )


def database_path() -> Path:
    return Path(os.environ.get("DATA_DIR") or "data") / "arty.db"


@contextmanager
def open_database() -> Iterator[Path]:
    database = database_path()
    with locked(database, fcntl.LOCK_SH):
        try:
            db.upgrade(database)
        except db.NewerDatabaseError as error:
            sys.exit(f"arty: {error}")
        yield database


@contextmanager
def existing_database() -> Iterator[sqlite3.Connection]:
    path = database_path()
    try:
        if not path.is_file():
            sys.exit(
                f"arty: there is no database at {path.absolute()}."
                " DATA_DIR must be the server's, and arty owner or arty serve must have run once."
            )
        with open_database() as database, closing(db.connect(database)) as connection:
            yield connection
    except (sqlite3.Error, OSError) as error:
        sys.exit(f"arty: {path.absolute()} cannot be used: {error}")


@contextmanager
def locked(database: Path, how: int) -> Iterator[None]:
    database.parent.mkdir(parents=True, exist_ok=True)
    folder = os.open(database.parent, os.O_RDONLY)
    try:
        try:
            fcntl.flock(folder, how | fcntl.LOCK_NB)
        except BlockingIOError:
            other = "the server or arty owner" if how == fcntl.LOCK_EX else "arty restore"
            sys.exit(
                f"arty: {other} is using {database.absolute()}. Try again when it has stopped."
            )
        yield
    finally:
        os.close(folder)


def origin(url: str) -> str | None:
    label = "[a-z0-9]([a-z0-9-]*[a-z0-9])?"
    found = re.fullmatch(
        rf"(?P<address>(?P<scheme>https)://{label}(\.{label})*|http://localhost)"
        r"(:(?P<port>[1-9][0-9]{0,4}))?/?",
        url.lower(),
    )
    if found is None or int(found["port"] or 0) > 65535:
        return None
    if found["port"] in (None, "443" if found["scheme"] else "80"):
        return found["address"]
    return f"{found['address']}:{found['port']}"
