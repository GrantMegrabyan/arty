import shutil
import sqlite3
import stat
import subprocess
import sys
import threading
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

import pytest
from conftest import Api, Client

from arty import cli, db

type Run = Callable[..., None]


@pytest.fixture
def run(client: Client, monkeypatch: pytest.MonkeyPatch) -> Run:
    def run(*arguments: object) -> None:
        monkeypatch.setenv("DATA_DIR", str(client.path.parent))
        monkeypatch.setattr("sys.argv", ["arty", *map(str, arguments)])
        cli.main()

    return run


@pytest.fixture
def saved(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("backups") / "saved.db"


def names(path: Path) -> list[str]:
    return sorted(entry.name for entry in path.iterdir())


def ids(path: Path) -> list[str]:
    with closing(db.connect(path)) as connection:
        return [doc_id for (doc_id,) in connection.execute("SELECT id FROM docs ORDER BY id")]


def test_backup_and_restore(
    client: Client,
    run: Run,
    saved: Path,
    agent: Api,
    owner: Api,
    capsys: pytest.CaptureFixture[str],
) -> None:
    agent.publish("a")
    run("backup", saved)
    after = owner("GET", "/events")[1]["next"]
    agent.publish("b")
    before = client.everything()

    run("restore", saved)

    assert ids(client.path) == ["a"]
    kept = client.path.with_name("arty.db.before-restore-1")
    assert names(client.path.parent) == ["arty.db", kept.name]
    assert names(saved.parent) == ["saved.db"]
    assert Client(kept).everything() == before
    assert "revoked a token since, do it again" in capsys.readouterr().out
    for path in (client.path, kept, saved):
        assert stat.S_IMODE(path.stat().st_mode) & 0o077 == 0

    status, body = owner("GET", f"/events?after={after}")
    assert (status, body["error"]["code"]) == (410, "gone")
    agent.publish("c")
    assert owner("GET", f"/events?after={after}")[0] == 410
    found = owner("GET", "/events")[1]
    assert [event["doc"]["id"] for event in found["events"]] == ["a", "c"]
    run("restore", saved)
    assert owner("GET", f"/events?after={found['next']}")[0] == 410


def test_every_restore_keeps_what_it_replaces(
    client: Client, run: Run, saved: Path, agent: Api
) -> None:
    run("backup", saved)
    agent.publish("a")
    run("restore", saved)
    agent.publish("b")
    run("restore", saved)
    assert ids(client.path) == []
    assert ids(client.path.with_name("arty.db.before-restore-1")) == ["a"]
    assert ids(client.path.with_name("arty.db.before-restore-2")) == ["b"]


def test_a_backup_replaces_an_older_one(run: Run, saved: Path, agent: Api) -> None:
    run("backup", saved)
    agent.publish("a")
    run("backup", saved)
    assert ids(saved) == ["a"]


def test_backup_during_writes(client: Client, run: Run, saved: Path, agent: Api) -> None:
    published: list[int] = []
    writer = threading.Thread(
        target=lambda: published.extend(agent.publish(f"doc-{n}")[0] for n in range(60))
    )
    writer.start()
    counts = []
    while writer.is_alive():
        run("backup", saved)
        with closing(db.connect(saved)) as connection:
            [docs], [events] = connection.execute(
                "SELECT count(*) FROM docs UNION ALL SELECT count(*) FROM events"
            )
        assert docs == events
        counts.append(docs)
    writer.join()
    assert published == [201] * 60
    assert counts == sorted(counts)


@pytest.mark.parametrize("cut_off", [False, True])
@pytest.mark.parametrize("suffix", ["", "-journal", "-wal", "-shm"])
def test_the_database_is_no_place_for_its_backup(
    client: Client, run: Run, saved: Path, agent: Api, suffix: str, cut_off: bool
) -> None:
    agent.publish("a", "Text " * 10_000)
    if cut_off:
        cut_off_a_write(client.path)
    folder = client.path.parent
    alias, link = saved.with_name("alias"), saved.with_name("link")
    alias.symlink_to(folder)
    link.symlink_to(folder / f"arty.db{suffix}")
    before = {file.name: (file.stat().st_ino, file.read_bytes()) for file in folder.iterdir()}
    for target in (folder / f"arty.db{suffix}", alias / f"arty.db{suffix}", link):
        with pytest.raises(SystemExit, match="a file of the database itself"):
            run("backup", target)
    after = {file.name: (file.stat().st_ino, file.read_bytes()) for file in folder.iterdir()}
    assert after == before


def test_a_linked_database_is_no_place_for_its_backup_either(
    client: Client, run: Run, saved: Path
) -> None:
    real = saved.with_name("real.db")
    client.path.replace(real)
    client.path.symlink_to(real)
    for target in (real, real.with_name("real.db-journal")):
        with pytest.raises(SystemExit, match="a file of the database itself"):
            run("backup", target)
    run("backup", saved)
    assert ids(saved) == []


def test_backup_without_a_database(client: Client, run: Run, saved: Path) -> None:
    saved.write_text("older")
    client.path.unlink()
    with pytest.raises(SystemExit, match="no backup"):
        run("backup", saved)
    assert names(client.path.parent) == []
    assert saved.read_text() == "older"
    assert names(saved.parent) == ["saved.db"]


def damage(path: Path) -> None:
    with closing(db.connect(path)) as connection:
        [(root,)] = connection.execute("SELECT rootpage FROM sqlite_master WHERE name = 'docs'")
        [(size,)] = connection.execute("PRAGMA page_size")
    with path.open("r+b") as file:
        file.seek((root - 1) * size)
        file.write(b"\xff" * size)


def test_a_damaged_database_does_not_replace_a_good_backup(
    client: Client, run: Run, saved: Path
) -> None:
    run("backup", saved)
    before = saved.read_bytes()
    damage(client.path)
    with pytest.raises(SystemExit, match="damaged"):
        run("backup", saved)
    assert saved.read_bytes() == before
    assert names(saved.parent) == ["saved.db"]


def other_program(path: Path) -> None:
    path.unlink()
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE notes (body TEXT)")
        connection.execute("PRAGMA user_version = 3")


def only_an_epoch(path: Path) -> None:
    path.unlink()
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE meta (id INTEGER PRIMARY KEY, epoch TEXT)")
        connection.execute("INSERT INTO meta VALUES (1, '0123456789abcdef')")
        connection.commit()
        connection.execute(f"PRAGMA user_version = {len(db.MIGRATIONS)}")


def fixed_epoch(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection:
        connection.execute(
            "CREATE TRIGGER fixed BEFORE UPDATE ON meta BEGIN SELECT RAISE(IGNORE); END"
        )


def broken_reference(path: Path) -> None:
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        connection.execute("INSERT INTO sessions VALUES ('x', 9, 'T', 'T')")


def cut_short(path: Path) -> None:
    path.write_bytes(path.read_bytes()[:20_000])


@pytest.mark.parametrize(
    ("spoil", "message"),
    [
        (lambda path: path.unlink(), "unable to open"),
        (lambda path: path.write_bytes(b""), "not a database of arty"),
        (lambda path: path.write_bytes(b"not a database" * 1000), "not a database"),
        (other_program, "not a database of arty"),
        (only_an_epoch, "not a database of arty"),
        (fixed_epoch, "not a database of arty"),
        (cut_short, "damaged|malformed"),
        (damage, "damaged"),
        (broken_reference, "damaged"),
        (lambda path: db.upgrade(path, (*db.MIGRATIONS, ())), "Run a newer version"),
    ],
)
def test_a_bad_backup_changes_nothing(
    client: Client, run: Run, saved: Path, spoil: Callable[[Path], object], message: str
) -> None:
    run("backup", saved)
    spoil(saved)
    before = client.path.read_bytes()
    with pytest.raises(SystemExit, match=message) as stopped:
        run("restore", saved)
    assert "was not replaced" in str(stopped.value)
    assert client.path.read_bytes() == before
    assert names(client.path.parent) == ["arty.db"]


def test_other_files_are_left_alone(client: Client, run: Run, saved: Path, agent: Api) -> None:
    agent.publish("a")
    beside = saved.with_name("saved.db.unfinished")
    beside.write_text("another")
    run("backup", saved)
    assert beside.read_text() == "another"
    source = client.path.with_name("arty.db.unfinished")
    saved.replace(source)
    client.path.unlink()
    run("restore", source)
    assert ids(client.path) == ids(source) == ["a"]


def test_backups_to_one_file_at_the_same_time(client: Client, saved: Path, agent: Api) -> None:
    agent.publish("a", "Text " * 100_000)
    failed: list[BaseException] = []

    def save() -> None:
        try:
            for _ in range(5):
                db.backup(client.path, saved)
        except BaseException as error:
            failed.append(error)

    savers = [threading.Thread(target=save) for _ in range(4)]
    for saver in savers:
        saver.start()
    for saver in savers:
        saver.join()
    assert failed == []
    assert ids(saved) == ["a"]
    assert names(saved.parent) == ["saved.db"]


@pytest.mark.parametrize("start", range(1, len(db.MIGRATIONS)))
def test_a_backup_from_an_older_schema(client: Client, run: Run, saved: Path, start: int) -> None:
    db.upgrade(saved, db.MIGRATIONS[:start])
    run("restore", saved)
    db.upgrade(client.path)
    assert client.rows("PRAGMA user_version") == [(len(db.MIGRATIONS),)]


@pytest.mark.parametrize("content", [None, b"not a database" * 1000])
def test_restore_when_the_database_is_lost(
    client: Client, run: Run, saved: Path, agent: Api, content: bytes | None
) -> None:
    agent.publish("a")
    run("backup", saved)
    journal = client.path.with_name("arty.db-journal")
    if content is None:
        client.path.unlink()
    else:
        client.path.write_bytes(content)
        journal.write_bytes(b"left over")
    run("restore", saved)
    assert ids(client.path) == ["a"]
    if content is None:
        assert names(client.path.parent) == ["arty.db"]
    else:
        kept = client.path.with_name("arty.db.before-restore-1")
        assert kept.read_bytes() == content
        assert not journal.exists()


def cut_off_a_write(path: Path) -> None:
    code = (
        "import os, sqlite3, sys\n"
        "db = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
        "db.execute('PRAGMA cache_size = 1')\n"
        "db.execute('BEGIN IMMEDIATE')\n"
        "db.execute('UPDATE versions SET markdown = upper(markdown)')\n"
        "db.execute('DELETE FROM events')\n"
        "os._exit(0)\n"
    )
    subprocess.run([sys.executable, "-c", code, str(path)], check=True)


def test_a_backup_is_not_put_beside_an_old_journal(
    client: Client, run: Run, saved: Path, agent: Api
) -> None:
    agent.publish("a", "Text " * 10_000)
    run("backup", saved)
    cut_off_a_write(saved)
    before = {file.name: file.read_bytes() for file in saved.parent.iterdir()}
    assert set(before) == {"saved.db", "saved.db-journal"}
    with pytest.raises(SystemExit, match="saved.db-journal belongs to an earlier"):
        run("backup", saved)
    assert {file.name: file.read_bytes() for file in saved.parent.iterdir()} == before


@pytest.mark.parametrize("lost", [False, True])
def test_restore_after_a_write_was_cut_off(
    client: Client, run: Run, saved: Path, agent: Api, lost: bool
) -> None:
    agent.publish("a", "Text " * 10_000)
    run("backup", saved)
    agent.publish("b")
    cut_off_a_write(client.path)
    assert client.path.with_name("arty.db-journal").exists()
    kept = client.path.with_name("arty.db.before-restore-1")
    if lost:
        client.path.replace(kept.with_name("aside"))

    run("restore", saved)

    assert ids(client.path) == ["a"]
    if lost:
        assert names(client.path.parent) == ["arty.db", f"{kept.name}-journal", "aside"]
        kept.with_name("aside").replace(kept)
    assert ids(kept) == ["a", "b"]
    assert names(client.path.parent) == ["arty.db", kept.name]
    for path in (client.path, kept):
        with closing(db.connect(path)) as connection:
            db.check(connection, path)
            assert connection.execute("SELECT markdown FROM versions").fetchone()[0][0] == "T"


def test_a_failed_copy_of_the_current_database_stops_the_restore(
    client: Client, run: Run, saved: Path, agent: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*files: object) -> None:
        raise OSError("disk full")

    run("backup", saved)
    agent.publish("a")
    monkeypatch.setattr(shutil, "copyfileobj", fail)
    with pytest.raises(SystemExit, match="disk full"):
        run("restore", saved)
    assert ids(client.path) == ["a"]
