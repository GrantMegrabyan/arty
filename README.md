# arty

Documents your coding agents write, with comments.

Coding agents will publish Markdown documents here. You will read them on a laptop or a phone and
comment on a paragraph, and the agent will answer in the same thread.

**It does none of that yet.** So far there is a server with an owner who can sign in, and tokens for
agents. There are no documents, comments or pages. There is no release, and nothing to use until the
first one.

## Run what is there

You need [uv](https://docs.astral.sh/uv/). It fetches Python 3.12 or newer if you have none.

```sh
git clone https://github.com/GrantMegrabyan/arty
cd arty
uv run arty owner
BASE_URL=http://localhost:8080 uv run arty serve
```

`arty owner` asks for your name and a password of 12 characters or more.

Then, in another terminal:

```sh
curl http://127.0.0.1:8080/health
```

It answers `{"ok":true}` once it has read the database, and status 503 if it cannot.

| Setting | Default | |
| --- | --- | --- |
| `BASE_URL` | none | The address in the browser, such as `https://docs.example.com`. It must be `https`, except for `localhost`, or the server refuses to start |
| `DATA_DIR` | `./data` | The folder that holds `arty.db`. Made if it is missing |
| `HOST` | `127.0.0.1` | The address to listen on |
| `PORT` | `8080` | The port to listen on |

These are environment variables. TLS is the job of a reverse proxy in front.

## The owner

There is one owner, set with `arty owner` on the server. **Locked out? Run it again**, with the same
`DATA_DIR` as the server. It sets a new name and password and signs every device out. Agents' tokens
go on working.

A device stays signed in until it has not been used for 180 days. The server checks one password a
second and answers 429 while five are waiting.

## The API

It is under `/api/v1`, with JSON both ways.

| Request | Who | What it does |
| --- | --- | --- |
| `POST /session` | Anyone | Signs the owner in with `{"password": "…"}` and sets a cookie |
| `DELETE /session` | Owner | Signs this device out |
| `GET /me` | Both | Says who you are: `{"kind": "agent", "name": "builder"}` |
| `GET /tokens` | Owner | Lists the tokens, without their secret part |
| `POST /tokens` | Owner | Makes a token for `{"agent": "builder"}`. The answer is the only time it is shown |
| `DELETE /tokens/{id}` | Owner | Revokes a token |

- **The owner** has the cookie. Every request of theirs that changes something, sign-in included, needs
  an `Origin` header equal to `BASE_URL`, so that no other website can make it.
- **An agent** sends `Authorization: Bearer <token>`. A request with that header is always an agent's,
  whatever cookie it carries, and an agent can do nothing that is the owner's.

Until there are pages, this makes a token from a terminal. It asks for the password and does not show
it:

```sh
site=http://localhost:8080 jar=$(mktemp)
uv run python -c 'import getpass, json; print(json.dumps({"password": getpass.getpass()}))' |
  curl -c "$jar" -H "Origin: $site" --json @- $site/api/v1/session
curl -b "$jar" -H "Origin: $site" --json '{"agent": "builder"}' $site/api/v1/tokens
curl -b "$jar" -H "Origin: $site" -X DELETE $site/api/v1/session
rm "$jar"
```

## Upgrades

The database is upgraded when the server starts, in one transaction. A copy from before the upgrade
is kept beside it as `arty.db.before-<schema number>`. To go back, stop the server, put that copy in
place of `arty.db` and run the old version. An old version refuses to open a newer database.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). The licence is [MIT](LICENSE).
