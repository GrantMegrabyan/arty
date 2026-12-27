import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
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
        first, last = self.tokens[words[0]].block, self.tokens[words[1] - 1].block
        a, b = self.blocks[first], self.blocks[last]
        return Span(
            span.start if a.line == span.start.line else Point(a.line, lines_of(a.text)[0]),
            span.end if b.line == span.end.line else Point(b.line, lines_of(b.text)[1]),
        )

    def quote(self, span: Span) -> str:
        a, b = self.index[span.start.line], self.index[span.end.line]
        parts = []
        for i in range(a, b + 1):
            text = self.blocks[i].text
            start, end = lines_of(text)
            start = span.start.offset if i == a else start
            parts.append(text[start : span.end.offset if i == b else end])
        return "\n".join(parts)

    def around(self, span: Span) -> tuple[str, str]:
        before = self.blocks[self.index[span.start.line]].text[: span.start.offset]
        after = self.blocks[self.index[span.end.line]].text[span.end.offset :]
        return (
            re.sub(r"\s+", " ", before.lstrip())[-CONTEXT:],
            re.sub(r"\s+", " ", after.rstrip())[:CONTEXT],
        )


def lines_of(text: str) -> tuple[int, int]:
    """Where the text starts and ends without empty lines there. Code keeps its indentation."""
    lead = text[: len(text) - len(text.lstrip())]
    kept = len(text.rstrip())
    line_break = text.find("\n", kept)
    return lead.rfind("\n") + 1, line_break if line_break >= 0 else len(text)


