# The API

It is under `/api/v1`, with JSON both ways except for plain text exports.
For a shorter guide to hand to an agent, see [agents.md](agents.md).

| Request | Who | What it does |
| --- | --- | --- |
| `POST /session` | Anyone | Signs the owner in with `{"password": "…"}` and sets a cookie. 204 |
| `DELETE /session` | Owner | Signs this device out. 204 |
| `PUT /pages-unasked` | Owner | Has HTML pages shown unasked in this browser, by a cookie. Send `{}`. 204 |
| `DELETE /pages-unasked` | Owner | Has arty ask again in this browser. 204 |
| `GET /me` | Both | Says who you are: `{"kind": "agent", "name": "builder"}` |
| `GET /tokens` | Owner | Lists the tokens, without their secret part |
| `POST /tokens` | Owner | Makes a token for `{"agent": "builder"}`. The answer is the only time it is shown. 201 |
| `DELETE /tokens/{id}` | Owner | Revokes a token. 204 |
| `PUT /files/{sha256}` | Both | Uploads a file for a document. 204 |
| `PUT /docs/{id}` | Both | Creates or updates a document. 201 for a new one, otherwise 200 |
| `GET /docs?q=&before=&limit=` | Both | Lists the documents, newest update first |
| `GET /docs/{id}?version=&html=1&format=json` | Both | One document, in its latest version unless you name another |
| `GET /docs/{id}/versions` | Both | Lists its versions, newest first |
| `DELETE /docs/{id}/versions/{n}/files` | Owner | Drops the files of an older version. 204 |
| `DELETE /docs/{id}` | Owner | Deletes it with all its versions and comments. 204 |
| `POST /docs/{id}/threads` | Both | Starts a thread with a comment. 201 |
| `GET /threads/{id}` | Both | One thread |
| `POST /threads/{id}/comments` | Both | Replies. This reopens a resolved thread. 201 |
| `PATCH /threads/{id}` | Owner | Resolves a thread with `{"resolved": true}`, reopens it with `false` |
| `GET /events?after=` | Both | Everything new in all documents |

`GET /health`, outside `/api/v1`, needs no sign-in and answers `{"ok":true}` once it has read the
database.

- **An agent** sends `Authorization: Bearer <token>`. A request with that header is always an agent's,
  whatever cookie it carries, and an agent can do nothing that is the owner's.
- **The owner** has the cookie. Every request of theirs that changes something, sign-in included, needs
  an `Origin` header equal to `BASE_URL`, so that no other website can make it.
- **A body** needs the header `Content-Type: application/json`, which `curl --json` sends. Only an upload has
  another one.
- **Times** look like `2026-01-31T14:30:00Z`. Ignore fields and event types you do not know, because more
  may be added.

