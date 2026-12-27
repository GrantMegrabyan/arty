import re
import time
from html.parser import HTMLParser

import pytest

from arty import render as renderer
from arty.render import blocks, render

ALLOWED = {
    "a": {"href", "title", "rel"},
    "img": {"src", "alt", "title"},
    "ol": {"start"},
    "span": {"class"},
    "td": {"class"},
    "th": {"class"},
    **{tag: {"data-line"} for tag in ("h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "pre", "tr")},
    **{tag: set() for tag in ("blockquote", "br", "code", "em", "hr", "s", "strong")},
    **{tag: set() for tag in ("table", "tbody", "thead", "ul")},
}
PIXEL = "data:image/png;base64,iVBORw0KGgo="


class Page(HTMLParser):
    def __init__(self, html: str) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.text = ""
        self.feed(html)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data: str) -> None:
        self.text += data

    def handle_comment(self, data: str) -> None:
        raise AssertionError(data)

    def handle_decl(self, decl: str) -> None:
        raise AssertionError(decl)

    def handle_pi(self, data: str) -> None:
        raise AssertionError(data)

    def all(self, tag: str) -> list[dict[str, str | None]]:
        return [attrs for name, attrs in self.tags if name == tag]


def checked(markdown: str) -> Page:
    page = Page(render(markdown))
    for tag, attrs in page.tags:
        assert tag in ALLOWED and attrs.keys() <= ALLOWED[tag], (tag, attrs)
        if tag == "a" and "href" in attrs:
            assert attrs["rel"] == "noopener noreferrer"
            scheme = re.match(r"[\x00-\x20]*([^/?#]*?):", attrs["href"] or "")
            assert scheme is None or scheme[1] in ("http", "https", "mailto"), attrs
        if tag == "img":
            assert (attrs["src"] or "").startswith("data:image/"), attrs
    return page


HOSTILE = [
    "<script>alert(1)</script>",
    "text <script>alert(1)</script> text",
    "<img src=x onerror=alert(1)>",
    "<svg/onload=alert(1)>",
    "<iframe src='https://example.org'></iframe>",
    "<style>body { display: none }</style>",
    "<!-- comment --> <!DOCTYPE html> <?php ?> <![CDATA[x]]>",
    "</p></div></body><form action='https://example.org'>",
    "- <b onclick=alert(1)>x</b>",
    "> <base href='https://example.org'>",
    '| <b> | <i> |\n| --- | :-: |\n| <script> | " onclick=x |',
    "# <script>alert(1)</script>",
    "`<script>`",
    "```\n</code></pre><script>alert(1)</script>\n```",
    '```"><script>alert(1)</script>\n<b>\n```',
    "```python onclick=alert(1)\n'</span><script>alert(1)</script>'\n```",
    "```html\n<script>alert('</code>')</script>\n```",
    "```python {.x style=y}\nx\n```",
    "    </code></pre><script>",
    "&lt;script&gt;alert(1)&lt;/script&gt; &#60;script&#62;",
    '[x](https://example.org "\\" onclick=alert(1) x=\\"")',
    '[x](https://example.org/"onclick="alert(1))',
    "[x](<https://example.org/' onclick='alert(1)>)",
    '![" onerror="alert(1)](https://example.org/a.png)',
    f'![" onerror="alert(1)]({PIXEL} "\\" onload=\\"x")',
    "![<script>alert(1)</script>](https://example.org/a.png)",
    "\x00<script\x00>",
]


@pytest.mark.parametrize("markdown", HOSTILE)
def test_html_in_a_document_is_text(markdown: str) -> None:
    page = checked(markdown)
    for word in ("script", "onclick", "onerror", "iframe", "onload"):
        assert word not in {tag for tag, _ in page.tags}


@pytest.mark.parametrize(
    "address",
    [
        "javascript:alert(1)",
        "JaVaScRiPt:alert(1)",
        "&#106;avascript:alert(1)",
        "javascript&colon;alert(1)",
        "java&#9;script:alert(1)",
        "java&#10;script:alert(1)",
        "&#1;javascript:alert(1)",
        "<  javascript:alert(1)>",
        "\u00a0javascript:alert(1)",
        "vbscript:x",
        "file:///etc/passwd",
        "data:text/html,<script>alert(1)</script>",
        "data:text/html;base64,PHNjcmlwdD4=",
        "data:image/svg+xml;base64,PHN2Zz4=",
        "data:image/png,x",
        "blob:https://example.org/x",
        "example-app:open",
        "view-source:javascript:alert(1)",
    ],
)
def test_no_other_kind_of_address(address: str) -> None:
    for markdown in (
        f"[x]({address})",
        f"![x]({address})",
        f"<{address}>",
        f"[x]\n\n[x]: {address}",
        f"![x]\n\n[x]: {address}",
    ):
        page = checked(markdown)
        assert page.all("img") == []


@pytest.mark.parametrize(
    "address",
    ["https://example.org/a?b=1&c=2", "http://example.org", "mailto:sam@example.com", "#a", "/b"],
)
def test_links(address: str) -> None:
    assert checked(f"[x]({address})").all("a") == [{"href": address, "rel": "noopener noreferrer"}]


@pytest.mark.parametrize("address", ["https://example.org/a.png", "//example.org/a.png", "a.png"])
def test_an_image_from_elsewhere_is_a_link(address: str) -> None:
    page = checked(f'![A *chart*]({address} "Title") ![]({address})')
    link = {"href": address, "rel": "noopener noreferrer"}
    assert page.all("a") == [{**link, "title": "Title"}, link]
    assert page.text.strip() == f"A chart {address}"
    inside = checked(f"[![A chart]({address})](https://example.com)")
    assert [link["href"] for link in inside.all("a")] == ["https://example.com"]
    assert inside.text.strip() == "A chart"


def test_an_embedded_image_is_shown() -> None:
    assert checked(f"![A *dot*]({PIXEL})").all("img") == [{"src": PIXEL, "alt": "A dot"}]
    assert checked(f"[![A dot]({PIXEL})](https://example.com)").all("img")


def test_a_picture_of_the_document_is_shown_by_its_name() -> None:
    pictures = {"a.png": "/picture/x/1/a.png"}
    for text, shown in {
        "![A *dot*](a.png)": '<img src="/picture/x/1/a.png" alt="A dot">',
        "![A dot][a.png]\n\n[a.png]: a.png": '<img src="/picture/x/1/a.png" alt="A dot">',
        "![A dot](b.png)": '<a href="b.png" rel="noopener noreferrer">A dot</a>',
        "[A dot](a.png)": '<a href="a.png" rel="noopener noreferrer">A dot</a>',
    }.items():
        assert render(text, pictures=pictures) == f'<p data-line="1">{shown}</p>\n'


def test_a_repeated_picture_does_not_grow_without_end() -> None:
    pictures = {"a.png": "/picture/" + "x" * 300}
    html = render("![a]\n" * 200_000 + "\n[a]: a.png", pictures=pictures)
    assert len(html) < 3 * renderer.MAX_ADDRESSES


def test_an_embedded_image_is_no_address_for_a_link() -> None:
    for markdown in (f"[x]({PIXEL})", f"<{PIXEL}>", f"[x]\n\n[x]: {PIXEL}"):
        assert checked(markdown).all("a") == [{"rel": "noopener noreferrer"}]


def test_table_columns_are_aligned_with_a_class() -> None:
    html = render("| a | b | c | d |\n| :-- | :-: | --: | --- |\n| 1 | 2 | 3 | 4 |")
    assert "style" not in html
    assert re.findall("<t[hd](?: .*?)?>", html) == [
        *('<th class="align-left">', '<th class="align-center">', '<th class="align-right">'),
        "<th>",
        *('<td class="align-left">', '<td class="align-center">', '<td class="align-right">'),
        "<td>",
    ]


DOCUMENT = """\
[ref]: https://example.com
# Heading

A paragraph
on two lines.

- tight
- # heading in an item
  and text after it
- - nested
- ```
  code in an item
  ```
  after the code

1. loose

   second paragraph

> quote
> > deeper

| a | b |
| - | - |
| 1 | 2 |

```python
x = 1
```

    indented

Setext
======
***
last"""


def test_every_block_has_its_line() -> None:
    expected = [
        ("h1", 2),
        ("p", 4),
        ("li", 7),
        ("h1", 8),
        ("p", 9),
        ("li", 10),
        ("pre", 11),
        ("p", 14),
        ("p", 16),
        ("p", 18),
        ("p", 20),
        ("p", 21),
        ("tr", 23),
        ("tr", 25),
        ("pre", 27),
        ("pre", 31),
        ("h1", 33),
        ("p", 36),
    ]
    for ending in ("\n", "\r\n", "\r"):
        page = checked(DOCUMENT.replace("\n", ending))
        found = [
            (tag, int(attrs["data-line"] or 0))
            for tag, attrs in page.tags
            if attrs.get("data-line")
        ]
        assert found == expected


def test_code_is_coloured_and_unchanged() -> None:
    code = '\n\ndef a():\n\treturn "<b>&amp;"  \n\n'
    for language in ("python", "PY title=x", "", "unknown", "../x"):
        page = checked(f"```{language}\n{code}```")
        assert page.text == code + "\n"
        assert bool(page.all("span")) == (language[:2].lower() == "py")


@pytest.mark.parametrize("language", sorted(renderer.LANGUAGES | renderer.SHORT_NAMES.keys()))
def test_every_language_keeps_the_text(language: str) -> None:
    code = "a: <b> 'c' & \"d\" # e\n"
    assert checked(f"```{language}\n{code}```").text == code + "\n"


def test_code_that_is_slow_to_colour_is_left_plain(monkeypatch: pytest.MonkeyPatch) -> None:
    long = "x = 1\n" * renderer.MAX_COLOURED
    assert checked(f"```python\n{long}```").all("span") == []
    started = time.thread_time()
    monkeypatch.setattr(renderer, "SECONDS_TO_COLOUR", 0.1)
    page = checked(("```c\n" + "\n" * 19_000 + "<b>\n```\n") * 5 + "text")
    assert time.thread_time() - started < 5
    assert page.text.count("<b>") == 5


def test_text_that_is_slow_to_read_is_left_plain(monkeypatch: pytest.MonkeyPatch) -> None:
    started = time.thread_time()
    monkeypatch.setattr(renderer, "SECONDS_FOR_INLINE", 0.1)
    slow = "![" * 50_000
    page = checked(f"*first*\n\n{slow}<b>\n\n*last*")
    assert time.thread_time() - started < 5
    assert page.text.split() == ["first", f"{slow}<b>", "*last*"]
    assert [attrs["data-line"] for attrs in page.all("p")] == ["1", "3", "5"]


def test_a_repeated_reference_does_not_grow_without_end() -> None:
    address = "https://example.com/" + "x" * 100_000
    html = render(f"[a]: {address}\n\n" + "[a] ![a] " * 1000)
    assert len(html) < 2 * renderer.MAX_ADDRESSES
    assert checked(f"[a]: {address}\n\n" + "[a] ![a] " * 1000).text.split() == ["a"] * 2000


def test_sparse_tables_do_not_grow_without_end(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(renderer, "MAX_BLOCK_TOKENS", 5000)
    table = "|" + "a|" * 50 + "\n|" + "-|" * 50 + "\n" + "<b>\n" * 20 + "\n"
    assert len(checked(table).all("tr")) == 21
    page = checked(table * 5)
    assert page.tags == [("pre", {"data-line": "1"}), ("code", {})]
    assert page.text == table * 5 + "\n"


@pytest.mark.parametrize("mark", [">", "- ", "* ", "[", "*a", "1. "])
def test_deep_nesting(mark: str) -> None:
    checked(mark * 5000 + "a")


def test_blocks_are_those_on_the_page() -> None:
    for ending in ("\n", "\r\n", "\r"):
        markdown = DOCUMENT.replace("\n", ending)
        found = blocks(markdown)
        lines = [attrs["data-line"] for _, attrs in checked(markdown).tags if "data-line" in attrs]
        assert [str(block.line) for block in found] == lines
        assert [(block.line, block.end, block.text) for block in found] == [
            (2, 2, "Heading"),
            (4, 5, "A paragraph\non two lines."),
            (7, 7, "tight"),
            (8, 8, "heading in an item"),
            (9, 9, "and text after it"),
            (10, 10, "nested"),
            (11, 13, "code in an item"),
            (14, 14, "after the code"),
            (16, 16, "loose"),
            (18, 18, "second paragraph"),
            (20, 20, "quote"),
            (21, 21, "deeper"),
            (23, 23, "a\tb"),
            (25, 25, "1\t2"),
            (27, 29, "x = 1"),
            (31, 31, "indented"),
            (33, 34, "Setext"),
            (36, 36, "last"),
        ]


def test_blocks_without_text() -> None:
    assert [block.text for block in blocks("#\n\n```\n```\n\n| |\n| - |\n\n```")] == [""] * 4


def test_a_document_past_the_limit_is_one_block(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(renderer, "MAX_BLOCK_TOKENS", 5)
    markdown = "a\r\n\nb\rc"
    assert blocks(markdown) == [renderer.Block(1, 4, markdown)]
    assert render(markdown).startswith('<pre data-line="1">')


def test_texts_can_share_their_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(renderer, "MAX_BLOCK_TOKENS", 10)
    monkeypatch.setattr(renderer, "MAX_ADDRESSES", 100)
    limits = renderer.Limits()
    link = "[a](https://example.com/" + "x" * 40 + ")"
    shown = [render(link, limits) for _ in range(4)]
    assert ["href" in html for html in shown] == [True, False, False, False]
    assert ["<pre" in html for html in shown] == [False, False, False, True]
    assert "href" in render(link)


def test_time_is_shared_too() -> None:
    limits = renderer.Limits()
    for budget in (limits.inline, limits.colour):
        with budget:
            budget.check()
        assert 0 < budget.left < 10
        budget.left = -1
    assert checked("*a*").all("em")
    assert "<em>" not in render("*a*", limits)
    assert "<span" not in render("```python\nx = 1\n```", limits)
