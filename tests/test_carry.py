import random
import time
from collections.abc import Sequence

import pytest

from arty import carry as carrying
from arty.carry import Place, carry, find_edits, first_place, key_of, longest_rising, pair
from arty.render import Block, blocks

HOUR = "Entries expire after one hour in the cache."
DAY = "Entries expire after one day in the cache."


def text(*paragraphs: str) -> list[Block]:
    return blocks("\n\n".join(paragraphs))


def move(old: Sequence[Block], new: Sequence[Block], *wanted: int) -> list[int | None]:
    return where(go([first_place(old[n]) for n in wanted], old, new), new)


def go(places: Sequence[Place], old: Sequence[Block], new: Sequence[Block]) -> list[Place]:
    commented = {place.line for place in places if place.line}
    return carry(places, old, new, find_edits(old, new, commented))


def where(places: Sequence[Place], new: Sequence[Block]) -> list[int | None]:
    lines = [block.line for block in new]
    return [lines.index(place.line) if place.line else None for place in places]


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("a b c", "a b c", [0, 1, 2]),
        ("a b c", "x a y b z c", [1, 3, 5]),
        ("a b c", "c a b", [1, 2, 0]),
        ("a b c", "a c", [0, None, 1]),
        ("a = b = c =", "a = c = b =", [0, 1, 4, 5, 2, 3]),
        ("= a = b =", "= b =", [0, None, None, 1, 2]),
        ("a = b = c", "a b = c", [0, None, 1, 2, 3]),
        ("p = q u r = s", "x = y u z = w", [None, 1, None, 3, None, 5, None]),
        ("p = q u r = s", "x u z = w", [None, None, None, 1, None, 3, None]),
        ("= = =", "= =", [0, 1, None]),
        ("= =", "= = =", [0, 1]),
        ("", "a", []),
        ("a", "", [None]),
    ],
)
def test_equal_text(old: str, new: str, expected: list[int | None]) -> None:
    pairs = pair(old.split(), new.split())
    assert [pairs.get(i) for i in range(len(old.split()))] == expected


def test_the_longest_rising_row() -> None:
    chain = longest_rising(list(enumerate([5, 0, 1, 7, 2, 6, 3])))
    assert [j for _, j in chain] == [0, 1, 2, 3]


def test_white_space_makes_no_difference() -> None:
    old = blocks("One two\nthree.\n\n```\na\n  b\n```")
    new = blocks("- One  two three.\n\n```\na b\n```")
    assert move(old, new, 0, 1) == [0, 1]


def test_similar_text_has_changed() -> None:
    old = text("Intro", HOUR, "End")
    assert move(old, text("Intro", "Other words entirely.", DAY, "End"), 1) == [2]
    assert move(old, text("Intro", "Other words entirely.", "End"), 1) == [None]


@pytest.mark.parametrize(("new", "found"), [("a b c x y", 0), ("a b x y z", None)])
def test_the_limit_is_60_percent(new: str, found: int | None) -> None:
    assert move(text("a b c d e"), text(new), 0) == [found]


def test_the_best_match_wins_then_the_nearest() -> None:
    old = text("Intro", HOUR, "End")
    better = HOUR + " Always."
    assert move(old, text("Intro", DAY, "End", better), 1) == [3]
    assert move(old, text("New", DAY, "New too", "Intro", DAY, "End"), 1) == [4]


def test_a_new_block_is_used_once() -> None:
    old = text(HOUR, HOUR + " Always.")
    assert move(old, text(DAY), 0, 1) == [0, None]
    assert move(old, text(HOUR + " Always. Truly."), 0, 1) == [None, 0]


def test_a_block_that_kept_its_text_is_not_used_for_another() -> None:
    assert move(text(HOUR, DAY), text(DAY), 0, 1) == [None, 0]


def test_split_and_merged() -> None:
    first, second = "The cache holds the ten last answers.", "It is emptied at every start."
    whole, parts = text(f"{first} {second}"), text(first, second)
    assert move(whole, parts, 0) == [0]
    assert move(parts, whole, 0, 1) == [0, None]


def gone(words: str, quote: str, copy: int = 0) -> Place:
    return Place(None, words, key_of(words), key_of(quote), copy)


def test_a_removed_text_that_returns() -> None:
    new = text("New", DAY, HOUR)
    assert where(go([gone(DAY, HOUR)], [], new), new) == [1]
    assert where(go([gone("Something else.", HOUR)], [], new), new) == [2]
    lost = gone(HOUR + " Always.", "x")
    assert go([lost], [], new) == [lost]


