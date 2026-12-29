# Why arty is the way it is

## What it is for

Coding agents write design documents, research and reports, and somebody has to read them. arty gives
them one place, comfortable on a phone, where a comment on a paragraph gets an answer in the same thread.

It is for one person and any number of agents. The first version leaves out folders, editing in the
browser, public links, several people, notifications and
editing or deleting a comment. If you share with a team or by public links, look at
[Open Artifact](https://github.com/iBala/open-artifact) or [byagent](https://github.com/anup-a/byagent).
[jot](https://github.com/badlogic/jot) is a small Markdown editor with comments.

## The parts

| Piece | Choice | Why |
| --- | --- | --- |
| Database | SQLite, from the standard library | One file, no server |
| Markdown | `markdown-it-py` | It escapes raw HTML, refuses `javascript:` links and reports each block's source line, which comments hang on |
| Code colours | `Pygments` | Highlighting on the server, so the page needs no library |
| HTTP | `waitress`, calling a plain WSGI function | Python's documentation says its own `http.server` is not for production |
| Pages | Static HTML, CSS and JavaScript | No build step and no Node |

A Go binary would be slightly easier to install, but the container image closes that gap and Python is
easier for most people to read and change.

It is one process. TLS belongs to a reverse proxy in front, which does it better.

## One owner with a password

- **No mail server and no outside service** is needed for a password, and a phone's password manager
  fills it in. Passkeys would be nicer to use, but they need another library, are tied to one domain name
  and still need a way back in.
- **The owner is set from the server's terminal.** There is no setup page, so nobody can claim a new
  install before you do. The same command is the way back in. Whoever can run it can already read the
  database, so it gives nothing away.
- **`arty token` needs no password** for the same reason. A token says which agent is writing, and a new
  agent should not have to wait for a person. Over the network only the owner can make one.
- **Several people** would need invitations, roles and rules on who sees what. Every session and comment
  already names a row in `people`, so they can be added later without changing what is written.
- **Guessing is slow,** at one password a second. An attacker could keep the owner from signing in, but
  devices already signed in go on working.

## Who wrote what

An author is two columns, one for a person and one for an agent, and the database checks that exactly one
is set. The server fills it in from the cookie or the token, and no request has a field for it. So an
agent cannot write as a person.

Only the owner resolves a thread. An agent answers, and the owner decides whether that settles it. A
reply reopens a resolved thread, so that no answer goes unseen.

## How a comment stays with its text

A thread hangs on a block: a heading, paragraph, code block or table row. The name of a block is the line
it starts on. No two blocks start on the same line, and unlike a count of blocks that number survives a
change of Markdown library. A comment on selected text also keeps the exact words. See below.

Each new version is compared with the one before:

1. The same text keeps its thread, wherever it now is.
2. Similar text, with at least 60% of its words, has changed. The thread stays, and the reader sees the
   old text beside it. A wrong guess is therefore visible.
3. If nothing is similar, the text was removed. The thread moves to the end of the document and can still
   be answered.

### Exact words

A selection is a quote and two points. A point is the line of a block and an offset into the text the page shows of it. The
Markdown cannot give the offset, since `**` and link addresses are not on the screen. So the server renders the version, takes
the text of each block out of that HTML, and compares the words at the points with the quote the browser sent. It
stores its own words and not the browser's.

They are in a table of their own, `selections`, with one row for a thread that has them. The rows of older threads did
not change in the upgrade, and such a thread stays on its block. There was no way without a change to the database: the
quote and the points have to be kept, and no column was free for them.

In each new version arty looks for the words:

1. The block of the old version may have a partner in the new one: the same text, or the similar one from above. Inside
   that partner a comparison word by word says which words stayed. All selected words must be among them, in one
   piece. Selections over several blocks need all their blocks, still one after the other.
2. Otherwise it compares everything between the nearest two blocks that did not change, if at least 60% of the words there
   stayed. Paragraph breaks do not count, so a paragraph may be parted or joined with the next.
3. If that finds nothing, the words may have moved. They count as found if they and the unchanged words around them
   have at least 20 characters, and that text is in the old and in the new version exactly once. Paragraph breaks do not count
   here either.

- **A wrong highlight is worse than none.** If the text occurs more or less often than before and the words around it do not
  settle which one is meant, arty shows the thread as changed.
- **A word is the smallest unit.** With `10` selected, `100` or `10.5` is another word. Someone who selected part of a word loses
  the highlight when the rest of that word is edited. Scripts without spaces between words count each character.
- **Spaces at the ends of a selection** are kept in code, where indentation means something. In other text the browser leaves them
  out.
- **White space and Markdown do not count** when arty looks for the words, so wrapping lines anew or making a word bold loses nothing.
- **The last version that had the words is stored** with their place in it. If a later version brings them back, the
  highlight returns.

The page draws highlights with the browser's CSS Custom Highlight API and leaves the document's nodes alone. Links, copying and
the reader's own selection therefore work as without comments, and highlights can overlap. The highlight is not
a node, so arty looks up itself what is under a click, and takes the shortest of the texts there. A screen reader hears the quote in the
note and not the highlight. A browser without that API shows the threads and their quotes, without highlights.

A thread whose words changed stays at its block and marks no text. A comment that is only on pictures has no
words, and stays on the block.

### Files and spots

A comment on a page or a picture set names a file, and a place in it or a spot of the picture. The thread keeps the
hash of that file, so arty can say whether the latest version has the same one, also after the files of the old version
were dropped. A spot is not followed: on a changed picture it could be anywhere, so arty shows the mark only on the
same file and links to the version it was written on.

A picture in a Markdown document has no spots. Such a comment would need two states, one for its line and one for the
picture, and `now` has one.

Only deleting the document deletes a comment.

## Documents are untrusted

Even your own agents quote web pages, so a document or a comment may hold anything.

- **No script from a Markdown document runs.** Raw HTML is shown as text, and a strict content security policy
  backs that up. It also blocks inline styles, so the renderer writes classes instead.
- **Remote images become links.** Loading one would tell its server when you read, and from where.
- **No other website can post.** Each change made with the cookie needs an `Origin` header equal to
  `BASE_URL`. A `SameSite` cookie alone is not enough, since it trusts sibling subdomains.
- **A comment is not a command.** The [page for agents](agents.md) says so, and that approval for anything
  with consequences belongs elsewhere.

### A picture

A picture may be hostile whatever its name says: an SVG has scripts, and a PNG can be HTML inside. arty's own page
shows it, not a locked frame, so these apply:

- **Only an `<img>` shows one.** There an SVG runs no script and loads nothing, so it tells no server that it was
  opened. arty never puts an SVG into its page.
- **The address answers only an image,** by `Sec-Fetch-Dest`. Opened directly or in a new tab, it leads to the document.
  Chrome asks with `empty` when the owner saves a picture from the menu, and gets an attachment of no type.
- **Its own policy** counts if that ever fails: `sandbox` without scripts, and nothing from elsewhere. The type is the
  one of the name, with `nosniff`, so HTML called `a.png` stays a broken picture.
- **It needs the owner's cookie.** arty's page sends it, so there is no key in the address that could be passed on.
  `Cross-Origin-Resource-Policy` keeps out sites on a neighbouring address, which the cookie alone would let in.
- **The address names the file's hash.** An id can be used again after a deletion, and a tab that is still open must not
  show the pictures of the new document under the old title.
- **arty's policy did not change.** It allowed images from its own address before.
- **Only the document's own names count.** The server turns a name in the Markdown into an address, and the reader
  takes no other. A comment shows no files.

A picture that was saved is a file like any other. An SVG opened from the disk can run its scripts there, without any
of arty's rights.

### An HTML page

A page is a document of its own kind, and its scripts do run. It is hostile until shown otherwise, so all of this
applies at once:

- **The frame is a sandbox** without `allow-same-origin`, and the page's own response says so too. arty's
  cookie, storage and pages are out of reach, and so are the tab, pop-ups, dialogs and downloads.
- **The page's policy** allows inline code and the page's own files, and nothing from elsewhere: no requests,
  no frames, no sent forms. Only arty may frame it. arty's own policy lets its frames go nowhere but `/page/`.
- **`Connection-Allowlist`** stops what a policy misses: WebRTC, name lookups and early connections. Chrome
  has it since version 152.
- **arty tries the browser first.** Two hidden frames ask for two addresses in turn. The header of the
  first allows one and refuses the other, and the second frame has no such header. arty shows the page unasked only
  if every second request fails in the first frame and none in the second. A lost connection does not
  leave that pattern. Both frames also let WebRTC look for this computer's own address, and only the second may
  find it. In every other case arty asks, and the bar then warns.
- **The owner can answer for good,** for one browser. The answer is a cookie from the server and not in the browser's
  storage, because Safari deletes what a script stored after a week without a visit. No script can read it, and it holds an
  HMAC with the hash of the owner's password as its key, so nobody can make one up. Only the owner's session can ask for it,
  from arty's own address. A page has neither, and a token is refused. The cookie lasts 400 days, the longest that
  browsers allow. Reading a page does not renew it, or an answer still on its way could undo **Ask again**. It outlives signing out, and a new password ends it. The page then
  loads at once, while arty still tries the browser, and the bar's line goes if the browser holds the page after all.
- **The address has a key,** an HMAC over the document, the version, the hashes of its files and an end 12
  hours later, with a secret that is new at each start. The frame sends no cookie, so the key stands in for
  it. It opens the files of that one version.
- **A file is served only for its use,** by `Sec-Fetch-Dest`: HTML to a frame, a script to a script element, a
  picture to an image. Opened directly, each address leads to the document. This matters for SVG, which runs
  scripts when it is a document of its own. Every file also has all the headers of a page, `sandbox` included.
- **The API never says what a file is.** Text comes as plain text and the rest as an attachment of no type, both
  with `nosniff`. arty's own policy allows scripts from its address, and a file must not count as one.
- **A hash is no key.** An agent can publish a hash only if it uploaded the file, or if a version names it and so
  every agent can read it. The answer for any other hash is the same whether arty has the file or not.
- **The page cannot take the keyboard.** While the owner is in the comments, the frame is `inert`. If a page takes the
  focus even so, arty closes it, since it would otherwise get what is typed into the comment.
  The first click back on the page only ends this. Chrome 158 can lose a second click that comes before the browser
  has drawn the page again, and the next click works.
- **arty listens to one kind of message from the page,** which says its file and its `#` address, for a comment. See
  below. It sends the page none.

What is left: a page can draw a false sign-in, so the bar names the publisher and says that arty never asks
for a password there. It can keep the processor busy, and in Firefox send the tab back. A flaw in the browser's
sandbox would expose arty, against which a second address would help.

`localStorage` throws in a sandbox. arty adds a stand-in script to the HTML it serves, and the stored file
stays as it was sent. Tests run every attack in Chromium with the protections on and off, and some also from a
second HTML file and from a script file.

**What a page says about its place** is the one thing arty takes from it. The script that arty adds sends it, but the
page can send the same message with anything in it. So:

- Only the window of the frame is heard. Another tab that opened arty is not.
- The message must have exactly `arty`, `file` and `hash`. `file` must be an HTML file of this version. `hash` is empty, or
  `#` and up to 199 visible ASCII characters, which is how a browser writes every address. Hidden characters and ones that turn the
  direction of the text cannot be in it.
- arty remembers the last one and does nothing else with it. It reads that when the owner opens the comment dialog, and no
  later message changes the comment.
- The dialog shows it as text, with the words "The page says". The owner can leave it out.
- After 500 messages in a second, or 0.3 seconds spent on reading them, arty closes the page. What the owner was writing
  stays. In Firefox a page runs in the same thread as arty and can stop it with a loop just as well, and there arty does
  not notice how long a large message takes.

So a page can still name a wrong place among its own files. The version and the text of the comment are always the
owner's.

**Files are in the database,** each once under its SHA-256, so one backup holds everything. `uploads` says who
sent a file that no version of theirs names yet. The limit for all files is checked under SQLite's write lock,
so uploads at the same time cannot pass it together. It also counts what else the files take in the database:
a page for each, their names in every version, and the text for the search. The server looks for uploads older
than a day at its start, every hour and at each write.

## One feed for the agents

- **Agents ask, the server does not call.** An agent often runs where nothing can reach it. One request
  covers all documents, and costs almost nothing when there is nothing new.
- **Events are numbered under SQLite's write lock,** so they never appear out of order, and an agent that
  remembers the last number misses none.
- **A restore ends every cursor.** The numbers of a restored database are used again for other events, and
  an agent with an old number would miss them without a word. So a restore changes a random string that is
  part of the cursor, and the agent is told to start again.
- **Every write can be repeated.** Publishing the same text again changes nothing, and a comment carries
  an id chosen by the sender. An agent whose connection breaks can simply send again.

## Live pages

Visible tabs check the same feed every two seconds. Each request finishes promptly, leaving
the fixed pool of HTTP workers free between checks. A tab checks again when it becomes visible,
backs off after errors and stops on sign-out. It takes the cursor before loading the page,
so a write during loading will still be seen.

When a document changes, the page fetches its discussions without rendering the whole document.
It keeps the passage and existing comments in place and adds new replies. A publication offers
a link to the new version. Only the reader knows when it is safe to move on, particularly if
a passage has been removed. Threads on new passages are available in that version.

## The image

It runs as an ordinary user with no capabilities, and the only things it writes to are its volume and a
temporary folder. Nothing in it is secret, and there is no secret to configure: the password and the
tokens are kept in the database, as hashes.

`compose.yml` publishes the port on `127.0.0.1` only. The sign-in cookie needs `https` everywhere but on
`localhost`, so a port open to the network would be of no use without a proxy.

There is no package on PyPI, which would be a second channel to maintain.

## Reading and replying

The Folio layout gives the document a column of up to 684 pixels, about 76 characters
at 15 pixels. On a phone the text is 14 pixels and fields use at least 16 pixels.
From 1140 pixels wide, notes use a 320 pixel margin. They start beside their passage
and move down to clear earlier discussions. In narrower windows each group follows
its passage, including individual table rows. Long discussions scroll inside the open
note. When the passage and note would be too far apart, the editor stays on screen.

Documents awaiting an answer come first among the pages loaded so far. Within each
group the server’s order is kept. Loading another page regroups the combined list.

The three Latin subsets of JetBrains Mono 2.304 (regular, italic and bold) ship
with their SIL Open Font License in `site/fonts`. Other characters fall back to
system monospace fonts. Only rendered code blocks use ligatures. Font URLs are
cached for a year, so change the filenames when replacing the files.

## Themes

The blocking `site/theme.js` script chooses the theme before CSS loads. To add a fixed theme,
add its key and label to `choices`, then copy a flavour block in `site/style.css`. Use the
same key in `data-theme`, set `color-scheme` and fill in the colour properties. Check text
on shaded surfaces as well as the page background. Latte’s extra rules below the palette
blocks show how to handle colours that only meet contrast on Base.

We use the [Catppuccin palette](https://github.com/catppuccin/palette)
with Blue for actions (slightly darker in Latte for contrast) and the [style guide](https://github.com/catppuccin/catppuccin/blob/main/docs/style-guide.md)
as a starting point, with adjustments for contrast.
