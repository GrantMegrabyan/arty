import argparse
import logging
import os
import sys
from pathlib import Path

import waitress

from arty import db
from arty.app import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="arty")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="start the server").set_defaults(run=serve)
    parser.parse_args().run()


def serve() -> None:
    host = os.environ.get("HOST") or "127.0.0.1"
    port = os.environ.get("PORT") or "8080"
    if not (port.isdecimal() and int(port) <= 65535):
        sys.exit(f"arty: PORT must be a number from 0 to 65535, not {port!r}")
    database = Path(os.environ.get("DATA_DIR") or "data") / "arty.db"

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        db.upgrade(database)
    except db.NewerDatabaseError as error:
        sys.exit(f"arty: {error}")
    waitress.serve(create_app(database), host=host, port=int(port))
