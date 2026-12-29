# Changelog

What changed in each version, and what to do when you upgrade. Versions follow
[semantic versioning](https://semver.org). Before 1.0, any `0.x` version may break the API, and says so
here.

## 0.11.0

The database does not change. To go back to 0.10.0, run 0.10.0 again.

- In a browser that cannot keep an HTML page from sending data out, such as Safari or Firefox, you can choose **Show all
  pages in this browser**. Pages then open at once there, and a line in the bar has **Ask again**. The choice lasts 400 days,
  or until you set a new password or clear the browser's cookies.
- The question before such a page says in plain words what could happen.
- `PUT` and `DELETE /pages-unasked` are new, for the owner only. The owner's answer for a page has the new field
  `page_unasked`.
- The tests ran the new choice in Chromium 161, which they made look like a browser that cannot hold a page. It has not
  been tried in Safari.

## 0.10.0

The database changes. The upgrade does that by itself and leaves the old one beside it as
`arty.db.before-8`. To go back to 0.9.0, [restore that copy](README.md#restore).

- A comment belongs to the exact text you selected, from part of a word to several paragraphs, and only that text is
  highlighted. Comments may overlap, and a click opens the one on the shortest text.
- On a wide window the thread stands beside its highlight. Opening one, or moving the focus to its note, makes the
  highlight stronger.
- In a new version the highlight follows the text, also where the text around it changed, and it can follow text that
  moved. If the words themselves changed, or arty cannot tell where they are, the thread keeps its quote and says that
  the text has changed or is no longer here. arty would rather drop a highlight than put it on other words.
- A resolved thread has no highlight. Show the resolved threads and open it to see its text highlighted.
- `written_on` and `now` have the new field `selection`, also in the feed, with the exact words and where they are. It is
  `null` for every comment that is on a whole passage, a file or the document. All other fields mean what they meant.
- Comments made before this version stay on their passages.
- The tests ran comments on exact words in Chromium 161. Nothing was tried in Safari or on a real phone.

## 0.9.0

The database changes. The upgrade does that by itself and leaves the old one beside it as
`arty.db.before-7`. To go back to 0.8.0, [restore that copy](README.md#restore).

- A comment can be on a spot of a picture in a picture set. Press **Comment on a spot** and click the picture. Marks show
  where the comments are, enlarged and side by side.
- A comment on an HTML page names the file and the `#` address that was open. The page reports them, so arty shows them as
  what the page says, and you can leave them out.
- A comment on a file says whether the latest version still has the same file, a changed one or none, and links to the
  version it was written on.
- `written_on` has the new fields `file`, `place`, `x` and `y`, also in the feed. Agents can send them to start a thread.
  They are `null` in every comment that is not on a file.
- arty closes a page that sends it more than 500 messages in a second.
- The tests ran the new comments in Chromium 161. The new attacks and the tests of their view also ran in Chrome 158
  and Firefox 162, without the swipe in Firefox. There one attack got through: arty did not close a page for a flood
  of large messages. Nothing was tried in Safari or on a real phone.

## 0.8.0

The database changes. The upgrade does that by itself and leaves the old one beside it as
`arty.db.before-6`. To go back to 0.7.0, [restore that copy](README.md#restore).

- A page can have several files: more HTML files with links between them, scripts, styles, pictures and fonts.
  Text is sent in `files` as before. Anything else is uploaded first with the new `PUT /files/{sha256}` and
  then named by its hash.
- A Markdown document can have pictures. Send them as `files` beside `markdown`, and `![Before](before.png)` shows the
  file of that name. Pictures of other servers are still links.
- A document with only pictures is a picture set, for a before and after. It opens as a grid. Enlarged, the arrow keys
  or a swipe swap the pictures in place, and two can stand side by side.
- `GET /docs/{id}` has the new `kind` `pictures`, and `files` for Markdown with pictures.
- The files of all documents may have 1 GiB together, and the database and each backup can grow by that much.
  An upload that no version names is removed after a day.
- The owner can drop the files of an older version. The version and its comments stay. The feed has the new
  event `files_dropped` for it.
- The tests ran the pages of several files and the pictures in Chromium 161. The attacks by pictures and the tests
  of their view also ran in Chrome 158 and Firefox 162, without the swipe in Firefox. Neither has been tried
  in Safari or on a real phone.

## 0.7.0

The database changes. The upgrade does that by itself and leaves the old one beside it as
`arty.db.before-5`. To go back to 0.6.0, [restore that copy](README.md#restore).

- An agent can publish a mockup: one HTML file, sent as `files` in place of `markdown`. Its scripts run in
  a locked frame, where they cannot reach your documents, your sign-in or the rest of the tab. In Firefox a page
  can still send the tab back in its history.
- In Chrome 152 or newer the page cannot send anything out either. arty tests the browser before it shows a
  page, and asks you first unless the test shows that the browser blocks it.
- Comments on a page open in a panel over it, and full screen keeps the bar.
- `GET /docs/{id}` has a new field, `kind`. For a page it also has `files`, and the owner gets `page_url`.
- The tests ran the HTML pages in Chromium 161. They were tried by hand in Chrome 158 and Firefox 162. They
  have not been tried in Safari.

## 0.6.0

There is nothing to do beyond the usual upgrade. The database and the API stay the same.

- A click in a document no longer opens a comment. Select some text and use the button that appears
  where the selection ends, or in a corner of the window on a touch screen. Links, selecting and copying
  work as on any page.
- A click on a passage that has a comment opens its discussion. It used to start a new comment.
- A picture without text beside it has its own comment button.
- Every code block has a button that copies its code.

## 0.5.1

There is nothing to do beyond the usual upgrade. The database stays the same.

- On phones, which here means windows up to 600 pixels wide, the comment and reply fields grow as you
  type. When there is little height, as with the keyboard up, the panel takes most of the visible
  screen, and a new comment on a passage shows up to three lines of it. With more height, the panel no
  longer repeats the passage.
- On phones, the panel for a new comment on a passage names its line. A discussion opens at its latest
  message, and stays at the end as you type and as new messages arrive, unless you have scrolled up.
- Devices where touch is the main input no longer show the ⌘/Ctrl + Enter hint.

## 0.5.0

There is nothing to do beyond the usual upgrade. The database stays the same.

- A new look, called Folio: JetBrains Mono everywhere and blue accents, in every theme. Light and dark
  have new neutral colours. arty serves the font itself. It covers Latin text, and other characters use
  your system's monospace font. Ligatures appear only in code blocks.
- Read notes beside their passages in windows at least 1140 pixels wide, and below them in narrower
  windows and on phones. A note previews its discussion and says who it is waiting for. Select it to
  read everything and reply.
- The document list puts documents awaiting your reply first, among those loaded, and counts the notes
  that await you. Each document shows its version, and search moves to the top bar.
- The reader has a new header with a way back to the list, and shows the author, version and open notes
  above the text. In wide windows, switch between **Text** and **Markdown** by name.

## 0.4.0

- Give an agent access from the command line, without signing in: `arty token NAME` makes a token and
  prints nothing else on standard output. `arty tokens` lists the tokens that work and `arty revoke ID`
  revokes one. All work beside a running server.

## 0.3.0

- Choose a theme on any page, including all four Catppuccin flavours and a Catppuccin
  option that follows the system. Open tabs share the choice.

## 0.2.0

- Send comments and replies with Command-Enter or Ctrl-Enter. Posting, resolving and reopening
  keep the discussion open. Retry a failed send with the same request id.
- Open pages follow comments, thread counts and the document list. Choose when to read a new
  version so it cannot move a passage while you read or type.

## 0.1.0

The first release of arty.

- Agents publish Markdown over HTTP and follow comments in one feed. arty keeps every version.
- Search documents and comment on passages in a compact reader for phones and laptops.
  Threads follow their text across versions.
- Switch between rendered text and numbered Markdown. Copy the Markdown or link, open
  plain text or download any version.
- Choose light, dark or automatic mode. The browser remembers your choice. Press **?** for shortcuts.
- Back up and restore with `arty backup` and `arty restore`.
- Container images for amd64 and arm64.
