import re
import threading
import time
from collections.abc import Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from html import escape
from html.parser import HTMLParser
from typing import Self

from markdown_it import MarkdownIt
from markdown_it.renderer import RendererHTML
from markdown_it.rules_core import StateCore
from markdown_it.rules_inline import StateInline
from markdown_it.token import Token
from markdown_it.utils import EnvType, OptionsDict
from pygments import format
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name

BLOCKS = {"heading_open", "paragraph_open", "fence", "code_block", "tr_open"}
SCHEMES = {"http", "https", "mailto"}
IMAGE = re.compile(r"data:image/(gif|png|jpeg|webp);base64,[a-z0-9+/=]*", re.IGNORECASE)
LANGUAGES = set(
    "bash c cpp css diff docker go html java javascript json kotlin make python ruby"
    " rust sql swift toml tsx typescript xml yaml".split()
)
SHORT_NAMES = {
    "dockerfile": "docker",
    "js": "javascript",
    "jsx": "tsx",
    "makefile": "make",
    "py": "python",
    "rb": "ruby",
    "rs": "rust",
    "sh": "bash",
    "shell": "bash",
    "ts": "typescript",
    "yml": "yaml",
    "zsh": "bash",
}
MAX_COLOURED = 20_000
SECONDS_TO_COLOUR = 2.0
SECONDS_FOR_INLINE = 10.0
MAX_ADDRESSES = 4 * 1024 * 1024
MAX_BLOCK_TOKENS = 500_000
RENDERING = threading.Lock()


class TooSlow(Exception):
    pass


class Budget:
    def __init__(self, seconds: float) -> None:
        self.left = seconds

    def __enter__(self) -> Self:
        self.end = time.thread_time() + self.left
        return self

    def __exit__(self, *_: object) -> None:
        self.left = self.end - time.thread_time()

    def check(self) -> None:
        if time.thread_time() > self.end:
            raise TooSlow


class TooMany(Exception):
    pass


class Limits:
    def __init__(self) -> None:
        self.inline = Budget(SECONDS_FOR_INLINE)
        self.colour = Budget(SECONDS_TO_COLOUR)
        self.addresses = MAX_ADDRESSES
        self.block_tokens = MAX_BLOCK_TOKENS


class BlockTokens(list[Token]):
    def __init__(self, limits: Limits) -> None:
        super().__init__()
        self.limits = limits

    def append(self, token: Token) -> None:
        if self.limits.block_tokens <= 0:
            raise TooMany
        self.limits.block_tokens -= 1
        super().append(token)


@dataclass(frozen=True)
class Block:
    line: int
    end: int
    text: str


@dataclass(frozen=True)
class Shown:
    line: int
    text: str


class Html(RendererHTML):
    def fence(self, tokens: Sequence[Token], idx: int, options: OptionsDict, env: EnvType) -> str:
        token = tokens[idx]
        return f"<pre{self.renderAttrs(token)}><code>{token.content}</code></pre>\n"

    code_block = fence

    def image(self, tokens: Sequence[Token], idx: int, options: OptionsDict, env: EnvType) -> str:
        token = tokens[idx]
        address = str(token.attrs.get("src", ""))
        title = {"title": token.attrs["title"]} if "title" in token.attrs else {}
        text = self.renderInlineAsText(token.children, options, env)
        if address and (token.meta.get("picture") or IMAGE.fullmatch(address)):
            token.attrs = {"src": address, "alt": text, **title}
            return f"<img{self.renderAttrs(token)}>"
        shown = escape(text.strip() or address)
        if token.meta.get("in_link") or not address:
            return shown
        token.attrs = {"href": address, **title, "rel": "noopener noreferrer"}
        return f"<a{self.renderAttrs(token)}>{shown}</a>"


class Parser(MarkdownIt):
    def validateLink(self, url: str) -> bool:
        scheme = re.match(r"([^/?#]*?):", url)
        return scheme is None or scheme[1].lower() in SCHEMES or bool(IMAGE.fullmatch(url))


def render(
    markdown: str, limits: Limits | None = None, pictures: Mapping[str, str] | None = None
) -> str:
    """Pictures has the address of each file that the text can show by its name."""
    with RENDERING:
        try:
            return render_blocks(markdown, limits or Limits(), pictures or {})
        except TooMany:
            return f'<pre data-line="1"><code>{escape(markdown)}</code></pre>\n'


def render_blocks(markdown: str, limits: Limits, pictures: Mapping[str, str]) -> str:
    parser = new_parser(limits)
    env: EnvType = {}
    tokens = parser.parse(markdown, env)
    name_blocks(tokens)
    tidy_links(tokens, limits, pictures)
    colour_code(tokens, limits.colour)
    for token in tokens:
        align = str(token.attrs.pop("style", "")).removeprefix("text-align:")
        if align:
            token.attrSet("class", f"align-{align}")
    return str(parser.renderer.render(tokens, parser.options, env))


