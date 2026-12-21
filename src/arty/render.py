import re
import threading
import time
from collections.abc import Sequence
from contextlib import suppress
from html import escape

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
        self.end = time.thread_time() + seconds

    def check(self) -> None:
        if time.thread_time() > self.end:
            raise TooSlow


class TooMany(Exception):
    pass


class BlockTokens(list[Token]):
    def append(self, token: Token) -> None:
        if len(self) >= MAX_BLOCK_TOKENS:
            raise TooMany
        super().append(token)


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
        if IMAGE.fullmatch(address):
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


def render(markdown: str) -> str:
    with RENDERING:
        try:
            return render_blocks(markdown)
        except TooMany:
            return f'<pre data-line="1"><code>{escape(markdown)}</code></pre>\n'


def render_blocks(markdown: str) -> str:
    parser = Parser("js-default", renderer_cls=Html)
    parser.core.ruler.before("block", "limit", limit_blocks)
    parser.core.ruler.at("inline", parse_inline)
    env: EnvType = {}
    tokens = parser.parse(markdown, env)
    name_blocks(tokens)
    tidy_links(tokens)
    colour_code(tokens)
    for token in tokens:
        align = str(token.attrs.pop("style", "")).removeprefix("text-align:")
        if align:
            token.attrSet("class", f"align-{align}")
    return str(parser.renderer.render(tokens, parser.options, env))


def limit_blocks(state: StateCore) -> None:
    state.tokens = BlockTokens()


def parse_inline(state: StateCore) -> None:
    budget = Budget(SECONDS_FOR_INLINE)

    def check(state: StateInline, silent: bool) -> bool:
        budget.check()
        return False

    state.md.inline.ruler.before("text", "budget", check)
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


def tidy_links(tokens: Sequence[Token]) -> None:
    left = MAX_ADDRESSES
    for block in tokens:
        in_link = False
        for token in block.children or ():
            if token.type in ("link_open", "image"):
                left -= sum(len(str(value)) for value in token.attrs.values())
                if left < 0:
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


def colour_code(tokens: Sequence[Token]) -> None:
    budget = Budget(SECONDS_TO_COLOUR)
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
