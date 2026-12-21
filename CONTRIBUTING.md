# Contributing

arty is at its very start, and most of it is not written yet. Please open an issue before a large
change, so that no work is wasted.

## Scope

arty is one small service with one SQLite database, for one person and any number of agents. The
first version will have no folders, editing in the browser, file uploads, HTML documents, public
links, several people, notifications or live updates.

It is plain Python with no web framework and as few packages as possible. A new dependency needs a
good reason.

## Checks

You need [uv](https://docs.astral.sh/uv/). CI runs these on the oldest supported Python and the
newest:

```sh
uv run ruff check
uv run ruff format --check
uv run mypy --strict
uv run pytest
```

Run `uv run playwright install chromium` once for the page tests. They skip locally if Chromium
is missing and are required in CI. Once the packages and browser are installed, tests use temporary
databases and need no network.
A change in behaviour comes with a test.

## Changing the database

The schema is the list `MIGRATIONS` in `src/arty/db.py`. A database stores how many of them it has
had, in SQLite's `user_version`, and gets the rest when the server starts.

- To change the schema, add a migration at the end of the list. Never edit, move or remove one that
  has been released: databases that already had it would not get the change.
- A migration is a list of single SQL statements. All that are missing run in one transaction, so
  they must not begin or commit one.
- The tests upgrade a database from every earlier schema and compare it with a new one. If a
  migration changes rows, add a test that puts rows in first.
- Foreign keys are on for every connection, during a migration too. A table that others refer to
  cannot simply be dropped and made again.

## Showing a document

`src/arty/render.py` turns Markdown into HTML. Documents are untrusted, so whatever comes from one must
be escaped, and the tests check every tag and attribute against a short list. There are limits on
the time and memory spent on one document. What goes over them is left plain.

## Carrying threads

`src/arty/carry.py` finds where the text of each thread is in a new version. What becomes of a text must
not depend on which others have comments, so that a late comment on an older version ends up where an
early one did. For that, the edits found when a version is published are stored with it.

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
request's body. A body may have 64 KiB unless the route says more.
