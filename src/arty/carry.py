import hashlib
from bisect import bisect_left
from collections import Counter, defaultdict, deque
from collections.abc import Iterable, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from difflib import SequenceMatcher

from arty.render import Block, Budget, TooSlow

SIMILAR = 0.6
MAX_WORDS = 500
MAX_WORK = 50_000_000
SECONDS_TO_COMPARE = 2.0
MAX_SHOWN = 10_000


@dataclass(frozen=True)
class Place:
    line: int | None
    text: str
    key: str
    quote_key: str
    copy: int = 0


def first_place(block: Block) -> Place:
    key = key_of(squeeze(block.text))
    return Place(block.line, shorten(block.text), key, key)


def find_edits(old: Sequence[Block], new: Sequence[Block], commented: set[int]) -> dict[int, int]:
    before, after = [squeeze(block.text) for block in old], [squeeze(block.text) for block in new]
    first = {i for i, block in enumerate(old) if block.line in commented}
    found = similar(before, after, pair(before, after), first)
    return {old[i].line: new[j].line for i, j in found.items()}


def carry(
    places: Sequence[Place], old: Sequence[Block], new: Sequence[Block], edits: dict[int, int]
) -> list[Place]:
    before, after = [squeeze(block.text) for block in old], [squeeze(block.text) for block in new]
    index = {block.line: i for i, block in enumerate(old)}
    at = [index.get(place.line) if place.line else None for place in places]
    pairs = pair(before, after)
    taken = set(pairs.values())
    count: Counter[str] = Counter()
    free: defaultdict[str, list[tuple[int, int]]] = defaultdict(list)
    if None in at:
        for j, text in enumerate(after):
            if j not in taken:
                free[text].append((count[text], j))
            count[text] += 1
    copies = {key_of(text): (count[text], found) for text, found in free.items()}
    new_index = {block.line: j for j, block in enumerate(new)}
    for line, new_line in edits.items():
        if line in index and new_line in new_index:
            pairs.setdefault(index[line], new_index[new_line])
    seen: Counter[str] = Counter()
    copy = []
    for text in before:
        copy.append(seen[text])
        seen[text] += 1

    shown: dict[int, tuple[int, str, str]] = {}
    carried = []
    for place, was in zip(places, at, strict=True):
        if was is not None:
            found = pairs.get(was)
            place = replace(place, copy=copy[was])
        else:
            found = come_back(copies.get(place.key), place.copy)
            if found is None:
                found = come_back(copies.get(place.quote_key), place.copy)
        if found is None:
            carried.append(replace(place, line=None))
        else:
            if found not in shown:
                block = new[found]
                shown[found] = block.line, shorten(block.text), key_of(after[found])
            carried.append(Place(*shown[found], place.quote_key))
    return carried


def come_back(copies: tuple[int, list[tuple[int, int]]] | None, copy: int) -> int | None:
    if copies is None or copy >= copies[0]:
        return None
    free = copies[1]
    at = bisect_left(free, (copy, 0))
    return min(free[max(at - 1, 0) : at + 1], key=lambda one: abs(one[0] - copy))[1]


def key_of(squeezed: str) -> str:
    return hashlib.sha256(squeezed.encode()).hexdigest()


def shorten(text: str) -> str:
    more = len(text) - MAX_SHOWN
    return text if more <= 0 else f"{text[:MAX_SHOWN]}\u2026 [{more} more characters]"


def squeeze(text: str) -> str:
    return " ".join(text.split())


def pair(before: Sequence[str], after: Sequence[str]) -> dict[int, int]:
    pairs: dict[int, int] = {}
    taken: set[int] = set()

    def join(i: int, j: int) -> bool:
        if not (0 <= i < len(before) and 0 <= j < len(after)):
            return False
        if i in pairs or j in taken or before[i] != after[j]:
            return False
        pairs[i] = j
        taken.add(j)
        return True

    here, there = only_once(before), only_once(after)
    unique = [(i, there[text]) for text, i in here.items() if text in there]
    fixed = [(-1, -1), *longest_rising(unique), (len(before), len(after))]
    for i, j in unique:
        join(i, j)
    for i, j in [*fixed, *unique]:
        for step in (1, -1):
            n = step
            while join(i + n, j + n):
                n += step

    fixed_before, fixed_after = [i for i, _ in fixed], [j for _, j in fixed]
    for same_gap in (True, False):
        copies: defaultdict[tuple[int, str], deque[int]] = defaultdict(deque)
        for j, text in enumerate(after):
            if j not in taken:
                copies[bisect_left(fixed_after, j) if same_gap else 0, text].append(j)
        for i, text in enumerate(before):
            gap = bisect_left(fixed_before, i) if same_gap else 0
            if i not in pairs and copies[gap, text]:
                join(i, copies[gap, text].popleft())
    return pairs


def only_once(texts: Sequence[str]) -> dict[str, int]:
    count = Counter(texts)
    return {text: i for i, text in enumerate(texts) if count[text] == 1}


def longest_rising(pairs: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    lowest: list[int] = []
    ends: list[int] = []
    previous: list[int] = []
    for n, (_, j) in enumerate(pairs):
        length = bisect_left(lowest, j)
        previous.append(ends[length - 1] if length else -1)
        lowest[length : length + 1] = [j]
        ends[length : length + 1] = [n]
    chain = []
    n = ends[-1] if ends else -1
    while n >= 0:
        chain.append(pairs[n])
        n = previous[n]
    return chain[::-1]


def similar(
    before: Sequence[str], after: Sequence[str], pairs: dict[int, int], commented: set[int]
) -> dict[int, int]:
    lost = [i for i in range(len(before)) if i not in pairs]
    expected, shift = [], 0
    for i in range(len(before)):
        shift = pairs[i] - i if i in pairs else shift
        expected.append(i + shift)
    taken = set(pairs.values())
    free = [(j, after[j].split()[:MAX_WORDS]) for j in range(len(after)) if j not in taken]
    found = []
    with suppress(TooSlow), Budget(SECONDS_TO_COMPARE) as budget:
        for first in (True, False):
            some = [
                (i, expected[i], before[i].split()[:MAX_WORDS])
                for i in lost
                if (i in commented) == first
            ]
            for match in compare(some, free, budget):
                found.append(match)
    matches: dict[int, int] = {}
    used: set[int] = set()
    for _, _, i, j in sorted(found):
        if i not in matches and j not in used:
            matches[i] = j
            used.add(j)
    return matches


def compare(
    lost: Sequence[tuple[int, int, list[str]]],
    free: Sequence[tuple[int, list[str]]],
    budget: Budget,
) -> Iterable[tuple[float, int, int, int]]:
    work = 0
    starts = [bisect_left(free, expected, key=lambda one: one[0]) for _, expected, _ in lost]
    for reach in range(len(free) if lost else 0):
        for (i, expected, old), start in zip(lost, starts, strict=True):
            matcher = None
            for n in (start - 1 - reach, start + reach):
                work += 25
                if not 0 <= n < len(free):
                    continue
                j, new = free[n]
                both = len(old) + len(new)
                if 2 * min(len(old), len(new)) < SIMILAR * both:
                    continue
                budget.check()
                matcher = matcher or SequenceMatcher(None, "", old, False)
                matcher.set_seq1(new)
                work += 3 * both
                if matcher.quick_ratio() < SIMILAR:
                    continue
                work += len(old) * len(new)
                ratio = matcher.ratio()
                if ratio >= SIMILAR:
                    yield -ratio, abs(j - expected), i, j
            if work > MAX_WORK:
                return
