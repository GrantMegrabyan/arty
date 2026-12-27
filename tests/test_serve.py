import http.client
import json
import os
import re
import shutil
import signal
import subprocess
import sys
from collections.abc import Iterator
from contextlib import ExitStack, closing
from pathlib import Path

import pytest

from arty import access, db, docs

ARTY = Path(sys.executable).with_name("arty")


def environment(data: Path, port: str = "0") -> dict[str, str]:
    return {
        **os.environ,
        "BASE_URL": "http://localhost:8080",
        "DATA_DIR": str(data),
        "HOST": "127.0.0.1",
        "PORT": port,
    }


@pytest.fixture
def data(tmp_path: Path) -> Path:
    return tmp_path / "a folder?#%"


@pytest.fixture
def port(data: Path) -> Iterator[int]:
    with subprocess.Popen(
        [ARTY, "serve"], env=environment(data), stderr=subprocess.PIPE, text=True
    ) as server:
        try:
            assert server.stderr is not None
            line = server.stderr.readline()
            serving = re.search(r"Serving on http://127\.0\.0\.1:(\d+)", line)
            assert serving, line
            yield int(serving[1])
        finally:
            server.terminate()


def request(port: int, method: str, path: str) -> tuple[int, str | None, bytes]:
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10)) as connection:
        connection.request(method, path)
        response = connection.getresponse()
        return response.status, response.getheader("Content-Type"), response.read()


def refused(data: Path, port: str = "0", **settings: str) -> str:
    result = subprocess.run(
        [ARTY, "serve"],
        env={**environment(data, port), **settings},
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 1
    return result.stderr


def test_health(port: int) -> None:
    assert request(port, "GET", "/health") == (200, "application/json", b'{"ok":true}')


def test_the_stop_signal_ends_the_server(data: Path) -> None:
    with subprocess.Popen(
        [ARTY, "serve"], env=environment(data), stderr=subprocess.PIPE, text=True
    ) as server:
        assert server.stderr is not None
        assert "Serving on" in server.stderr.readline()
        server.send_signal(signal.SIGTERM)
        assert server.wait(timeout=10) == 0
        assert "Traceback" not in server.stderr.read()


def test_health_fails_without_the_database(port: int, data: Path) -> None:
    shutil.rmtree(data)
    status, _, body = request(port, "GET", "/health")
    assert status == 503
    assert b'"code":"unavailable"' in body
    assert not data.exists()


def test_restore_is_refused_while_the_server_runs(port: int, data: Path, tmp_path: Path) -> None:
    saved, before = tmp_path / "saved.db", (data / "arty.db").read_bytes()
    results = [
        subprocess.run(
            [ARTY, command, saved],
            env=environment(data),
            capture_output=True,
            text=True,
            timeout=30,
        )
        for command in ("backup", "restore")
    ]
    assert [result.returncode for result in results] == [0, 1]
    assert "the server or arty owner is using" in results[1].stderr
    assert (data / "arty.db").read_bytes() == before
    assert request(port, "GET", "/health")[0] == 200


def test_health_fails_on_a_damaged_database(port: int, data: Path) -> None:
    (data / "arty.db").write_bytes(b"not a database" * 1000)
    assert request(port, "GET", "/health")[0] == 503


@pytest.mark.parametrize(("method", "path"), [("GET", "/missing"), ("POST", "/health")])
def test_anything_else_is_not_found(port: int, method: str, path: str) -> None:
    status, _, body = request(port, method, path)
    assert status == 404
    assert b'"code":"not_found"' in body


def test_newer_database_is_refused(tmp_path: Path) -> None:
    db.upgrade(tmp_path / "arty.db", (*db.MIGRATIONS, ()))
    message = refused(tmp_path)
    assert "Run a newer version" in message
    assert "Traceback" not in message


@pytest.mark.parametrize("port", ["http", "-1", "65536"])
def test_bad_port_is_refused(tmp_path: Path, port: str) -> None:
    assert "PORT must be a number" in refused(tmp_path, port)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("url", ["", "http://sam:example@docs.example.com"])
def test_bad_base_url_is_refused(tmp_path: Path, url: str) -> None:
    message = refused(tmp_path, BASE_URL=url)
    assert "BASE_URL must be the address in the browser" in message
    assert "sam" not in message
    assert list(tmp_path.iterdir()) == []


def test_waiting_sign_ins_leave_room_for_others(port: int, data: Path) -> None:
    with closing(db.connect(data / "arty.db")) as connection:
        access.set_owner(connection, "Sam", "an example password")
    headers = {"Origin": "http://localhost:8080", "Content-Type": "application/json"}
    with ExitStack() as guesses:
        for _ in range(20):
            guess = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
            guesses.callback(guess.close)
            guess.request("POST", "/api/v1/session", '{"password":"wrong"}', headers)
        with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as connection:
            connection.request("GET", "/health")
            assert connection.getresponse().status == 200


def test_the_largest_document(port: int, data: Path) -> None:
    with closing(db.connect(data / "arty.db")) as connection:
        token = access.make_token(connection, "builder")["token"]
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    markdown = "\x01" * docs.MAX_MARKDOWN
    body = json.dumps({"title": "Large", "markdown": markdown, "base": 0})
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=30)) as connection:
        connection.request("PUT", "/api/v1/docs/large", body, headers)
        response = connection.getresponse()
        assert (response.status, json.loads(response.read())["version"]) == (201, 1)
        connection.request("GET", "/api/v1/docs/large?version=1", headers=headers)
        assert json.loads(connection.getresponse().read())["markdown"] == markdown


@pytest.mark.parametrize(
    ("path", "media"),
    [
        ("/", "text/html"),
        ("/settings", "text/html"),
        ("/d/river", "text/html"),
        ("/site/app.js", "text/javascript"),
        ("/site/reader.js", "text/javascript"),
        ("/site/page.js", "text/javascript"),
        ("/site/style.css", "text/css"),
        ("/api/v1/me", "application/json"),
    ],
)
def test_security_headers(port: int, path: str, media: str) -> None:
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10)) as connection:
        connection.request("GET", path)
        response = connection.getresponse()
        assert response.status == (401 if path == "/api/v1/me" else 200)
        assert response.headers.get_content_type() == media
        assert response.headers["Content-Security-Policy"] == (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "font-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; "
            "frame-ancestors 'none'; frame-src http://localhost:8080/page/"
        )
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Referrer-Policy"] == "same-origin"
        assert response.headers["Cache-Control"] == "no-store"
        assert int(response.headers["Content-Length"]) == len(response.read()) > 0


def test_only_named_pages_and_assets(port: int) -> None:
    for path in (
        "/site/../app.py",
        "/site/index.html",
        "/site/storage.js",
        "/d/",
        "/d/a/b",
        "/d/-bad",
        "/app.py",
    ):
        assert request(port, "GET", path)[0] == 404
    assert request(port, "POST", "/")[0] == 404


@pytest.mark.parametrize("face", ["regular", "italic", "bold"])
def test_font(port: int, face: str) -> None:
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=10)) as connection:
        connection.request("GET", f"/site/fonts/jbm-2.304-{face}.woff2")
        response = connection.getresponse()
        assert response.status == 200
        assert response.headers.get_content_type() == "font/woff2"
        assert response.headers["Cache-Control"] == "public, max-age=31536000, immutable"
        assert response.read().startswith(b"wOF2")
