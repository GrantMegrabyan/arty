import http.client
import json
import os
import re
import sqlite3
import subprocess
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest
from test_serve import ARTY, data, environment, port

from arty import access, db

__all__ = ["data", "port"]

type Run = Callable[..., subprocess.CompletedProcess[str]]


@pytest.fixture
def arty(data: Path) -> Run:
    def run(*arguments: str, folder: Path = data) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [ARTY, *arguments],
            env=environment(folder),
            capture_output=True,
            text=True,
            timeout=30,
        )

    return run


@pytest.fixture
def database(data: Path) -> Path:
    db.upgrade(data / "arty.db")
    return data / "arty.db"


def made(result: subprocess.CompletedProcess[str]) -> str:
    assert result.returncode == 0, result.stderr
    assert re.fullmatch(r"arty_[\w-]{43}\n", result.stdout)
    token = result.stdout.strip()
    assert token not in result.stderr
    return token


def listed(result: subprocess.CompletedProcess[str]) -> list[list[str]]:
    assert (result.returncode, result.stderr) == (0, "")
    heading, *rows = result.stdout.splitlines()
    assert re.split(" {2,}", heading) == ["ID", "MADE", "LAST USED", "AGENT"]
    return [re.split(" {2,}", row, maxsplit=3) for row in rows]


def me(port: int, token: str, method: str = "GET", path: str = "me") -> tuple[int, object]:
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    body = json.dumps({"agent": "another"}) if method == "POST" else None
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10)) as connection:
        connection.request(method, f"/api/v1/{path}", body, headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read())


def test_tokens_beside_a_running_server(port: int, data: Path, arty: Run) -> None:
    result = arty("token", "a builder")
    token = made(result)
    assert result.stderr == "Made token 1 for a builder.\n"
    [[number, at, used, agent]] = listed(arty("tokens"))
    assert (number, used, agent) == ("1", "never", "a builder")
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", at)

    assert me(port, token) == (200, {"kind": "agent", "name": "a builder"})
    [[_, _, used, _]] = listed(arty("tokens"))
    assert used >= at and used != "never"
    assert me(port, token, "POST", "tokens")[0] == 403

    other = made(arty("token", "helper"))
    result = arty("revoke", "1")
    assert (result.returncode, result.stdout) == (0, "Revoked token 1 of a builder.\n")
    assert me(port, token)[0] == 401
    assert me(port, other)[0] == 200
    listing = arty("tokens")
    assert [(row[0], row[3]) for row in listed(listing)] == [("2", "helper")]
    with closing(db.connect(data / "arty.db")) as connection:
        hashes = [row[0] for row in connection.execute("SELECT hash FROM tokens ORDER BY id")]
    assert hashes == [access.digest(token), access.digest(other)]
    for secret in (token, other, *hashes):
        assert secret not in listing.stdout


def test_an_agent_that_already_has_a_token(port: int, arty: Run) -> None:
    first = made(arty("token", "builder"))
    result = arty("token", "builder")
    second = made(result)
    assert "Tokens made for builder before that still work: 1." in result.stderr
    assert first not in result.stderr
    assert me(port, first) == me(port, second) == (200, {"kind": "agent", "name": "builder"})
    assert arty("revoke", "1").returncode == 0
    assert (me(port, first)[0], me(port, second)[0]) == (401, 200)


@pytest.mark.parametrize("name", ["", " ", " builder", "x" * 101, "a\nb", "a\u202eb", "\udcff"])
def test_a_bad_name(database: Path, arty: Run, name: str) -> None:
    result = arty("token", name)
    assert (result.returncode, result.stdout) == (1, "")
    assert "the agent's name must be 1 to 100 printable characters" in result.stderr
    with closing(db.connect(database)) as connection:
        assert connection.execute("SELECT * FROM agents").fetchall() == []


@pytest.mark.parametrize("command", [("token", "builder"), ("tokens",), ("revoke", "1")])
def test_a_missing_or_damaged_database(tmp_path: Path, arty: Run, command: tuple[str, ...]) -> None:
    missing, empty, damaged = (tmp_path / name for name in ("missing", "empty", "damaged"))
    empty.mkdir()
    damaged.mkdir()
    (damaged / "arty.db").write_bytes(b"not a database" * 1000)
    for folder, message in (
        (missing, "there is no database at"),
        (empty, "there is no database at"),
        (damaged, "cannot be used"),
    ):
        result = arty(*command, folder=folder)
        assert (result.returncode, result.stdout) == (1, "")
        assert message in result.stderr
        assert str(folder / "arty.db") in result.stderr
        assert "Traceback" not in result.stderr
    assert not missing.exists()
    assert list(empty.iterdir()) == []


@pytest.mark.parametrize("token_id", ["1", "3", "builder", "", "\u0662", "9" * 30])
def test_revoking_what_is_not_a_working_token(database: Path, arty: Run, token_id: str) -> None:
    for _ in range(2):
        made(arty("token", "builder"))
    arty("revoke", "1")
    with closing(db.connect(database)) as connection:
        before = connection.execute("SELECT * FROM tokens").fetchall()
        result = arty("revoke", token_id)
        assert (result.returncode, result.stdout) == (1, "")
        assert "no working token has this ID" in result.stderr
        assert connection.execute("SELECT * FROM tokens").fetchall() == before


def test_a_locked_database_gives_no_token(database: Path, arty: Run) -> None:
    with closing(sqlite3.connect(database, isolation_level=None)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        result = arty("token", "builder")
        assert (result.returncode, result.stdout) == (1, "")
        assert "database is locked" in result.stderr
        assert connection.execute("SELECT * FROM tokens").fetchall() == []


@pytest.mark.skipif(not os.path.exists("/dev/full"), reason="needs /dev/full")
def test_a_token_that_cannot_be_written_is_a_failure(database: Path, data: Path) -> None:
    with open("/dev/full", "w") as full:
        result = subprocess.run(
            [ARTY, "token", "builder"],
            env=environment(data),
            stdout=full,
            stderr=subprocess.PIPE,
            text=True,
            timeout=30,
        )
    assert result.returncode != 0
    assert "arty_" not in result.stderr
