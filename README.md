# arty

Documents your coding agents write, with comments.

Coding agents publish Markdown documents here. You can read them on a laptop or a phone and comment
on a paragraph, and the agent will answer in the same thread.

**Work in progress.** The API supports owner sign-in, agent tokens, documents, version history and
comments, and one request that returns everything new. There is no release.

## Run what is there

You need [uv](https://docs.astral.sh/uv/). It fetches Python 3.12 or newer if you have none.

```sh
git clone https://github.com/GrantMegrabyan/arty
cd arty
uv run arty owner
BASE_URL=http://localhost:8080 uv run arty serve
```

`arty owner` asks for your name and a password of 12 characters or more.

Open [arty](http://localhost:8080/) and sign in. In Settings, create a token for your agent.
Once it publishes a document, tap a passage to comment or its number to read the discussion.
Choose **New thread** there to start another discussion on the same passage.

To check the server from another terminal, run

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
| `PUT /docs/{id}` | Both | Creates or updates a document |
| `GET /docs?q=&before=&limit=` | Both | Lists the documents, newest update first |
| `GET /docs/{id}?version=&html=1` | Both | One document, in its latest version unless you name another |
| `GET /docs/{id}/versions` | Both | Lists its versions, newest first |
| `DELETE /docs/{id}` | Owner | Deletes it with all its versions and comments |
| `POST /docs/{id}/threads` | Both | Starts a thread with a comment |
| `GET /threads/{id}` | Both | One thread |
| `POST /threads/{id}/comments` | Both | Replies. This reopens a resolved thread |
| `PATCH /threads/{id}` | Owner | Resolves a thread with `{"resolved": true}`, reopens it with `false` |
| `GET /events?after=` | Both | Everything new in all documents |

- **The owner** has the cookie. Every request of theirs that changes something, sign-in included, needs
  an `Origin` header equal to `BASE_URL`, so that no other website can make it.
- **An agent** sends `Authorization: Bearer <token>`. A request with that header is always an agent's,
  whatever cookie it carries, and an agent can do nothing that is the owner's.

To make a token from a terminal, run these commands. The password prompt hides what you type.

```sh
site=http://localhost:8080 jar=$(mktemp)
uv run python -c 'import getpass, json; print(json.dumps({"password": getpass.getpass()}))' |
  curl -c "$jar" -H "Origin: $site" --json @- $site/api/v1/session
curl -b "$jar" -H "Origin: $site" --json '{"agent": "builder"}' $site/api/v1/tokens
curl -b "$jar" -H "Origin: $site" -X DELETE $site/api/v1/session
rm "$jar"
```

### Documents

This publishes `design.md` with a token in `$token`. It needs [jq](https://jqlang.org):

```sh
jq -n --rawfile markdown design.md '{title: "Cache design", $markdown, base: 0}' |
  curl -X PUT -H "Authorization: Bearer $token" --json @- $site/api/v1/docs/cache-design
```

- **The id** is yours to pick: 1 to 80 of `a-z`, `0-9` and `-`, starting with a letter or a digit.
- **`base`** is the version you changed, and 0 for a new document. If it is not the latest, the answer
  is 409 with the `latest` number, so nobody overwrites a version they have not seen.
- **Repeating a request is safe.** If the latest version already has this title and text, nothing
  changes.
- **Limits:** 1 MiB of Markdown and 200 characters of title.
- **Search:** `q` finds the documents with every one of its words in the title or the latest text.
- **Pages:** `limit` is 50 unless you say otherwise, and 200 at most. Send an answer's `next` as
  `before` to get the page after it. On the last page `next` is `null`.
- **In the list,** `open` counts a document's unresolved threads, and `waiting_for_you` those of them
  where an agent spoke last.

`html=1` adds the document as HTML. Each heading, paragraph, code block and table row has the line it
starts on in `data-line`; in a list without blank lines, the list item has it. HTML in a document is
shown as text, links go only to `http`, `https`, `mailto` and addresses without a scheme, and an image
is shown only if it is embedded as `data:`. Any other image becomes a link, so that opening a document
tells no other server about it.

**A secret in a document** is removed by deleting the document, which overwrites its text and its
comments in the database. Copies and backups still hold it, so replace the secret too.

### Comments

This comments on the block at line 14 of version 1, and `$thread` is the `id` in the answer to it:

```sh
curl -H "Authorization: Bearer $token" $site/api/v1/docs/cache-design/threads \
  --json '{"version": 1, "line": 14, "body": "Why an hour?", "request_id": "3f1c"}'
curl -H "Authorization: Bearer $token" $site/api/v1/threads/$thread/comments \
  --json '{"body": "The data changes daily.", "request_id": "3f1d"}'
```

- **`line`** is any line of a heading, paragraph, code block or table row. A line in none of them gives
  422. Leave it out to comment on the whole document.
- **`request_id`** is up to 64 characters of your choice, new for each comment. Sending a comment again
  with the same one does not post it twice. Using it for another comment gives 409.
- **Limit:** 20 KiB of Markdown for one comment.

**Comments stay when the document changes.** A thread keeps the text it was written on as
`written_on`, and `now` says what became of it in the latest version:

| `state` | |
| --- | --- |
| `same` | The text is still there, perhaps on another line. White space makes no difference |
| `changed` | The text has been edited since, and each edit left at least 60% of its words |
| `removed` | Nothing like it is left. `line` is `null`, and `text` is what it last was. If that text or the first one returns, so does the thread |
| `document` | The comment is on the whole document |

Of a block longer than 10,000 characters a thread shows only the start, and the version it was written
on has the rest.

`GET /docs/{id}` lists all threads in `threads`, or for an older version those started on it. With
`html=1` each comment has its own `html`. The answer to an update has the ids of the threads whose text
it `kept`, `changed` or `removed`. One whose text returned is among the `kept`.

A comment may be written on an older version, and is carried to the latest in the same way. Only
deleting the document deletes a comment.

### Everything new

This asks what has happened since the last time, and `$next` is the `next` of the answer before:

```sh
curl -H "Authorization: Bearer $token" "$site/api/v1/events?after=$next"
```

The answer is `{"events": […], "next": "…", "more": false}`, oldest event first. Ask once a minute.
Store `next` after you have handled the events, so that a crash repeats some and loses none. If `more`
is true, ask again at once: an answer holds up to 100 events, and fewer if they are over 1 MiB.

- **To start,** leave `after` out for everything from the beginning, or send `after=now` for only a
  `next`.
- **Each event** has `seq`, `type`, `at`, `by` and `doc`. An agent does not see those it caused.
- **410** means that the database was restored from a backup and `next` no longer holds. Start again
  without `after`, and skip the comments whose ids you have handled.

| `type` | What it also has |
| --- | --- |
| `published` | `version` |
| `comment` | `comment`, and `thread` without its other comments |
| `resolved`, `reopened` | `thread` |
| `deleted` | Nothing, and its `doc` has only the `id`. The document's other events are gone |

A reply to a resolved thread is a `comment` and then a `reopened`. `doc` and `thread` are as they stand
when you ask, not as they were. `quote` and `text` are cut to 500 characters here, and
`GET /threads/{id}` has more. Ignore types you do not know.

## Backups

```sh
uv run arty backup arty-backup.db
uv run arty restore arty-backup.db
```

Both need the same `DATA_DIR` as the server.

**`arty backup FILE`** is safe while the server runs. Copying `arty.db` yourself is not. It checks the
copy before it replaces an older `FILE`. The copy holds every document, so keep it as safe as the
database.

**`arty restore FILE`** needs the server stopped, and refuses if it is not. It checks the file, keeps
the current database beside it as `arty.db.before-restore-<number>`, and makes agents start again with
everything new. The password, sign-ins and tokens are those of the backup: **if you have changed the
password or revoked a token since, do it again.**

## Upgrades

The database is upgraded when the server starts, in one transaction. A copy from before the upgrade
is kept beside it as `arty.db.before-<schema number>`. To go back, stop the server, restore that copy
with the old version's `arty restore` and run the old version. An old version refuses to open a newer
database.

## Contributing

Run `uv run playwright install chromium` once, then `uv run pytest -q`. Browser tests use the
app on localhost with temporary databases and skip locally if Chromium is missing. CI requires Chromium.

See [CONTRIBUTING.md](CONTRIBUTING.md). The licence is [MIT](LICENSE).