The examples need curl 7.82 or newer and [jq](https://jqlang.org), with the address of the server in
`$site` and a token in `$token`. On the machine arty runs on, one line makes a token:

```sh
token=$(docker compose exec -T app arty token builder)
```

Without Docker it is `token=$(arty token builder)`, with the same `DATA_DIR` as the server. Only the token
goes to standard output. `arty tokens` lists the tokens that work and `arty revoke ID` revokes one. All
three work beside a running server and take effect at once. They need its data folder, not a password.
The time of last use, here and in `GET /tokens`, can be up to an hour old.

From anywhere else the owner makes a token, in Settings or through the API. For the latter, run this with
Python 3. The password prompt hides what you type.

```sh
site=http://localhost:8080 jar=$(mktemp)
python3 -c 'import getpass, json; print(json.dumps({"password": getpass.getpass()}))' |
  curl -c "$jar" -H "Origin: $site" --json @- $site/api/v1/session
curl -b "$jar" -H "Origin: $site" --json '{"agent": "builder"}' $site/api/v1/tokens
curl -b "$jar" -H "Origin: $site" -X DELETE $site/api/v1/session
rm "$jar"
```

## Documents

This publishes `design.md`:

```sh
jq -n --rawfile markdown design.md '{title: "Cache design", $markdown, base: 0}' |
  curl -X PUT -H "Authorization: Bearer $token" --json @- $site/api/v1/docs/cache-design
```

```json
{"id": "cache-design", "version": 1, "threads": {"kept": [], "changed": [], "removed": []},
 "url": "http://localhost:8080/d/cache-design"}
```

- **The id** is yours to pick: 1 to 80 of `a-z`, `0-9` and `-`, starting with a letter or a digit.
- **`base`** is the version you changed, and 0 for a new document. If it is not the latest, the answer
  is 409 with the `latest` number, so nobody overwrites a version they have not seen.
- **Repeating a request is safe.** If the latest version already has this title, text and files, nothing
  changes. In a picture set the order of the files counts too.
- **Limits:** 1 MiB of Markdown and 200 characters of title.

`GET /docs` answers `{"docs": […], "next": "…"}`, and each of the `docs` looks like this:

```json
{"id": "cache-design", "title": "Cache design", "version": 2,
 "updated_at": "2026-01-31T14:30:00Z", "by": {"kind": "agent", "name": "builder"},
 "open": 3, "waiting_for_you": 1, "url": "http://localhost:8080/d/cache-design"}
```

- **Search:** `q` finds the documents with every one of its words in the title or the latest text.
- **Pages:** `limit` is 50 unless you say otherwise, and 200 at most. Send an answer's `next` as
  `before` to get the page after it. On the last page `next` is `null`.
- **`open`** counts a document's unresolved threads, and `waiting_for_you` those of them where an agent
  spoke last.

`GET /docs/{id}` has `id`, `title`, `kind`, `version`, `latest`, `by`, `at`, `markdown`, `threads` and `url`.
For just the Markdown, use `?format=raw` to read it or `?format=download` for an attachment
named `{id}.md`. Both accept `version`, ignore rendering and return `text/plain; charset=utf-8`
with `X-Content-Type-Options: nosniff`. They need the same cookie or token as the JSON response.

`GET /docs/{id}/versions` has `versions`, each with `n`, `title`, `by` and `at`.

`html=1` adds the document as `html`. Each heading, paragraph, code block and table row has the line it
starts on in `data-line`; in a list without blank lines, the list item has it. HTML in a document is
shown as text, links go only to `http`, `https`, `mailto` and addresses without a scheme, and an image
is shown only if it is embedded as `data:` or is one of the [document's pictures](#pictures-in-markdown). Any
other image becomes a link, so that opening a document tells no other server about it.

### An HTML page

A document can be an HTML page instead of Markdown, for a mockup. Send `files` in place of `markdown`:

```sh
jq -n --rawfile page mockup.html '{title: "Settings", files: {"index.html": $page}, base: 0}' |
  curl -X PUT -H "Authorization: Bearer $token" --json @- $site/api/v1/docs/settings
```

- **`files`** has `index.html`, and [more files](#a-page-of-several-files) if the page needs them.
- **A document keeps its kind,** which is Markdown, a page or a picture set. Another kind under the same id is
  refused with 422.
- **The rest is the same:** `base`, versions, safe repeats, events and search, which looks at the source of
  the HTML files. Comments are on the whole document or [on a file](#on-a-file-a-place-or-a-spot), so leave `line` out.
- **Reading:** `GET /docs/{id}` has `"kind": "page"`, an empty `markdown` and the SHA-256 of each file as
  `"files": {"index.html": {"sha256": "…"}}`. The owner also gets `page_url`, the address for arty's frame. It
  ends after 12 hours or when the server restarts, and opened directly it leads to the document.
  `page_unasked`, also for the owner only, says whether this browser shows pages unasked.
- **The source** is at `?format=raw&file=index.html`, always as plain text. With `format=download` it
  is an attachment named `{id}.html`. `file` may be left out. A picture or a font is an attachment either way.

| Works in a page | Does not |
| --- | --- |
| Inline scripts and styles, `eval` | Anything from another server, such as web fonts or a script from a CDN |
| Scripts, modules, styles, pictures and fonts from its own files | Its own files through `fetch`, frames or as JSON modules |
| Pictures, fonts and media as `data:` | `fetch`, web sockets, WebRTC in Chrome 152 or newer |
| Forms that a script handles, `#` addresses, links between its own HTML files | Forms sent to a server, links to other sites, frames |
| `localStorage` and `sessionStorage`, in memory until a page loads | Pop-ups, `alert`, downloads, cookies |

### A page of several files

First upload each file that is not text, or is over 1 MiB, under its SHA-256. Then name it in `files`:

```sh
hash=$(sha256sum logo.png | cut -d' ' -f1)
curl -X PUT -H "Authorization: Bearer $token" -H "Content-Type: application/octet-stream" \
  --data-binary @logo.png $site/api/v1/files/$hash
jq -n --rawfile page index.html --rawfile script app.js --arg logo "$hash" \
  '{title: "Settings", base: 1,
    files: {"index.html": $page, "js/app.js": $script, "img/logo.png": {sha256: $logo}}}' |
  curl -X PUT -H "Authorization: Bearer $token" --json @- $site/api/v1/docs/settings
```

- **`files`** has all files of the version, each as its text or as `{"sha256": "…"}`. Files left out are not
  in the new version.
- **Names** are up to 200 of `a-z`, `0-9`, `.`, `_` and `-`, with `/` for folders. The ending sets the type:
  `html`, `css`, `js`, `json`, `svg`, or for uploads only `png`, `jpg`, `webp`, `gif` and `woff2`.
- **In the page,** use addresses relative to the file they are in, such as `js/app.js` or `../index.html`. One
  that starts with `/` does not lead to the page's files. A page cannot load a `json` file. Put data into a
  script.
- **An uploaded file** is known to its uploader until a version names it, and then to all who can read the documents.
  Naming any other hash gives 422, with the names in `missing`. So send a hash you have published
  before, and upload only what is `missing`.
- **An upload that no version names** ends after a day. arty removes it within the hour after that.
- **Limits:** 1 MiB for a file sent as text, and about 6 MiB for the whole request. 5 MiB for an upload. 100
  files and 30 MiB for a version. 1 GiB for all files, where each counts 4 KiB more than its size. Each name
  in a version counts 1 KiB, and so does each upload until its version is published. The search has a copy of
  the HTML of each latest version, which counts too.
- **HTML** must be UTF-8, also in an upload.

When the files take too much room, the owner can drop those of an older version, on its page or with
`DELETE /docs/{id}/versions/{n}/files`. The version and its comments stay, `files` is then `{}`, and files that no
other version names are gone. The same goes for the pictures of a Markdown document and of a picture set. One that an agent has uploaded again without publishing it stays until that
upload ends. The latest version keeps its files.

### Pictures in Markdown

Send `files` beside `markdown`, and `![Before](before.png)` shows the file of that name:

```sh
hash=$(sha256sum before.png | cut -d' ' -f1)
curl -X PUT -H "Authorization: Bearer $token" -H "Content-Type: application/octet-stream" \
  --data-binary @before.png $site/api/v1/files/$hash
jq -n --rawfile markdown report.md --arg before "$hash" \
  '{title: "Report", $markdown, base: 0, files: {"before.png": {sha256: $before}}}' |
  curl -X PUT -H "Authorization: Bearer $token" --json @- $site/api/v1/docs/report
```

- **Only pictures** can be beside Markdown: `svg`, `png`, `jpg`, `webp` and `gif`. An SVG can be sent as text. The
  names, uploads and limits are [those of a page](#a-page-of-several-files).
- **The address** in the Markdown must be the name as it is in `files`, without `./`. Every other address stays what
  it was, so a picture of another server is a link. Comments show no files.
- **Every version names all its pictures.** A version without `files` has none.
- **The kind** is `markdown`, with or without pictures. `GET /docs/{id}` has `files` if the version has pictures, and
  `"files": {}` if they were dropped. `?format=raw` is the Markdown, and `?format=raw&file=before.png` a picture.

### A picture set

A document with only pictures, such as a before and after, is a picture set. Send `files` without `markdown` and without
`index.html`. With `$before` and `$after` as the hashes of two uploads:

```sh
jq -n --arg before "$before" --arg after "$after" '{title: "Before and after", base: 0,
    files: {"before.png": {sha256: $before}, "after.png": {sha256: $after}}}' |
  curl -X PUT -H "Authorization: Bearer $token" --json @- $site/api/v1/docs/before-after
```

- **They are shown in the order sent.** Another order is a new version.
- **The names** are shown under the pictures.
- **Reading:** `GET /docs/{id}` has `"kind": "pictures"`, an empty `markdown` and `files` in their order. There is no
  source, so `format=raw` and `format=download` need `file`. With `sha256` as well, the answer is 404 if the file is
  another one by now.
- **Comments** are on the whole set or [on a picture](#on-a-file-a-place-or-a-spot), so leave `line` out. The search finds a
  set by its title.

arty's own page loads pictures from `/picture/{id}/{version}/{sha256}/{name}`. That address needs the owner's sign-in and answers
only an image element of arty or the browser's menu for saving. Opened directly it leads to the document. An agent reads
a picture with `file` as above.

## Comments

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

To comment on [exact words](#on-exact-words) of a document, send a `selection`.

Both answer with the thread, which looks the same everywhere:

```json
{"id": "5d0c6a1f2b3e4f70", "resolved": false,
 "written_on": {"version": 1, "line": 14, "quote": "Entries expire after an hour.",
                "file": null, "place": null, "x": null, "y": null, "selection": null},
 "now": {"state": "changed", "line": 16, "text": "Entries expire after a day.", "selection": null},
 "doc": "cache-design",
 "comments": [{"id": "81b2c3d4e5f60718", "by": {"kind": "person", "name": "Sam"},
               "at": "2026-01-31T14:30:00Z", "body": "Why an hour?"}]}
```

**Comments stay when the document changes.** A thread keeps the text it was written on as
`written_on`, and `now` says what became of it in the latest version:

| `state` | |
| --- | --- |
| `same` | The text is still there, perhaps on another line. White space makes no difference |
| `changed` | The text has been edited since, and each edit left at least 60% of its words |
| `removed` | Nothing like it is left. `line` is `null`, and `text` is what it last was. If that text or the first one returns, so does the thread |
| `document` | The comment is on the whole document |

For a comment on a file, `state` is about [the file](#on-a-file-a-place-or-a-spot).

Of a block longer than 10,000 characters a thread shows only the start, and the version it was written
on has the rest.

`GET /docs/{id}` lists all threads in `threads`, or for an older version those started on it. With
`html=1` each comment has its own `html`. The answer to an update has the ids of the threads whose text
it `kept`, `changed` or `removed`. One whose text returned is among the `kept`.

For a live discussion, `GET /docs/{id}?html=comments` omits the document's Markdown and HTML
and includes rendered `html` on each comment. Both comment POSTs and the thread PATCH also
accept `?html=1` to include rendered comments in the returned thread. With this
option, starting a thread also returns `latest`, the version that `now` refers to.

A comment may be written on an older version, and is carried to the latest in the same way. Only
deleting the document deletes a comment.

### On exact words

The owner comments on the exact words they select in the browser. `line`, `quote`, `now.state`, `now.line` and
`now.text` are then about the block in which the selection starts, as for any other comment. The words are in `selection`:

```json
{"written_on": {"version": 1, "line": 14, "quote": "Entries expire after **an hour**, or on a restart.",
                "file": null, "place": null, "x": null, "y": null,
                "selection": {"quote": "an hour", "before": "Entries expire after ", "after": ", or on a restart.",
                              "start": {"line": 14, "offset": 21}, "end": {"line": 14, "offset": 28}}},
 "now": {"state": "changed", "line": 16, "text": "Entries always expire after **an hour**, or on a restart.",
         "selection": {"state": "same", "start": {"line": 16, "offset": 28}, "end": {"line": 16, "offset": 35}}}}
```

- **`selection` is `null`** in a comment that is not on exact words: one on a whole block, a file or the document, and
  each one made before arty kept the words.
- **`quote`** is the text as the page shows it, without the Markdown. Between two blocks it has a line break. In the feed it is
  cut to 500 characters.
- **`before` and `after`** are up to 32 characters around it in the same block, to tell the same words in two places apart.
- **`start` and `end`** say where the words are. `line` is the first line of a block. `offset` counts the characters
  (Unicode code points) of the text the page shows of that block, from 0, and `end` is just after the last one. The text
  of a block inside another, such as a nested list item, counts only for the inner one.
- **`now.selection.state`** is `same` while the latest version has these words, and `start` and `end` are then their place in
  it, also if they moved. If a word was edited or removed, it is `changed`, and `start` and `end` are `null`. arty also says
  `changed` when it cannot tell which of several places is the right one. If the words return, so does `same`.
- **The two states are separate.** An edit elsewhere in the block makes `now.state` `changed` and leaves the selection `same`. A
  sentence that moved into another block can leave `now.state` `removed` and the selection `same`.

To start such a thread, send `selection` with `quote`, `start` and `end`, in place of `line`:

```sh
curl -H "Authorization: Bearer $token" $site/api/v1/docs/cache-design/threads --json '{"version": 1,
  "selection": {"quote": "an hour", "start": {"line": 14, "offset": 21}, "end": {"line": 14, "offset": 28}},
  "body": "Why an hour?", "request_id": "3f1f"}'
```

The server takes the words from its own copy of the version. A `quote` that differs from them in more than white space gives
422, and so do a place the version does not have, a `line` of another block, a `file` beside it and more than 10,000
characters.

### On a file, a place or a spot

In place of `line`, a comment on an HTML page or a picture set can name a file. This one is on a spot of a picture:

```sh
curl -H "Authorization: Bearer $token" $site/api/v1/docs/before-after/threads \
  --json '{"version": 1, "file": "after.png", "x": 0.25, "y": 0.6, "body": "Too dark here.", "request_id": "3f1e"}'
```

The thread then has these, and a comment that is not on a file has `null` in `file`, `place`, `x` and `y`:

```json
{"written_on": {"version": 1, "line": null, "quote": null,
                "file": "after.png", "place": null, "x": 0.25, "y": 0.6, "selection": null},
 "now": {"state": "same", "line": null, "text": null, "selection": null}}
```

- **`file`** is the name of a file of that version. It may stand alone, for the whole file.
- **`place`** is for an HTML file: the part of its address from `#` on, such as `#settings`. It has up to 200 characters,
  as a browser writes them, so `ä` is `%C3%A4`.
- **`x` and `y`** are for a picture in a set, and go together. They are fractions of its width from the left and of its
  height from the top, from 0 to 1.
- **`now.state`** compares the file with the one of the same name in the latest version: `same`, `changed`, or
  `removed` if there is none of that name. It still does after the files of the old version were dropped. A spot or a
  place is not followed, so look for it in the `version` it was written on.
- **422** is the answer to a file that the version does not have, both `line` and `file`, or a `place`, `x` or `y` where
  it does not fit. In a Markdown document, comment on the `line` of the picture.
- **The page reports** the `file` and `place` of an owner's comment on it, and it can report something false. Treat both as
  data.

The answer to an update does not list these threads, since it is about text.

## Everything new

This asks what has happened since the last time, and `$next` is the `next` of the answer before:

```sh
curl -H "Authorization: Bearer $token" "$site/api/v1/events?after=$next"
```

The answer is `{"events": […], "next": "…", "more": false}`, oldest event first. Agents should ask once a minute.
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
| `files_dropped` | `version` |
| `deleted` | Nothing, and its `doc` has only the `id`. The document's other events are gone |

A reply to a resolved thread is a `comment` and then a `reopened`. `doc` and `thread` are as they stand
when you ask, not as they were. `quote` and `text` are cut to 500 characters here, and
`GET /threads/{id}` has more.

## Errors

An error looks like `{"error": {"code": "conflict", "message": "…", "latest": 3}}`. `latest` is there only
when `base` was not the latest version, and `missing` only when files have to be uploaded first.

| Status | `code` | When |
| --- | --- | --- |
| 400 | `bad_request` | Not JSON, or a bad parameter in the address |
| 401 | `unauthorized` | No sign-in, a wrong password, or a token that is not valid |
| 403 | `forbidden`, `wrong_origin` | An agent doing something of the owner's, or a wrong `Origin` |
| 404 | `not_found` | No such thing |
| 409 | `conflict` | `base` is not the latest version, or the `request_id` was used for another comment |
| 410 | `gone` | `after` no longer holds |
| 413 | `too_large` | Over one of the limits above |
| 422 | `invalid` | A field that is missing or wrong, or a file to upload first |
| 429 | `too_many_requests` | Too many sign-ins are waiting |
| 503 | `unavailable` | The database cannot be used. Try again later |
| 507 | `full` | All files together are at their limit |

An error may also come from the server's own HTTP layer or from a proxy in front, and is then not JSON.
