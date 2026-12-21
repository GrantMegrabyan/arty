import re
import sqlite3
import subprocess
import tomllib
from contextlib import closing
from pathlib import Path

import pytest
from conftest import PASSWORD, Api, Client, set_owner

from arty import access, db
from arty.access import Who
from arty.app import API, ROUTES

ROOT = Path(__file__).parent.parent
RELEASED = sorted((ROOT / "tests" / "released").glob("*.sql"))
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]


def read(name: str) -> str:
    return (ROOT / name).read_text()


def test_every_file_names_the_same_version() -> None:
    assert f"image: ghcr.io/grantmegrabyan/arty:{VERSION}\n" in read("compose.yml")
    assert f"git+https://github.com/GrantMegrabyan/arty@v{VERSION}\n" in read("README.md")
    assert f"/arty/v{VERSION}/docs/arty.service" in read("README.md")
    [first, *_] = re.findall(r"^## (\S+)$", read("CHANGELOG.md"), re.MULTILINE)
    assert first in ("Unreleased", VERSION)


def test_the_release_takes_its_notes_from_the_changelog(tmp_path: Path) -> None:
    found = re.search(r"awk (?:.|\n)*?CHANGELOG\.md", read(".github/workflows/release.yml"))
    assert found
    (tmp_path / "CHANGELOG.md").write_text(
        "# Changelog\n\n## Unreleased\n\nsoon\n\n## 0.10.0\n\nten\n\n## 0.1.0\n\n- first\n- last\n"
    )
    notes = [
        subprocess.run(
            ["sh", "-c", f"version={version}; {found[0]}"],
            cwd=tmp_path,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.split()
        for version in ("0.1.0", "0.10.0", "0.2.0")
    ]
    assert notes == [["-", "first", "-", "last"], ["ten"], []]


def test_actions_and_images_are_pinned() -> None:
    for file in (ROOT / ".github" / "workflows").glob("*.yml"):
        for used in re.findall(r"uses: (\S+)", file.read_text()):
            assert used.startswith("./") or re.search("@[0-9a-f]{40}$", used), used
    named = re.findall(r"^FROM (\S+)", read("Dockerfile"), re.MULTILINE)
    assert [image for image in named if "@sha256:" not in image and image != "base"] == []


def test_the_api_page_has_every_route() -> None:
    rows = re.findall(r"^\| `(\w+) ([^?`]+)[^`]*` \| (\w+) \|", read("docs/api.md"), re.MULTILINE)
    names = {Who.ANYONE: "Anyone", Who.BOTH: "Both", Who.OWNER: "Owner"}
    assert rows == [(route.method, route.path, names[route.who]) for route in ROUTES]
    for method, path in re.findall(r"^\| `(\w+) ([^?`]+)", read("docs/agents.md"), re.MULTILINE):
        assert any(route.match(method, API + path) for route in ROUTES)


def test_every_schema_so_far_has_a_released_database() -> None:
    numbers = {int(file.stem.partition("-")[2]) for file in RELEASED}
    assert len(db.MIGRATIONS) in numbers or "## Unreleased" in read("CHANGELOG.md")


@pytest.mark.parametrize("released", RELEASED, ids=lambda file: file.stem)
def test_a_released_database_opens_with_its_threads(
    released: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(access, "SECONDS_PER_PASSWORD", 0.0)
    monkeypatch.setattr(access, "SCRYPT_COST", (2, 8, 1))
    path, fresh = tmp_path / "arty.db", tmp_path / "fresh.db"
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(released.read_text())
    db.upgrade(path)
    db.upgrade(fresh)
    with closing(db.connect(path)) as old, closing(db.connect(fresh)) as new:
        assert db.schema(old) == db.schema(new)
        db.check(old, path)
    set_owner(path, PASSWORD)
    client = Client(path)
    owner = Api(client, cookie=client.sign_in())

    [doc] = owner("GET", "/docs")[1]["docs"]
    assert (doc["id"], doc["version"], doc["open"]) == ("cache-design", 2, 4)
    threads = owner("GET", "/docs/cache-design")[1]["threads"]
    assert [
        (thread["now"]["state"], thread["resolved"], [c["body"] for c in thread["comments"]])
        for thread in threads
    ] == [
        ("same", False, ["Good."]),
        ("changed", False, ["Why an hour?", "It is a day now."]),
        ("removed", False, ["Which one?"]),
        ("document", False, ["Thank you."]),
        ("same", True, ["Done."]),
    ]
    kinds = [event["type"] for event in owner("GET", "/events")[1]["events"]]
    assert sorted(kinds) == sorted(["published"] * 2 + ["comment"] * 6 + ["resolved"])


def test_the_sample_unit_starts_arty() -> None:
    unit = read("docs/arty.service")
    [command] = re.findall(r"^ExecStart=%h/\.local/bin/(.+)$", unit, re.MULTILINE)
    assert command == "arty serve"
    [data] = re.findall(r"^Environment=DATA_DIR=%h/(.+)$", unit, re.MULTILINE)
    assert f"export DATA_DIR=~/{data}\n" in read("README.md")
