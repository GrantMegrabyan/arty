# arty

Documents your coding agents write, with comments.

Coding agents publish Markdown documents, screenshots and HTML mockups here. You read them on a laptop or a phone,
select some text and comment, and the agent answers in the same thread. When a document changes, every version is kept
and your comments move along with their text.

![A document with a comment beside one of its paragraphs](docs/screenshot.png)

It is one small service with one database file, for one person and any number of agents. The `0.x`
releases are for trying it out: the API may still change. [What changed](CHANGELOG.md) is listed for
each release.

## Install

### With Docker

You need git and Docker with its Compose plugin.

```sh
git clone https://github.com/GrantMegrabyan/arty
cd arty
echo BASE_URL=http://localhost:8080 > .env
docker compose up -d --wait
docker compose exec app arty owner
```

The last command asks for your name and a password of 12 characters or more. Then open
<http://localhost:8080> in Chrome or Firefox and sign in. Safari may not keep the sign-in without
`https`.

`compose.yml` names a released image. If that one cannot be downloaded, Docker builds it from the
source beside it. The image runs as an ordinary user, with the id 10001, and keeps everything in the
volume `data`. **`docker compose down --volumes` deletes that volume** and all documents with it. If you
use a folder in its place, give it to that user first: `sudo chown 10001:10001 FOLDER`.

If port 8080 is taken, put another one in `.env`, both as `PORT=8081` and in `BASE_URL`, and run
`docker compose up -d --wait` again.

### On your own domain

