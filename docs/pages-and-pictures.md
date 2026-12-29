# Plan: HTML pages and pictures

All four steps are built: [one HTML file](api.md#an-html-page), [several](api.md#a-page-of-several-files), pictures
[in Markdown](api.md#pictures-in-markdown) and [in sets](api.md#a-picture-set), and
[comments on a file, a place or a spot](api.md#on-a-file-a-place-or-a-spot). Agents should be able to show mockups and
screenshots. [No script from a Markdown document runs](design.md#documents-are-untrusted). A page is a new
kind of document whose scripts run in a locked frame.

Building step 1 changed three things. The test frame's allowlist is not empty: it allows one address and refuses another, and a
second frame has none, so that a request that fails for another reason does not count as proof. The key also covers the
hashes of the files, because an id can be used again after a deletion. And a page
could take the keyboard while the owner wrote a comment. [design.md](design.md#an-html-page) says what arty
does about it.

Building step 2 changed four more. A table `uploads` says who sent a file, since a hash alone would otherwise
let an agent read what another has not published. A page cannot load its own `json` files, because browsers
count that as a connection, and `connect-src` stays `'none'`. The 1 GiB also counts what else the files take
in the database, or many small files, names or searched texts could fill the disk. And dropping the files of a
version is an event in the feed.

Building step 3 settled what this plan left open. arty's own page shows the pictures, so they are not at `/page/` with a
key but at `/picture/`, which needs the owner's cookie. The database did not change. arty reads from the feed
whether the owner dropped the pictures of a Markdown version. In a set another order is a new version.
[design.md](design.md#a-picture) says what keeps a hostile picture harmless.

Building step 4 changed five. `threads` also has `file_hash`, because dropping the files of a version deletes the hash that
`now` compares. `hash` allows only visible ASCII characters, since a browser writes no others and some hidden ones
could mislead. arty closes a page that sends too many messages. A picture in Markdown has no spots, only
comments on its line. And a place is in an HTML file only, and a spot in a picture set only.
[design.md](design.md#an-html-page) says why.

## What keeps a page locked in

A page may hold anything. All of these apply at once:

1. **A sandboxed frame.** `sandbox="allow-scripts allow-forms"`, never `allow-same-origin`. arty's cookie,
   storage and pages are then out of reach.
2. **A policy on the page's own response.** It allows inline code and the page's own files. `connect-src`,
   `form-action` and `frame-src` are `'none'`, `sandbox` is the same, and `frame-ancestors BASE_URL` keeps other
   sites from embedding it. It names full addresses:
   [Safari had a fault with `'self'` in a sandbox](https://bugs.webkit.org/show_bug.cgi?id=223848).
3. **`frame-src BASE_URL/page/` on arty's pages.** Otherwise a page could send data by moving its frame.
   arty's own policy changes only here.
4. **`Connection-Allowlist: (response-origin)`** on the page. It covers what the policy misses: WebRTC,
   name lookups and early connections.
5. **An address with a key.** Files are at `/page/{key}/{name}`. The key is an HMAC over document,
   version and a 12-hour expiry, with a secret new at each start. It stands in for the cookie, which a
   sandboxed page's requests lack, and opens only that version's files. They are sent with
   `Access-Control-Allow-Origin: *`, which modules and fonts need in a sandbox.

We tried 44 attacks with a signed-in owner, some setups also after a real click. Without protection all
worked except speculation rules, which proves nothing.

| Setup | Read, write or act as the owner | Take over the tab, pop-ups, downloads | Send data out |
| --- | --- | --- | --- |
| Another address alone | Stopped | Work | Works |
| Sandbox alone | Stopped | Stopped | Works |
| Policy alone (2 without `sandbox`, and 3) | arty's page can be read and changed | Work | WebRTC, lookups, early connections |
| 1, 2, 3 and 5 | Stopped | Stopped | WebRTC, lookups, early connections |
| All five, Chrome 158 | Stopped | Stopped | Stopped |

**Safari was not tried.** It has [no announced support](https://github.com/WebKit/standards-positions/issues/583)
for 4, so expect the fourth row, as Firefox 162 showed for WebRTC. Run the attacks there first.

**What is left:**

- Without 4, a hostile page can send out its content and what you type. A second address changes nothing. So in
  such a browser arty says this and loads the page only when you press **Show this page**. The bar then
  says "Do not type anything private into this page". **Show all pages in this browser** answers for good, and
  [design.md](design.md#an-html-page) says how that is kept. arty trusts a browser only if a test frame,
  `/page/check/index.html` with an empty allowlist, is refused a request that arty itself can make. That told
  Chrome from Firefox.
- A page can draw a false sign-in. The bar above it names the publisher and says that arty never asks for a
  password there.
- A flaw in the browser's sandbox would expose arty. A second address would be a further wall,
  but costs every user a name and a certificate. It can be added later.
- A page can keep the processor busy or, in Firefox, send the tab back.

**Messages from the frame.** arty takes one kind and ignores all others. `event.source` must be the
frame's own window, since the origin is only `"null"`. The data must be
`{arty: "place", file, hash}` and nothing more: `file` is a name in this version, and `hash` is empty or
starts with `#`, has at most 200 characters and no control characters. arty only shows the last one
as text in the comment dialog. It sends the page no messages. The test frame's answer is
checked the same way.

**Opened directly,** a `/page/` address redirects to the document in arty. HTML is served only when
`Sec-Fetch-Dest` is `iframe`; an old browser without it shows nothing.

**Inside a page:**

| Works | Does not |
| --- | --- |
| Inline and own scripts, modules, styles, fonts, pictures | Anything from another server, such as web fonts |
| Links between files, `#` addresses | Frames of its files, links to other sites, pop-ups, `alert`, downloads |
| Forms handled by a script | Forms sent to a server, `fetch` |
| `localStorage`, in memory until the next page load | Data kept between loads |

`localStorage` throws in a sandbox, so arty adds a stand-in script to the HTML it serves, not to the stored file.

## Publishing

`PUT /docs/{id}` gets the field `files`. With `index.html` the document is a page, with only pictures
a picture set, and beside `markdown` it holds that document's pictures. A document keeps its kind. `base`,
versions, the 409, safe repeats, tokens and events work as today.

One HTML file is sent as text:

```sh
jq -n --rawfile page mockup.html '{title: "Settings", files: {"index.html": $page}, base: 0}' |
  curl -X PUT -H "Authorization: Bearer $token" --json @- $site/api/v1/docs/settings
```

Other files are first uploaded under their SHA-256, each only once:

```sh
hash=$(sha256sum app.js | cut -d' ' -f1)
curl -X PUT -H "Authorization: Bearer $token" -H "Content-Type: application/octet-stream" \
  --data-binary @app.js $site/api/v1/files/$hash
jq -n --rawfile page index.html --arg hash $hash '{title: "Settings", base: 1,
    files: {"index.html": $page, "js/app.js": {sha256: $hash}}}' |
  curl -X PUT -H "Authorization: Bearer $token" --json @- $site/api/v1/docs/settings
```

Text and hashes can be mixed. A picture set is the same call with only pictures:

```json
{"title": "Before and after", "base": 0,
 "files": {"before.png": {"sha256": "…"}, "after.png": {"sha256": "…"}}}
```

- **Names** are `a-z`, `0-9`, `.`, `_` and `-`, with `/` for folders. The ending sets the type: `html`, `css`, `js`,
  `json`, `svg`, `png`, `jpg`, `webp`, `gif`, `woff2`.
- **Limits:** 1 MiB for HTML sent as text, 5 MiB for an uploaded file, 100 files and 30 MiB for a version, 1 GiB for all
  files. All fit today's 7 MB.
- **Reading:** `GET /docs/{id}` lists `files` with their hashes, and gives the owner a `page_url`.
  `?format=raw&file=index.html` returns a file as plain text or an attachment, never as a page.

## Pictures

In Markdown, `![Before](before.png)` shows the file of that name. Other addresses stay as they are.

A picture set opens as a grid, in the order sent. A click enlarges one. Arrow keys
swap pictures in place, so a difference shows as a jump. Two can stand side by side.

## Comments

1. **On the whole document,** as today.
2. **On a file and its state.** The added script reports the file and `#` address. The dialog shows both, as
   the page could lie.
3. **On a spot of a picture,** as fractions of its width and height.

The agent gets them in `written_on`:

```json
{"version": 2, "line": null, "quote": null, "file": "b.html", "place": "#settings", "x": null, "y": null}
```

`now` compares the file with the latest version by hash: `same`, `changed` or `removed`. A spot is not
followed: arty links to the version commented on.

## Reading

The page gets the full width of the window, also on a phone, below a bar of about 36 pixels. Comments open
over it in a 320 pixel panel. Full screen keeps the bar. A page follows the computer's light or dark setting,
not arty's theme.

## Storage

Files go in the database, so one backup still holds everything.

| Table | Change |
| --- | --- |
| `files` | New: `hash` (key), `data`, `created_at` |
| `version_files` | New: `doc_id`, `n`, `name`, `hash`, `position` |
| `uploads` | New in step 2: `hash`, `person_id`, `agent_id`, `created_at` |
| `docs` | In step 2: `search_bytes`, 0 for Markdown |
| `versions` | `kind`, `markdown` unless said otherwise. A page has empty `markdown` |
| `threads` | In step 4: `file`, `file_hash`, `place`, `x`, `y`, all may be null |

Backups grow with the files. A folder beside the database would need a second, matching backup.

Only uploads that no version names within a day are removed unasked. The owner can drop an old version's
files, and its row and comments stay. The database reuses the space.

**Going back** to the version before step 1: it refuses the newer database and does not start. Restoring the
copy the upgrade left, `arty.db.before-5`, worked when we tried it. What was written since is then only in
`arty.db.before-restore-1`. Step 4 changed the schema again.

## Steps

Each step is a release. Sizes are lines of code and of tests.

1. **One HTML file.** `files` with `index.html` as text, the locked frame, the bar, full screen, comments on
   the whole. The attacks become tests. Markdown rendering is untouched. 300 and 250.
2. **Several files.** Uploads, limits, removal of unused uploads, dropping an old version's files. 250 and 250.
3. **Pictures** in Markdown, and picture sets. 250 and 150.
4. **Comments on a file, a state and a spot.** 250 and 200.

## What stays out

A second address, outside servers, zip files, video, public links, pages inside Markdown, comments
on an element of a page, and marking differences between pictures.

Ideas: [Open Artifact](https://github.com/iBala/open-artifact) and
[byagent](https://github.com/anup-a/byagent).
