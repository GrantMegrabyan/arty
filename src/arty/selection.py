import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from os.path import commonprefix
from typing import NamedTuple

from arty.carry import SIMILAR, pair, squeeze
from arty.render import Shown

MAX_SELECTION = 10_000
CONTEXT = 32
SURE = 20
AROUND = 40
MAX_PLACES = 10_000
MAX_COMPARED = 2_000_000
BORDER = "\n"

MARKS = "\u0300-\u036f\u0591-\u05c7\u064b-\u065f\u0900-\u0dff"
# These scripts put no spaces between words, so each character counts as one.
ALONE = (
    "\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3000-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef"
    "\U00020000-\U0003ffff"
)
LETTER = rf"(?:(?![{ALONE}])[\w{MARKS}])"
WORD = re.compile(
    rf"[$\u20ac\u00a3\u00a5+\-]{{0,3}}{LETTER}+(?:[.,'\u2019:/\-]{{1,3}}{LETTER}+)*[%+#]{{0,3}}|\S"
)


class Point(NamedTuple):
    line: int
    offset: int


class Span(NamedTuple):
    start: Point
    end: Point


class WrongSelection(Exception):
    pass


@dataclass(frozen=True)
class Token:
    block: int
    start: int
    end: int
    word: str


class Text:
    """The words of a version as the page shows them, with a border around each block."""

    def __init__(self, shown: Iterable[Shown]) -> None:
        self.blocks = [block for block in shown if block.text.strip()]
        self.index = {block.line: i for i, block in enumerate(self.blocks)}
        self.tokens: list[Token] = []
        self.borders: list[int] = []
        for i, block in enumerate(self.blocks):
            self.add_border(i)
            for found in WORD.finditer(block.text):
                self.tokens.append(Token(i, found.start(), found.end(), found[0]))
        self.add_border(len(self.blocks))
        self.starts = [(token.block, token.start) for token in self.tokens]
        self.ends = [(token.block, token.end) for token in self.tokens]

    def add_border(self, block: int) -> None:
        self.borders.append(len(self.tokens))
        self.tokens.append(Token(block, -1, 0, BORDER))

    def words(self, span: Span) -> tuple[int, int] | None:
        """The first word that the span touches, and the one after the last."""
        a, b = self.index.get(span.start.line), self.index.get(span.end.line)
        if a is None or b is None:
            return None
        first = bisect_right(self.ends, (a, span.start.offset))
        last = bisect_left(self.starts, (b, span.end.offset)) - 1
        while first < len(self.tokens) and self.tokens[first].word == BORDER:
            first += 1
        while last >= 0 and self.tokens[last].word == BORDER:
            last -= 1
        return (first, last + 1) if first <= last else None

    def settle(self, span: Span) -> Span | None:
        """The span, without blocks at its ends of which it has only white space."""
        words = self.words(span)
        if words is None:
            return None
        first, last = self.tokens[words[0]], self.tokens[words[1] - 1]
        a, b = self.blocks[first.block].line, self.blocks[last.block].line
        return Span(
            span.start if a == span.start.line else Point(a, first.start),
            span.end if b == span.end.line else Point(b, last.end),
        )

    def quote(self, span: Span) -> str:
        a, b = self.index[span.start.line], self.index[span.end.line]
        parts = []
        for i in range(a, b + 1):
            text = self.blocks[i].text
            part = text[span.start.offset if i == a else 0 : span.end.offset if i == b else None]
            part = part if i == a else part.lstrip()
            parts.append(part if i == b else part.rstrip())
        return "\n".join(parts)

    def around(self, span: Span) -> tuple[str, str]:
        before = self.blocks[self.index[span.start.line]].text[: span.start.offset]
        after = self.blocks[self.index[span.end.line]].text[span.end.offset :]
        return (
            re.sub(r"\s+", " ", before.lstrip())[-CONTEXT:],
            re.sub(r"\s+", " ", after.rstrip())[:CONTEXT],
        )


def check(text: Text, span: Span, quote: str) -> Span:
    """The span, if the quote is what the document has there."""
    for point in span:
        block = text.index.get(point.line)
        if block is None or point.offset > len(text.blocks[block].text):
            raise WrongSelection("selection names a place that this version does not have.")
    if span.start >= span.end:
        raise WrongSelection("selection must end after it starts.")
    settled = text.settle(span)
    if settled is None:
        raise WrongSelection("selection has no text.")
    own = text.quote(settled)
    if len(own) > MAX_SELECTION:
        raise WrongSelection(f"selection can have up to {MAX_SELECTION:,} characters.")
    if own.split() != quote.split():
        raise WrongSelection("The quote of the selection is not the text at its place.")
    return settled


