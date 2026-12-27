# Contributing

Please open an issue before a large change, so that no work is wasted. The reasons behind what is
there are in [docs/design.md](docs/design.md).

## Scope

arty is one small service with one SQLite database, for one person and any number of agents. The
first version will have no folders, editing in the browser, public links, several people or
notifications. [docs/pages-and-pictures.md](docs/pages-and-pictures.md) is the plan for HTML pages and
pictures.

It is plain Python with no web framework and as few packages as possible. A new dependency needs a
good reason.

## Run it from the source

```sh
uv run arty owner
BASE_URL=http://localhost:8080 uv run arty serve
```

The database is then in the folder `data`, which git ignores.

## Checks

You need [uv](https://docs.astral.sh/uv/). CI runs these on the oldest supported Python and the
newest:

```sh
uv run ruff check
uv run ruff format --check
uv run mypy --strict
uv run pytest
```

The tests run in several processes, one for each processor. `uv run pytest -n 0` runs them in one, for a
debugger. CI runs Python 3.12 and 3.15:
`UV_PROJECT_ENVIRONMENT=/tmp/arty-3.15 uv run --python 3.15 pytest` runs them on another version and
leaves `.venv` as it is. The attacks are in two groups, so that at most two batches run at a time. Run
`uv run playwright install chromium` once for the page tests. They skip locally if Chromium is missing and are required in CI. Once the
packages and browser are installed, tests use temporary databases and need no network. A change in behaviour
comes with a test.

With Docker, `tests/image.sh` builds the image and takes it through the README: install, backup, restore,
a new container on the old volume and a forgotten password. Its image, containers and volume have names
of their own, and it removes them.

## Changing the database

The schema is the list `MIGRATIONS` in `src/arty/db.py`. A database stores how many of them it has
had, in SQLite's `user_version`, and gets the rest when the server starts.

- To change the schema, add a migration at the end of the list. Never edit, move or remove one that
  has been released: databases that already had it would not get the change.
- A migration is a list of single SQL statements. All that are missing run in one transaction, so
  they must not begin or commit one.
- The tests upgrade a database from every earlier schema and compare it with a new one. If a
  migration changes rows, add a test that puts rows in first.
- `tests/released` has a small database from each released schema. A release that changes the schema adds one,
  and the tests open them all. `tests/release_data.py` writes it, with a commented Markdown document, a
  comment on exact words, an HTML page of several files and a picture set, both with comments on a file: `uv run python tests/release_data.py > tests/released/VERSION-SCHEMA.sql`. Never
  write one again after its release. `0.7.0-6.sql` has no page, and `0.7.0-page-6.sql` has one that 0.7.0
  wrote.
- Foreign keys are on for every connection, during a migration too. A table that others refer to
  cannot simply be dropped and made again.

## Showing a document

`src/arty/render.py` turns Markdown into HTML. Documents are untrusted, so whatever comes from one must
be escaped, and the tests check every tag and attribute against a short list. There are limits on
the time and memory spent on one document. What goes over them is left plain.

`src/arty/pages.py` has what keeps an HTML page locked in: its headers, its key and the test frames.
`tests/attacks.py` is a hostile page. Each attack runs with the protections on and off, and has to get
through without them. If you change a protection, add the attack it stops. The tests need a browser that
knows `Connection-Allowlist`, as the Chromium that Playwright installs does.

`hearPlace` in `src/arty/site/page.js` is the only way from a page into arty. `tests/test_place_attacks.py` tries what a
page can send through it. Do nothing there that costs time or changes what is on the screen.

A file may be hostile whatever its type. Serve one only through `page`, `picture` or `read_file` in `src/arty/app.py`,
and show a picture only with an `<img>`. `tests/test_picture_attacks.py` tries what a hostile picture can do.

## Carrying threads

`src/arty/carry.py` finds where the text of each thread is in a new version. What becomes of a text must
not depend on which others have comments, so that a late comment on an older version ends up where an
early one did. For that, the edits found when a version is published are stored with it.

`src/arty/selection.py` does the same for exact words, and rather loses a highlight than puts it on other words. Its text of a
block, from `shown` in `src/arty/render.py`, must be what `textNodes` in `src/arty/site/highlight.js` finds in the browser, since
both count offsets in it.

A known limit: when identical blocks are removed and restored in several versions, two of their threads
can, in rare orders, end up on the same copy. Its text is the right one, and no comment is lost.

## The feed

Whatever changes a document or a thread adds a row to `events` with `events.record`, in the same
transaction. Begin that transaction with `BEGIN IMMEDIATE`: the write lock is what keeps the numbers in
the order in which others can see them, and a reader who has seen one number never looks below it.

## Adding a route

Add it to `ROUTES` in `src/arty/app.py`, saying who may use it: `Who.OWNER` or `Who.BOTH`. The check
of the credential and of the `Origin` header runs before the route's own code, and the tests go
through the whole list. Take the author of anything written from `call.caller`, never from the
request's body. A body is JSON and may have 64 KiB unless the route says otherwise.

## A release

1. Put the new version in `pyproject.toml`, `compose.yml` and both install URLs in `README.md`, run
   `uv lock`, and give it a section in `CHANGELOG.md`. The tests check that they agree.
2. Once that is on `main` and CI has passed, push a tag such as `v0.1.0`.

The tag starts the tests again. If they pass, the image goes to `ghcr.io/grantmegrabyan/arty` and the
section of the changelog becomes a GitHub release. A change that breaks the API or needs a hand in the
upgrade is a new major version, once there is a 1.0.