class ShownText(HTMLParser):
    """Collects the text of each block as a browser has it, without that of the blocks inside."""

    def __init__(self) -> None:
        super().__init__()
        self.inside: list[int | None] = []
        self.found: dict[int, list[str]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("br", "hr", "img"):
            return
        line = dict(attrs).get("data-line")
        self.inside.append(int(line) if line else self.inside[-1] if self.inside else None)
        if line:
            self.found[int(line)] = []

    def handle_endtag(self, tag: str) -> None:
        self.inside.pop()

    def handle_data(self, data: str) -> None:
        if self.inside and (line := self.inside[-1]) is not None:
            self.found[line].append(data)


def shown(markdown: str, pictures: Iterable[str] = ()) -> list[Shown]:
    """The text of each block without its Markdown. Pictures are the names of the files with it."""
    limits = Limits()
    limits.colour = Budget(-1)
    parser = ShownText()
    parser.feed(render(markdown, limits, {name: name for name in pictures}))
    parser.close()
    return [Shown(line, "".join(parts)) for line, parts in parser.found.items()]


def blocks(markdown: str) -> list[Block]:
    parser = new_parser(Limits())
    parser.core.ruler.enableOnly(["normalize", "limit", "block"])
    with RENDERING:
        try:
            tokens = parser.parse(markdown)
        except TooMany:
            return [Block(1, len(re.split("\r\n|\r|\n", markdown)), markdown)]
    return [
        Block(token.map[0] + 1, token.map[1], block_text(tokens, i))
        for i, token in enumerate(tokens)
        if token.type in BLOCKS and token.map is not None
    ]


def block_text(tokens: Sequence[Token], start: int) -> str:
    kind = tokens[start].type
    if kind in ("fence", "code_block"):
        return tokens[start].content.strip("\n")
    if kind != "tr_open":
        return tokens[start + 1].content
    cells = []
    while tokens[start].type != "tr_close":
        if tokens[start].type == "inline":
            cells.append(tokens[start].content)
        start += 1
    return "\t".join(cells)


def new_parser(limits: Limits) -> Parser:
    def limit_blocks(state: StateCore) -> None:
        state.tokens = BlockTokens(limits)

    def inline(state: StateCore) -> None:
        parse_inline(state, limits.inline)

    parser = Parser("js-default", renderer_cls=Html)
    parser.core.ruler.before("block", "limit", limit_blocks)
    parser.core.ruler.at("inline", inline)
    return parser


def parse_inline(state: StateCore, budget: Budget) -> None:
    def check(state: StateInline, silent: bool) -> bool:
        budget.check()
        return False

    state.md.inline.ruler.before("text", "budget", check)
    with budget:
        for token in state.tokens:
            if token.type != "inline":
                continue
            try:
                budget.check()
                children: list[Token] = []
                state.md.inline.parse(token.content, state.md, state.env, children)
            except TooSlow:
                children = [Token("text", "", 0, content=token.content)]
            token.children = children


def name_blocks(tokens: Sequence[Token]) -> None:
    for i, token in enumerate(tokens):
        if token.type not in BLOCKS or token.map is None:
            continue
        named = token
        if token.hidden and tokens[i - 1].type == "list_item_open":
            named = tokens[i - 1]
        elif token.hidden:
            token.hidden = tokens[i + 2].hidden = False
        named.attrSet("data-line", str(token.map[0] + 1))


def tidy_links(tokens: Sequence[Token], limits: Limits, pictures: Mapping[str, str]) -> None:
    for block in tokens:
        in_link = False
        for token in block.children or ():
            if token.type == "image" and (picture := pictures.get(str(token.attrs["src"]))):
                token.attrs["src"] = picture
                token.meta["picture"] = True
            if token.type in ("link_open", "image"):
                limits.addresses -= sum(len(str(value)) for value in token.attrs.values())
                if limits.addresses < 0:
                    token.attrs = {}
            if token.type == "link_open":
                in_link = True
                if IMAGE.fullmatch(str(token.attrs.get("href", ""))):
                    del token.attrs["href"]
                token.attrSet("rel", "noopener noreferrer")
            elif token.type == "link_close":
                in_link = False
            elif token.type == "image":
                token.meta["in_link"] = in_link


def colour_code(tokens: Sequence[Token], budget: Budget) -> None:
    with budget:
        for token in tokens:
            if token.type not in ("fence", "code_block"):
                continue
            language = token.info.strip().partition(" ")[0].lower()
            language = SHORT_NAMES.get(language, language)
            code = token.content
            token.content = escape(code)
            if language in LANGUAGES and len(code) <= MAX_COLOURED:
                with suppress(TooSlow):
                    token.content = coloured(code, language, budget)


def coloured(code: str, language: str, budget: Budget) -> str:
    lexer = get_lexer_by_name(language, stripnl=False, ensurenl=False)
    pieces = []
    budget.check()
    for piece in lexer.get_tokens(code):
        budget.check()
        pieces.append(piece)
    return format(pieces, HtmlFormatter(nowrap=True))
