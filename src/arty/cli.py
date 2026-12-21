import argparse
import getpass
import logging
import os
import re
import sys
from contextlib import closing
from pathlib import Path

import waitress

from arty import access, db
from arty.app import MAX_DOCUMENT_BODY, create_app

THREADS = 2 * (access.MAX_WAITING + 1)
MAX_REQUEST = MAX_DOCUMENT_BODY + 1


def main() -> None:
    parser = argparse.ArgumentParser(prog="arty")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="start the server").set_defaults(run=serve)
    commands.add_parser(
        "owner", help="set the owner's name and password, and sign every device out"
    ).set_defaults(run=owner)
    os.umask(0o077)
    parser.parse_args().run()


def serve() -> None:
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
    database = open_database()
    waitress.serve(
        create_app(database, base_url),
        host=host,
        port=int(port),
        threads=THREADS,
        max_request_body_size=MAX_REQUEST,
    )


def owner() -> None:
    database = open_database()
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


def open_database() -> Path:
    database = Path(os.environ.get("DATA_DIR") or "data") / "arty.db"
    try:
        db.upgrade(database)
    except db.NewerDatabaseError as error:
        sys.exit(f"arty: {error}")
    return database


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
