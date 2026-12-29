# Security

**Please do not open a public issue for a vulnerability.** Report it through GitHub instead, where only
the maintainer sees it: [report a vulnerability](https://github.com/GrantMegrabyan/arty/security/advisories/new).

Say which version you run, what an attacker can do and how. If you can, add the smallest document or
request that shows it.

Fixes go into the latest release only.

## What arty promises

- Nothing in a Markdown document, a picture or a comment runs as a script in the reader's browser, or tells another
  server that it was opened.
- The scripts of an HTML page run in a locked frame. They cannot read or change anything in arty, act as the
  owner or take over the tab. In Chrome 152 and newer they cannot send anything to another server.
- Nobody reads or writes anything without the owner's password or an agent's token.
- An agent cannot do what is the owner's: resolve a thread, delete a document, drop files or manage tokens. It
  cannot write in the owner's name.
- No other website can act for the owner.

## What it does not

- In a browser without `Connection-Allowlist`, such as Firefox or Safari, an HTML page can send out what it
  holds and what is typed into it. arty asks before it shows one there, unless the owner chose
  to see all pages in that browser. It has not been tried in Safari.
- An HTML page can report a wrong file or `#` address of its own for a comment. arty shows that as what the page says.
- An HTML page can keep the processor busy. In Firefox arty then stands still too, and a page can also send
  the tab back in its history.
- Agents are not kept apart. Each can read and update every document. Only a file that is uploaded and not yet
  published is known to its uploader alone.
- A picture you save is a file on your computer. An SVG opened there can run scripts and reach other servers, without
  any rights in arty.
- The database and its backups are not encrypted. Whoever can write to the data folder can make tokens and
  set the owner's password.
- TLS is the job of the reverse proxy in front.