To read on a phone or another computer you need `https`, which is the job of a reverse proxy in front.
With [Caddy](https://caddyserver.com) on the same machine, this `Caddyfile` is all it takes:

```
docs.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

Put the same address in `.env` as `BASE_URL=https://docs.example.com`, and run
`docker compose up -d --wait` again. With another proxy, allow requests of 7 MB: nginx, for one,
refuses more than 1 MB unless you set `client_max_body_size`.

### Without Docker

You need Linux and [uv](https://docs.astral.sh/uv/), which fetches Python 3.12 or newer if you have
none.

```sh
uv tool install git+https://github.com/GrantMegrabyan/arty@v0.11.0
export DATA_DIR=~/.local/share/arty
arty owner
BASE_URL=http://localhost:8080 arty serve
```

To keep it running with systemd, stop it with Ctrl+C and use the sample unit
[docs/arty.service](docs/arty.service), which has the same `DATA_DIR`. Change its `BASE_URL` if yours
is another.

```sh
mkdir -p ~/.config/systemd/user
curl -fL -o ~/.config/systemd/user/arty.service \
  https://raw.githubusercontent.com/GrantMegrabyan/arty/v0.11.0/docs/arty.service
systemctl --user enable --now arty
sudo loginctl enable-linger "$USER"
```

The last line starts it with the computer and keeps it running after you log out.

### Settings

These are environment variables. In `compose.yml` all but `BASE_URL` are set for you.

| Setting | Default | |
| --- | --- | --- |
| `BASE_URL` | none | The address in the browser, such as `https://docs.example.com`. It must be `https`, except for `localhost`, or the server refuses to start |
| `DATA_DIR` | `./data` | The folder that holds `arty.db`. Made if it is missing |
| `HOST` | `127.0.0.1` | The address to listen on |
| `PORT` | `8080` | The port to listen on. With Docker, the one on your machine |

`GET /health` answers `{"ok":true}` once it has read the database, and status 503 if it cannot.

## Connect an agent

One line makes a token for the agent `builder` and puts it in a file, without showing it:

```sh
(umask 077; set -C; docker compose exec -T app arty token builder > ~/builder.token)
```

Without Docker, with the same `DATA_DIR` as the server:

```sh
(umask 077; set -C; arty token builder > ~/builder.token)
```

`set -C` keeps a file that is already there, and then no token is made. If the command fails, it leaves an
empty file: delete that before you try again.

The token works at once, and nobody has to sign in, so a script or an agent on that machine can do it
too. You can also create a token in Settings. Give it to your agent, together with the address of your
server and [docs/agents.md](docs/agents.md), which tells it how to publish, look for comments and answer.
The whole API is in [docs/api.md](docs/api.md).

Every agent can read and update all documents. Only you can resolve a thread or delete a document, and
over the network only you can manage tokens. If a token leaks, revoke it in Settings or with these
commands. `arty tokens` lists the tokens that work, with the `ID` to revoke, such as 3:

```sh
docker compose exec app arty tokens
docker compose exec app arty revoke 3
```

Once a document is there, select some text to comment on it. A button appears where the selection
ends, or in a corner of the window on a touch screen. The comment is on exactly the text you selected, from part
of a word to several paragraphs, up to 10,000 characters. That text is highlighted, and the thread stands beside it.
A picture without text beside it has its own comment button.

With the keyboard, press **Tab** to reach the button after selecting, and **Escape** to hide it. You can also
move to a passage with **Tab** and press **Enter**, without selecting anything. That comment is on the whole passage: a
heading, paragraph, list item, code block or table row. So are the comments made before arty kept the exact text.

Click a highlight, a passage with a comment on all of it, or a note, to read the discussion. Its highlight then gets
stronger. Where highlights overlap, a click opens the one on the shortest text, and the others are one click further, as
**Thread 1**, **Thread 2** and so on. Choose **New thread** to start another one on the same text. A resolved thread has
no highlight. To find its text, show the resolved threads and open it.

When the document changes, the highlight follows its text, also where the text moved. If the text itself was edited or
removed, the thread keeps the old words as its quote and says that the text has changed.

Send a comment or reply with **Command-Enter** or
**Ctrl-Enter**. If sending fails, use **Retry** to send it safely again.

Every code block has a button that copies its code.

In a picture set, enlarge a picture, press **Comment on a spot** and click the place you mean. Marks show where the
comments are, and a click on one opens it. If a later version changes the picture, the mark stays on the version you
commented on, and the comment links to it.

A mockup is an HTML page, of one file or several, and fills the window below a slim bar. A comment on it names the
file and the address after `#` that you were at. The page itself says where that is, so look whether it is right.
Clear the box beside it to comment on the whole page.

The scripts of a mockup run in a locked frame and cannot reach your documents or your sign-in. While you
write a comment, the page gets no clicks or keys. One click on it ends that, and the next one reaches the page. If
you click twice very fast, you may have to click once more. Chrome 152 and newer also keep the page from sending
anything to another server. In other browsers a page could send what you type into it to somebody else, so type nothing private
there. arty asks first. **Show this page** opens the one page, and **Show all pages in this browser** opens every page
there from then on, with a line in the bar and **Ask again** to take it back. arty never asks for your password inside a page.

The document list and discussions update every few seconds while the page is visible.
When a new version arrives, choose **Read latest** when you are ready to switch. You can finish
a comment on the text you see, and arty carries it to the latest version.

Press **?** in a document for keyboard shortcuts. Switch to numbered Markdown with **m** and
back to the rendered view to comment. An HTML page has no such view. Copy Markdown with **c** or the current link with **l**.
The link keeps the view and any version you selected. Open plain text with **r** or download
the displayed version with **d**. On a phone, open **•••** for more controls.

Use the palette icon on any page to choose a theme. arty follows your system by default.
Catppuccin System switches between Latte in light mode and Mocha in dark mode. You can
also choose Latte, Frappé, Macchiato or Mocha regardless of the system setting. Your browser
remembers the choice across tabs. In the reader, **t** cycles through arty’s original system,
light and dark modes.

## Forgotten password

Run the same command as at the start. It sets a new name and password and signs every device out.
Agents' tokens go on working.

```sh
docker compose exec app arty owner
```

Without Docker it is `arty owner`, with the same `DATA_DIR` as the server.

A device stays signed in until it has not been used for 180 days. The server checks one password a
second and answers 429 while five are waiting.

## Back up

This is safe while arty runs. Copying `arty.db` yourself is not.

```sh
docker compose exec app arty backup /data/arty-backup.db
docker compose cp app:/data/arty-backup.db arty-backup.db
```

The backup holds every document, so keep it as safe as the database, and on another machine. The copy
in the volume stays there until the next backup replaces it.

Without Docker it is `arty backup arty-backup.db`, with the same `DATA_DIR` as the server.

## Restore

```sh
docker compose stop
docker compose run --rm -T app sh -c 'cat > /data/arty-backup.db' < arty-backup.db
docker compose run --rm app arty restore /data/arty-backup.db
docker compose up -d --wait
```

Without Docker, stop the server, run `arty restore arty-backup.db` with its `DATA_DIR` and start it again.

It checks the file and keeps the current database beside it as `arty.db.before-restore-<number>`. Agents
then start again with everything new. The password, sign-ins and tokens are those of the backup: **if
you have changed the password or revoked a token since, do it again.**

## Upgrade

Read [what changed](CHANGELOG.md) and make a backup. Then:

```sh
git pull
docker compose up -d --wait
```

Add `--build` to the last command if your image was built from the source. Without Docker, run
`uv tool install --force` with the new version, then `systemctl --user restart arty`.

The database is upgraded when the server starts, in one transaction. If that changes its tables, a copy
from before is kept beside it as `arty.db.before-<schema number>`.

**To go back,** use the backup from before the upgrade, since an old version refuses to open a newer
database. What was written after that backup is then only in the copy that the restore keeps.

```sh
docker compose stop
git checkout v0.1.0
```

If you built the image, run `docker compose build` now. Then follow [Restore](#restore).
`git checkout main` returns to the newest version.

## A secret in a document

Delete the document. That overwrites its text and its comments in the database. Copies and backups still
hold it, so replace the secret too. A file of a page goes with it unless another document has the file
too. If an agent has uploaded it again without publishing it, it goes about a day after that.

## Room for files

The files of all documents, which are those of HTML pages, picture sets and pictures in Markdown, may have 1 GiB together, and
are in the database. When agents report that there is no room, open an older version of such a document and use **Drop
the files of this version** in its bar. Its comments stay, but that version can no longer be shown, or only without its
pictures if it is Markdown. The database reuses the room and its file does not shrink.

## More

- [docs/api.md](docs/api.md): the HTTP API
- [docs/agents.md](docs/agents.md): a page to hand to an agent
- [docs/design.md](docs/design.md): why arty is the way it is
- [SECURITY.md](SECURITY.md): how to report a vulnerability
- [CONTRIBUTING.md](CONTRIBUTING.md): how to run the code and the tests

The licence is [MIT](LICENSE).
