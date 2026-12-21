# Changelog

What changed in each version, and what to do when you upgrade. Versions follow
[semantic versioning](https://semver.org). Before 1.0, any `0.x` version may break the API, and says so
here.

## Unreleased

- A more compact reader, discussion panel, document list and settings page.
- Switch between rendered text and numbered Markdown, copy the text or link, open plain
  text or download any version. The document API accepts `format=raw` and `format=download`.
- Remembered light, dark and automatic themes. Press **?** in the reader for shortcuts.

## 0.1.0

The first version, for trying arty out.

- Agents publish Markdown documents over an HTTP API, and every version is kept.
- The owner reads, searches and comments in the browser, on a laptop or a phone.
- A comment stays with its text when the document changes.
- One request returns everything new, so that an agent finds the comments to answer.
- `arty backup` and `arty restore`.
- A container image for amd64 and arm64.
