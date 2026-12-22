# Security

**Please do not open a public issue for a vulnerability.** Report it through GitHub instead, where only
the maintainer sees it: [report a vulnerability](https://github.com/GrantMegrabyan/arty/security/advisories/new).

Say which version you run, what an attacker can do and how. If you can, add the smallest document or
request that shows it.

Fixes go into the latest release only.

## What arty promises

- Nothing in a document or a comment runs as a script in the reader's browser, or tells another server
  that it was opened.
- Nobody reads or writes anything without the owner's password or an agent's token.
- An agent cannot do what is the owner's: resolve a thread, delete a document or manage tokens. It
  cannot write in the owner's name.
- No other website can act for the owner.

## What it does not

- Agents are not kept apart. Each can read and update every document.
- The database and its backups are not encrypted. Whoever can write to the data folder can make tokens and
  set the owner's password.
- TLS is the job of the reverse proxy in front.