def alike(a: str, b: str) -> int:
    count, most = 0, min(len(a), len(b))
    while count < most and a[count] == b[count]:
        count += 1
    return count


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
        exact = pair(*([squeeze(block.text) for block in text.blocks] for text in (old, new)))
        self.fixed = sorted(exact.items())
        self.pairs = {
            old.index[line]: new.index[now]
            for line, now in edits.items()
            if line in old.index and now in new.index
        } | exact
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
        self.matches: dict[tuple[str, str], Sequence[tuple[int, int, int]]] = {}

    def follow(self, span: Span) -> Span | None:
        words = self.old.words(span)
        if words is None:
            return None
        first, last = words
        found = (
            self.in_place(first, last) or self.nearby(first, last) or self.elsewhere(first, last)
        )
        if found is None:
            return None
        was, now = self.old.tokens[first], self.new.tokens[found[0]]
        was_last, now_last = self.old.tokens[last - 1], self.new.tokens[found[1]]
        start, end = span.start.offset - was.start, span.end.offset - was_last.end
        # Of white space at the ends, take what is still the same.
        if start < 0:
            old = self.old.blocks[was.block].text[: was.start]
            new = self.new.blocks[now.block].text[: now.start]
            start = -alike(old[start:][::-1], new[::-1])
        if end > 0:
            old = self.old.blocks[was_last.block].text[was_last.end :]
            new = self.new.blocks[now_last.block].text[now_last.end :]
            end = alike(old[:end], new)
        return Span(
            Point(self.new.blocks[now.block].line, now.start + start),
            Point(self.new.blocks[now_last.block].line, now_last.end + end),
        )

    def in_place(self, first: int, last: int) -> tuple[int, int] | None:
        """The first and last word in the blocks that their own blocks have become."""
        a, b = self.old.tokens[first].block, self.old.tokens[last - 1].block
        to = [self.pairs.get(i) for i in range(a, b + 1)]
        c, d = to[0], to[-1]
        if c is None or d is None or to != list(range(c, d + 1)):
            return None
        old = self.old.borders[a], self.old.borders[b + 1] + 1
        new = self.new.borders[c], self.new.borders[d + 1] + 1
        block = self.before[slice(*old)]
        if block == self.after[slice(*new)] and not (
            once(self.before, block) and once(self.after, block)
        ):
            whole = (0, len(self.before)), (0, len(self.after))
            at = new[0] + first - old[0]
            same = agree(self.before, self.after, first, last, at, *whole)
        else:
            found = self.align(self.before, self.after, first, last, old, new)
            at, same = found or 0, found is not None
        return (at, at + last - 1 - first) if same else None

    def nearby(self, first: int, last: int) -> tuple[int, int] | None:
        """The same between the nearest blocks that did not change, whatever the paragraphs are."""
        a, b = self.old.tokens[first].block, self.old.tokens[last - 1].block
        before = bisect_left(self.fixed, (a, -1)) - 1
        after = bisect_left(self.fixed, (b + 1, -1))
        start = self.fixed[before] if before >= 0 else (-1, -1)
        ends = len(self.old.blocks), len(self.new.blocks)
        end = self.fixed[after] if after < len(self.fixed) else ends
        if start[1] >= end[1]:
            return None
        old, new = (
            (
                bisect_left(inside, text.borders[i + 1]),
                bisect_left(inside, text.borders[j]),
            )
            for inside, text, i, j in zip(
                self.inside, (self.old, self.new), start, end, strict=True
            )
        )
        flat = self.flat
        same = sum(size for _, _, size in self.compare(flat[0][slice(*old)], flat[1][slice(*new)]))
        if 2 * same < SIMILAR * (old[1] - old[0] + new[1] - new[0]):
            return None
        first, last = self.without_borders(first, last)
        at = self.align(flat[0], flat[1], first, last, old, new)
        return None if at is None else self.with_borders(at, last - first)

    def without_borders(self, first: int, last: int) -> tuple[int, int]:
        inside = self.inside[0]
        return bisect_left(inside, first), bisect_left(inside, last - 1) + 1

    def with_borders(self, at: int, size: int) -> tuple[int, int]:
        return self.inside[1][at], self.inside[1][at + size - 1]

    def align(
        self,
        before: str,
        after: str,
        first: int,
        last: int,
        old: tuple[int, int],
        new: tuple[int, int],
    ) -> int | None:
        """Where a comparison of the two parts, word by word, has all of the words in one piece."""
        for i, j, size in self.compare(before[slice(*old)], after[slice(*new)]):
            if old[0] + i <= first and last <= old[0] + i + size:
                at = new[0] + j + first - old[0] - i
                if before[slice(*old)] == after[slice(*new)]:
                    return at
                return at if agree(before, after, first, last, at, old, new) else None
        return None

    def compare(self, old: str, new: str) -> Sequence[tuple[int, int, int]]:
        if old == new:
            return [(0, 0, len(old))]
        if len(old) * len(new) > MAX_COMPARED:
            return ()
        if (old, new) not in self.matches:
            matcher = SequenceMatcher(None, old, new, False)
            self.matches[old, new] = matcher.get_matching_blocks()
        return self.matches[old, new]

    def elsewhere(self, first: int, last: int) -> tuple[int, int] | None:
        """The first and last word where they have moved, if enough text around them came along."""
        before, after = self.flat
        first, last = self.without_borders(first, last)
        candidates = list(places(after, before[first:last]))
        if len(candidates) > MAX_PLACES:
            return None
        found = []
        for at in candidates:
            back, on = reach(before, after, first, last, at, (0, len(before)), (0, len(after)))
            known = [len(self.old.tokens[i].word) for i in self.inside[0][first - back : last + on]]
            if sum(known) + len(known) - 1 < SURE:
                continue
            words = before[first - back : last + on]
            if once(before, words) and once(after, words):
                found.append(at)
        return self.with_borders(found[0], last - first) if len(found) == 1 else None


def agree(
    before: str,
    after: str,
    first: int,
    last: int,
    at: int,
    old: tuple[int, int],
    new: tuple[int, int],
) -> bool:
    """Whether both sides have these words equally often, and this is the same one of them."""
    back, on = reach(before, after, first, last, at, old, new)
    words = before[first - back : last + on]
    was, now = list(places(before, words, *old)), list(places(after, words, *new))
    if len(was) != len(now) or len(was) > MAX_PLACES:
        return False
    return was.index(first - back) == now.index(at - back)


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
