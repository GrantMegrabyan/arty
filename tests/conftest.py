import io
import json
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from arty import access, db
from arty.app import create_app

BASE_URL = "https://docs.example.com"
PASSWORD = "an example password"
PERSON = {"kind": "person", "name": "Sam"}
NO_SPOT = {"file": None, "place": None, "x": None, "y": None, "selection": None}
AGENT = {"kind": "agent", "name": "builder"}


class Client:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.app = create_app(path, BASE_URL)

    def request(
        self,
        method: str,
        path: str,
        body: object = None,
        *,
        cookie: str | None = None,
        authorization: str | None = None,
        origin: str | None = BASE_URL,
        content_type: str = "application/json",
    ) -> tuple[int, Any, dict[str, str]]:
        data = (
            body if isinstance(body, bytes) else b"" if body is None else json.dumps(body).encode()
        )
        environ: dict[str, Any] = {
            "REQUEST_METHOD": method,
            "PATH_INFO": f"/api/v1{path.partition('?')[0]}",
            "QUERY_STRING": path.partition("?")[2],
            "CONTENT_TYPE": content_type,
            "CONTENT_LENGTH": str(len(data)),
            "wsgi.input": io.BytesIO(data),
        }
        if cookie is not None:
            environ["HTTP_COOKIE"] = f"other=1; {access.COOKIE}={cookie}; last=2"
        if authorization is not None:
            environ["HTTP_AUTHORIZATION"] = authorization
        if origin is not None:
            environ["HTTP_ORIGIN"] = origin
        started: list[Any] = []
        answer = b"".join(self.app(environ, lambda *given: started.extend(given)))  # type: ignore[arg-type]
        status, headers = started
        if dict(headers).get("Content-Type") in (
            "text/plain; charset=utf-8",
            "application/octet-stream",
        ):
            return int(status[:3]), answer, dict(headers)
        return int(status[:3]), json.loads(answer) if answer else None, dict(headers)

    def sign_in(self, password: object = PASSWORD) -> str:
        status, _, headers = self.request("POST", "/session", {"password": password})
        assert status == 204
        return headers["Set-Cookie"].partition(";")[0].partition("=")[2]

    def token(self, cookie: str, agent: str = "builder") -> str:
        status, body, _ = self.request("POST", "/tokens", {"agent": agent}, cookie=cookie)
        assert status == 201
        return str(body["token"])

    def rows(self, sql: str) -> list[tuple[Any, ...]]:
        with closing(db.connect(self.path)) as connection:
            return connection.execute(sql).fetchall()

    def everything(self) -> list[list[tuple[Any, ...]]]:
        return [
            self.rows(f"SELECT * FROM {table}")
            for table in (
                *("people", "sessions", "agents", "tokens"),
                *("docs", "versions", "threads", "selections", "comments", "events"),
                *("files", "version_files", "uploads"),
            )
        ]


class Api:
    def __init__(self, client: Client, **credential: str) -> None:
        self.client, self.credential = client, credential

    def __call__(self, method: str, path: str, body: object = None) -> tuple[int, Any]:
        return self.client.request(method, path, body, **self.credential)[:2]

    def upload(self, data: bytes, file_hash: str | None = None) -> tuple[int, Any]:
        path = f"/files/{file_hash or sha256(data).hexdigest()}"
        media = "application/octet-stream"
        return self.client.request("PUT", path, data, content_type=media, **self.credential)[:2]

    def publish(
        self, doc: str, markdown: object = "Text", base: object = 0, title: object = "Title"
    ) -> tuple[int, Any]:
        return self("PUT", f"/docs/{doc}", {"title": title, "markdown": markdown, "base": base})


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Client:
    monkeypatch.setattr(access, "SECONDS_PER_PASSWORD", 0.0)
    monkeypatch.setattr(access, "SCRYPT_COST", (2, 8, 1))
    path = tmp_path / "arty.db"
    db.upgrade(path)
    set_owner(path, PASSWORD)
    return Client(path)


@pytest.fixture
def cookie(client: Client) -> str:
    return client.sign_in()


@pytest.fixture
def token(client: Client, cookie: str) -> str:
    return client.token(cookie)


@pytest.fixture
def doc(client: Client, token: str) -> str:
    body = {"title": "Old", "markdown": "Old", "base": 0}
    assert client.request("PUT", "/docs/1", body, authorization=f"Bearer {token}")[0] == 201
    client.rows(
        "INSERT INTO threads (id, doc_id, agent_id, created_at, version)"
        " VALUES ('1', '1', 1, '2026-01-31T14:30:00Z', 1)"
    )
    client.rows(
        "INSERT INTO comments (id, thread_id, agent_id, body, created_at, request_id)"
        " VALUES ('1', '1', 1, 'Old', '2026-01-31T14:30:00Z', '1')"
    )
    return "1"


@pytest.fixture
def agent(client: Client, token: str) -> Api:
    return Api(client, authorization=f"Bearer {token}")


@pytest.fixture
def owner(client: Client, cookie: str) -> Api:
    return Api(client, cookie=cookie)


def set_owner(path: Path, password: str, name: str = "Sam") -> None:
    with closing(db.connect(path)) as connection:
        access.set_owner(connection, name, password)
