import re
import sqlite3
import subprocess
import sys
import tomllib
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import pytest
from conftest import PASSWORD, Api, Client, set_owner
from test_html import get

from arty import access, db
from arty.access import Who
from arty.app import API, ROUTES

ROOT = Path(__file__).parent.parent
RELEASED = sorted((ROOT / "tests" / "released").glob("*.sql"))
WITHOUT_PAGE = ("0.1.0-5", "0.7.0-6")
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
    numbers = {int(file.stem.rpartition("-")[2]) for file in RELEASED}
    assert len(db.MIGRATIONS) in numbers or "## Unreleased" in read("CHANGELOG.md")


@pytest.mark.parametrize("released", RELEASED, ids=lambda file: file.stem)
def test_a_released_database_opens_with_what_it_holds(
    released: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listed = open_released(released.read_text(), tmp_path, monkeypatch)
    # The first databases of these schemas were made without a page.
    assert ("settings-page" in listed) == (released.stem not in WITHOUT_PAGE)


def test_the_next_released_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    made = subprocess.run(
        [sys.executable, "tests/release_data.py"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    assert f"PRAGMA user_version={len(db.MIGRATIONS)};" in made
    listed = open_released(made, tmp_path, monkeypatch)
    assert {"settings-page", "before-after", "report", "birds"} <= set(listed)
    assert "'#settings'" in made and "0.25,0.5" in made


def open_released(sql: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Upgrades the database, checks what is in it and returns the ids of its documents."""
    monkeypatch.setattr(access, "SECONDS_PER_PASSWORD", 0.0)
    monkeypatch.setattr(access, "SCRYPT_COST", (2, 8, 1))
    path, fresh = tmp_path / "arty.db", tmp_path / "fresh.db"
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(sql)
        connection.row_factory = sqlite3.Row
        before = {
            table: [dict(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY seq")]
            for table in ("threads", "comments")
        }
    db.upgrade(path)
    with closing(db.connect(path)) as connection:
        connection.row_factory = sqlite3.Row
        for table, rows in before.items():
            after = [dict(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY seq")]
            assert rows and [{name: row[name] for name in rows[0]} for row in after] == rows
            added = set(after[0]) - set(rows[0])
            assert all(row[name] is None for row in after for name in added)
    db.upgrade(fresh)
    with closing(db.connect(path)) as old, closing(db.connect(fresh)) as new:
        assert db.schema(old) == db.schema(new)
        db.check(old, path)
    set_owner(path, PASSWORD)
    client = Client(path)
    owner = Api(client, cookie=client.sign_in())

    listed = {doc["id"]: (doc["version"], doc["open"]) for doc in owner("GET", "/docs")[1]["docs"]}
    assert listed.pop("cache-design") == (2, 4)
    for doc_id, stored, counted in client.rows(
        "SELECT id, length(CAST(search AS BLOB)), search_bytes FROM docs"
    ):
        assert counted == (stored if doc_id in ("settings-page", "before-after") else 0)
    spots = client.rows("SELECT 1 FROM threads WHERE file IS NOT NULL") != []
    selected = listed.pop("birds", None)
    assert selected in (None, (2, 2))
    if listed:
        assert listed.pop("settings-page") == (2, 1 + spots)
        read_page(client, owner)
    if listed:
        assert listed == {"before-after": (1, 2 * spots), "report": (1, 0)}
        read_pictures(owner)
    if spots:
        read_spots(owner)
    if selected:
        read_selections(owner)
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
    events = owner("GET", "/events")[1]["events"]
    kinds = [event["type"] for event in events if event["doc"]["id"] == "cache-design"]
    assert sorted(kinds) == sorted(["published"] * 2 + ["comment"] * 6 + ["resolved"])
    return [doc["id"] for doc in owner("GET", "/docs")[1]["docs"]]


def read_page(client: Client, owner: Api) -> None:
    for version, text in ((1, b"One"), (2, b"Two")):
        address = f"/docs/settings-page?version={version}"
        doc = owner("GET", address)[1]
        assert (doc["kind"], doc["title"], doc["version"]) == ("page", "Settings page", version)
        for name, file in doc["files"].items():
            source = owner("GET", f"{address}&format=raw&file={name}")[1]
            assert sha256(source).hexdigest() == file["sha256"]
        status, shown, _ = get(client, doc["page_url"])
        assert status == 200 and shown.endswith(b"<h1>Settings</h1><p>" + text)
        thread = doc["threads"][0]
        assert [comment["body"] for comment in thread["comments"]] == ["Larger, please."]
        assert thread["written_on"]["version"] == 1


def read_spots(owner: Api) -> None:
    found = [
        (*thread["written_on"].values(), thread["now"]["state"])
        for doc_id in ("settings-page", "before-after")
        for thread in owner("GET", f"/docs/{doc_id}")[1]["threads"]
    ]
    assert found == [
        (1, None, None, None, None, None, None, None, "document"),
        (1, None, None, "index.html", "#settings", None, None, None, "changed"),
        (1, None, None, "before.gif", None, 0.25, 0.5, None, "same"),
        (1, None, None, "after.svg", None, None, None, None, "same"),
    ]


def read_selections(owner: Api) -> None:
    kept, changed = owner("GET", "/docs/birds")[1]["threads"]
    assert kept["written_on"]["selection"]["quote"] == "before sunrise"
    start, end = {"line": 3, "offset": 16}, {"line": 3, "offset": 30}
    assert kept["now"]["selection"] == {"state": "same", "start": start, "end": end}
    assert changed["written_on"]["selection"]["quote"] == "ten minutes"
    assert changed["now"]["selection"] == {"state": "changed", "start": None, "end": None}


def read_pictures(owner: Api) -> None:
    for doc_id, kind in (("before-after", "pictures"), ("report", "markdown")):
        doc = owner("GET", f"/docs/{doc_id}?html=1")[1]
        assert (doc["kind"], list(doc["files"])) == (kind, ["before.gif", "after.svg"])
        for name, file in doc["files"].items():
            source = owner("GET", f"/docs/{doc_id}?format=raw&file={name}")[1]
            assert sha256(source).hexdigest() == file["sha256"]
        assert ('src="/picture/report/1/' in doc["html"]) == (doc_id == "report")


def test_the_sample_unit_starts_arty() -> None:
    unit = read("docs/arty.service")
    [command] = re.findall(r"^ExecStart=%h/\.local/bin/(.+)$", unit, re.MULTILINE)
    assert command == "arty serve"
    [data] = re.findall(r"^Environment=DATA_DIR=%h/(.+)$", unit, re.MULTILINE)
    assert f"export DATA_DIR=~/{data}\n" in read("README.md")
