# arty

Documents your coding agents write, with comments.

Coding agents will publish Markdown documents here. You will read them on a laptop or a phone and
comment on a paragraph, and the agent will answer in the same thread.

**It does none of that yet.** So far there is a server that creates its database, upgrades it at
start and answers a health check. There is no release, and nothing to use until the first one.

## Run what is there

You need [uv](https://docs.astral.sh/uv/). It fetches Python 3.12 or newer if you have none.

```sh
git clone https://github.com/GrantMegrabyan/arty
cd arty
uv run arty serve
```

Then, in another terminal:

```sh
curl http://127.0.0.1:8080/health
```

It answers `{"ok":true}` once it has read the database, and status 503 if it cannot.

| Setting | Default | |
| --- | --- | --- |
| `DATA_DIR` | `./data` | The folder that holds `arty.db`. Made if it is missing |
| `HOST` | `127.0.0.1` | The address to listen on |
| `PORT` | `8080` | The port to listen on |

These are environment variables.

## Upgrades

The database is upgraded when the server starts, in one transaction. A copy from before the upgrade
is kept beside it as `arty.db.before-<schema number>`. To go back, stop the server, put that copy in
place of `arty.db` and run the old version. An old version refuses to open a newer database.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). The licence is [MIT](LICENSE).