class Comparison:
    """Finds the selected words of one version in another, or nothing where that takes a guess."""

    def __init__(self, old: Text, new: Text, edits: Mapping[int, int]) -> None:
        self.old, self.new = old, new
        self.pairs = {
            old.index[line]: new.index[now]
            for line, now in edits.items()
            if line in old.index and now in new.index
        } | pair(*([squeeze(block.text) for block in text.blocks] for text in (old, new)))
        # One character for each word, so that the search and the comparison are those of strings.
        codes: dict[str, str] = {}
        self.before, self.after = (
            "".join(codes.setdefault(token.word, chr(len(codes))) for token in text.tokens)
            for text in (old, new)
        )
        # The same without the borders, for words that a paragraph break parts or joins.
        self.inside = [
            [i for i, token in enumerate(text.tokens) if token.word != BORDER]
            for text in (old, new)
        ]
        self.flat = [text.replace(codes[BORDER], "") for text in (self.before, self.after)]
        self.matches: dict[tuple[int, int, int, int], Sequence[tuple[int, int, int]]] = {}

    def follow(self, span: Span) -> Span | None:
        words = self.old.words(span)
        if words is None:
            return None
        first, last = words
        at = self.in_place(first, last)
        found = self.elsewhere(first, last) if at is None else (at, at + last - 1 - first)
        if found is None:
            return None
        was, now = self.old.tokens[first], self.new.tokens[found[0]]
        was_last, now_last = self.old.tokens[last - 1], self.new.tokens[found[1]]
        start, end = span.start.offset - was.start, span.end.offset - was_last.end
        # Of white space at the ends, take what is still the same.
        if start < 0:
            old = self.old.blocks[was.block].text[: was.start]
            new = self.new.blocks[now.block].text[: now.start]
            start = -len(commonprefix([old[start:][::-1], new[::-1]]))
        if end > 0:
            old = self.old.blocks[was_last.block].text[was_last.end :]
            new = self.new.blocks[now_last.block].text[now_last.end :]
            end = len(commonprefix([old[:end], new]))
        return Span(
            Point(self.new.blocks[now.block].line, now.start + start),
            Point(self.new.blocks[now_last.block].line, now_last.end + end),
        )

    def in_place(self, first: int, last: int) -> int | None:
        """Where the words are in the blocks that their own blocks have become."""
        a, b = self.old.tokens[first].block, self.old.tokens[last - 1].block
        to = [self.partner(i) for i in range(a, b + 1)]
        c, d = to[0], to[-1]
        if c is None or d is None or to != list(range(c, d + 1)):
            return None
        old = self.old.borders[a], self.old.borders[b + 1] + 1
        new = self.new.borders[c], self.new.borders[d + 1] + 1
        if self.before[slice(*old)] == self.after[slice(*new)]:
            at = new[0] + first - old[0]
            whole = (0, len(self.before)), (0, len(self.after))
            block = self.before[slice(*old)]
            if once(self.before, block) and once(self.after, block):
                return at
            return at if self.agree(first, last, at, *whole) else None
        for i, j, size in self.compare(old, new):
            if i <= first and last <= i + size:
                at = j + first - i
                return at if self.agree(first, last, at, old, new) else None
        return None

    def partner(self, i: int) -> int | None:
        """The block that this one has become. Without a known one, a similar one in its place."""
        if i in self.pairs:
            return self.pairs[i]
        back = self.pairs.get(i - 1) if i else -1
        on = self.pairs.get(i + 1) if i + 1 < len(self.old.blocks) else len(self.new.blocks)
        if back is None or on is None or on != back + 2:
            return None
        found = back + 1
        old = self.old.borders[i] + 1, self.old.borders[i + 1]
        new = self.new.borders[found] + 1, self.new.borders[found + 1]
        same = sum(size for _, _, size in self.compare(old, new))
        both = old[1] - old[0] + new[1] - new[0]
        return found if 2 * same >= SIMILAR * both else None

    def compare(self, old: tuple[int, int], new: tuple[int, int]) -> Sequence[tuple[int, int, int]]:
        if (old[1] - old[0]) * (new[1] - new[0]) > MAX_COMPARED:
            return ()
        key = (*old, *new)
        if key not in self.matches:
            matcher = SequenceMatcher(
                None, self.before[slice(*old)], self.after[slice(*new)], False
            )
            self.matches[key] = [
                (old[0] + i, new[0] + j, size) for i, j, size in matcher.get_matching_blocks()
            ]
        return self.matches[key]

    def agree(
        self, first: int, last: int, at: int, old: tuple[int, int], new: tuple[int, int]
    ) -> bool:
        """Whether both sides have these words equally often, and this is the same one of them."""
        back, on = reach(self.before, self.after, first, last, at, old, new)
        words = self.before[first - back : last + on]
        was = list(places(self.before, words, *old))
        now = list(places(self.after, words, *new))
        if len(was) != len(now) or len(was) > MAX_PLACES:
            return False
        return was.index(first - back) == now.index(at - back)

    def elsewhere(self, first: int, last: int) -> tuple[int, int] | None:
        """The first and last word where they have moved, if enough text around them came along."""
        before, after = self.flat
        inside, now_inside = self.inside
        first, last = bisect_left(inside, first), bisect_left(inside, last - 1) + 1
        candidates = list(places(after, before[first:last]))
        if len(candidates) > MAX_PLACES:
            return None
        found = []
        for at in candidates:
            back, on = reach(before, after, first, last, at, (0, len(before)), (0, len(after)))
            known = [len(self.old.tokens[i].word) for i in inside[first - back : last + on]]
            if sum(known) + len(known) - 1 < SURE:
                continue
            words = before[first - back : last + on]
            if once(before, words) and once(after, words):
                found.append(at)
        if len(found) != 1:
            return None
        return now_inside[found[0]], now_inside[found[0] + last - 1 - first]


def reach(
    before: str,
    after: str,
    first: int,
    last: int,
    at: int,
    old: tuple[int, int],
    new: tuple[int, int],
) -> tuple[int, int]:
    """How many words before and after are the same on both sides."""
    back = on = 0
    most = min(AROUND, first - old[0], at - new[0])
    while back < most and before[first - back - 1] == after[at - back - 1]:
        back += 1
    end = at + last - first
    most = min(AROUND, old[1] - last, new[1] - end)
    while on < most and before[last + on] == after[end + on]:
        on += 1
    return back, on


def once(text: str, words: str) -> bool:
    at = text.find(words)
    return at >= 0 and text.find(words, at + 1) < 0


def places(text: str, words: str, start: int = 0, end: int | None = None) -> Iterator[int]:
    at = text.find(words, start, end)
    for _ in range(MAX_PLACES + 1):
        if at < 0:
            return
        yield at
        at = text.find(words, at + 1, end)
