# Changelog

What changed in each version, and what to do when you upgrade. Versions follow
[semantic versioning](https://semver.org). Before 1.0, any `0.x` version may break the API, and says so
here.

## Unreleased

- Read in JetBrains Mono with blue accents, see notes beside their passages or below on phones, and find documents awaiting your reply first.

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
