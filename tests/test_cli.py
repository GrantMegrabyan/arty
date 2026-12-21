import stat
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest

from arty import access, cli, db

PASSWORD = "an example password"

type Owner = Callable[..., None]


@pytest.fixture
def owner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Owner:
    def run(name: str, *passwords: str) -> None:
        typed = iter(passwords)
        monkeypatch.setattr("builtins.input", lambda prompt: name)
        monkeypatch.setattr("getpass.getpass", lambda prompt: next(typed))
        monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
        monkeypatch.setattr("sys.argv", ["arty", "owner"])
        cli.main()

    return run


def people(tmp_path: Path) -> list[tuple[str, str]]:
    with closing(db.connect(tmp_path / "data" / "arty.db")) as connection:
        return connection.execute("SELECT name, password_hash FROM people").fetchall()


def test_owner(tmp_path: Path, owner: Owner, capsys: pytest.CaptureFixture[str]) -> None:
    owner("Sam", PASSWORD, PASSWORD)
    owner(" Alex ", PASSWORD + "2", PASSWORD + "2")
    [(name, password_hash)] = people(tmp_path)
    assert name == "Alex"
    assert access.password_matches(PASSWORD + "2", password_hash)
    assert PASSWORD not in "".join(capsys.readouterr())


def test_only_the_user_who_runs_arty_can_read_its_files(tmp_path: Path, owner: Owner) -> None:
    owner("Sam", PASSWORD, PASSWORD)
    for path in (tmp_path / "data", tmp_path / "data" / "arty.db"):
        assert stat.S_IMODE(path.stat().st_mode) & 0o077 == 0


@pytest.mark.parametrize(
    ("name", "passwords", "message"),
    [
        ("", (PASSWORD, PASSWORD), "the name must be"),
        ("a\tb", (PASSWORD, PASSWORD), "the name must be"),
        ("Sam", ("elevenchars", "elevenchars"), "12 characters or more"),
        ("Sam", ("e\u0301" * 6, "e\u0301" * 6), "12 characters or more"),
        ("Sam", ("\ufdfa" * 2, "\ufdfa" * 2), "12 characters or more"),
        ("Sam", (PASSWORD, PASSWORD + "2"), "the passwords differ"),
    ],
)
def test_owner_refuses(
    tmp_path: Path, owner: Owner, name: str, passwords: tuple[str, ...], message: str
) -> None:
    with pytest.raises(SystemExit, match=message):
        owner(name, *passwords)
    assert people(tmp_path) == []


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://docs.example.com", "https://docs.example.com"),
        ("https://Docs.Example.com:443/", "https://docs.example.com"),
        ("https://docs.example.com:8443", "https://docs.example.com:8443"),
        ("http://localhost:8080", "http://localhost:8080"),
        ("http://localhost:80", "http://localhost"),
        ("https://localhost", "https://localhost"),
    ],
)
def test_base_url(url: str, expected: str) -> None:
    assert cli.origin(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        "",
        "docs.example.com",
        "http://docs.example.com",
        "http://localhost.example.com",
        "http://localhost@example.com",
        "https://sam@docs.example.com",
        "https://docs.example.com/arty",
        "https://docs.example.com?x",
        "https://docs.example.com:0",
        "https://docs.example.com:65536",
        "https://docs.example.com\n",
        " https://docs.example.com",
        "https://",
        "null",
        "ftp://localhost",
    ],
)
def test_bad_base_url(url: str) -> None:
    assert cli.origin(url) is None