def test_removed_copies_return_in_order() -> None:
    both, one = text(HOUR, "Between", HOUR), text(HOUR, "New")
    first, second = go([first_place(both[0]), first_place(both[2])], both, text("Else"))
    assert (first.line, first.copy, second.line, second.copy) == (None, 0, None, 1)
    for places, expected in (([first, second], [0, 2]), ([second], [2]), ([first], [0])):
        assert where(go(places, text("Else"), both), both) == expected
    first, second = go([first, second], text("Else"), one)
    assert (first.line, second.line, second.copy) == (1, None, 1)
    assert where(go([first, second], one, both), both) == [0, 2]


def test_a_removed_text_returns_only_to_a_new_copy() -> None:
    old, twice = text(HOUR), text(HOUR, HOUR)
    assert where(go([gone(HOUR, HOUR)], old, old), old) == [None]
    assert where(go([gone(HOUR, HOUR)], old, twice), twice) == [1]


def test_a_line_that_is_no_longer_a_block_is_looked_up_by_its_text() -> None:
    new = text("New", HOUR)
    place = first_place(Block(99, 99, HOUR))
    assert where(go([place], text("Old"), new), new) == [1]
    assert where(go([place], text("Old"), text("New")), new) == [None]


def test_a_long_text_is_shown_cut_and_compared_whole() -> None:
    long = "x " * 6000
    old, new = text(long + "a"), text(long + "  a", long + "b")
    [place] = go([first_place(old[0])], old, new)
    assert (place.line, place.key) == (1, place.quote_key)
    assert place.text == long[: carrying.MAX_SHOWN] + "\u2026 [2003 more characters]"
    [place] = go([first_place(old[0])], old, new[1:])
    assert place.line == 3 and place.key != place.quote_key
    size = carrying.MAX_SHOWN + 1
    assert move(text("a" * size), text("b" * size), 0) == [None]


def test_a_text_goes_where_it_goes_whatever_else_has_comments() -> None:
    old = text("one two three four five", "one two three four six")
    new = text("one two three four six more")
    assert move(old, new, 0, 1) == [None, 0]
    assert move(old, new, 0) == [None]


def test_a_returned_text_does_not_push_another_out() -> None:
    old, new = text(DAY), text(HOUR)
    here = first_place(old[0])
    assert where(go([here], old, new), new) == [0]
    assert where(go([here, gone(HOUR, HOUR)], old, new), new) == [0, 0]


def test_a_large_document_stays_quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(carrying, "MAX_WORK", 1_000_000)
    pick = random.Random(1)
    many = [f"{pick.choice('ab')} {pick.choice('ab')} {n}" for n in range(20_000)]
    long = [" ".join(pick.choices("ab", k=5000)) for _ in range(30)]
    old = text(*many, *["same"] * 5000, *long)
    new = text(*["same"] * 5000, *(line + " new" for line in many), *long[:15])
    started = time.thread_time()
    found = move(old, new, 0, 10_000, 20_001, len(old) - 1)
    assert time.thread_time() - started < 10
    assert found[2] == 1


def test_past_the_limit_the_nearest_are_compared(monkeypatch: pytest.MonkeyPatch) -> None:
    old = text(*(f"{HOUR} {n}" for n in range(100)))
    new = text(*(f"{DAY} {n}" for n in range(100)))
    assert move(old, new, 0, 50, 99) == [0, 50, 99]
    monkeypatch.setattr(carrying, "MAX_WORK", 100)
    assert move(old, new, 0, 50) == [0, None]
    assert move(old, new, 50) == [50]


def test_blocks_without_comments_do_not_use_up_the_limit() -> None:
    old = text(*(f"{n} " * 499 + "a" for n in range(45)))
    new = text(*(f"{n} " * 499 + "b" for n in range(45)))
    for n in (0, 20, 44):
        assert move(old, new, n) == [n]


def test_there_is_a_limit_on_time_too(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(carrying, "SECONDS_TO_COMPARE", -1.0)
    assert move(text("Same", HOUR), text("Same", DAY), 0, 1) == [0, None]


def test_many_threads_on_many_copies_stay_quick() -> None:
    old, new = text("Else"), text(*["a"] * 100_000)
    places = [gone("a", "a", copy) for copy in range(0, 100_000, 50)]
    started = time.thread_time()
    assert where(go(places[:3], old, new), new) == [0, 50, 100]
    assert [place.line for place in go(places, old, new)] == [2 * p.copy + 1 for p in places]
    assert time.thread_time() - started < 5


def test_many_threads_on_a_long_text_stay_quick() -> None:
    long = "word " * 200_000
    old, new = text(long), text("New", long)
    started = time.thread_time()
    places = go([first_place(old[0])] * 5000, old, new)
    assert {place.line for place in places} == {3}
    assert time.thread_time() - started < 3
