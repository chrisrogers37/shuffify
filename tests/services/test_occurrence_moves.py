"""In-place moves keep each row's added_at; verification sees duplicate swaps."""

import itertools

import pytest

from shuffify.services.occurrence_moves import (
    fingerprints,
    plan_moves,
    verify_occurrences,
)

ROWS = [("K", "2024-05"), ("O", "2020-01"), ("H", "2024-04"), ("I", "2024-03"), ("N", "2024-06")]


def apply_moves(rows, moves):
    """Apply ``plan_moves`` output the way Spotify does, for checking."""
    rows = list(rows)
    for start, before in moves:
        row = rows.pop(start)
        rows.insert(before - 1 if before > start else before, row)
    return rows


def test_fixture_moves_the_new_copy_first_and_keeps_the_pinned_original():
    sources = [4, 1, 0, 2, 3]  # [N, O, K, H, I]
    moves = plan_moves(sources)
    assert [ROWS[i][0] for i in sources] == ["N", "O", "K", "H", "I"]
    assert apply_moves(ROWS, moves) == [ROWS[i] for i in sources]
    assert moves == [(4, 0), (2, 1)]  # N to the front, then O back to slot 1


@pytest.mark.parametrize("sources", list(itertools.permutations(range(5)))[::7])
def test_every_permutation_is_reached_by_moves(sources):
    assert apply_moves(ROWS, plan_moves(sources)) == [ROWS[i] for i in sources]


def test_identity_needs_no_moves():
    assert plan_moves([0, 1, 2]) == []


@pytest.mark.parametrize("sources", [[0, None], [0, 0], [1, 2]])
def test_adds_removals_and_repeats_are_not_movable(sources):
    with pytest.raises(ValueError):
        plan_moves(sources)


def test_verification_tells_swapped_duplicates_apart_by_added_at():
    baseline = [("d", "old"), ("d", "new")]
    assert verify_occurrences(baseline, [0, 1], [("d", "old"), ("d", "new")])
    assert not verify_occurrences(baseline, [0, 1], [("d", "new"), ("d", "old")])


def test_copies_with_one_fingerprint_are_interchangeable():
    baseline = [("d", "same"), ("d", "same")]
    assert verify_occurrences(baseline, [1, 0], [("d", "same"), ("d", "same")])


def test_a_replace_write_that_reset_added_at_does_not_verify():
    baseline = fingerprints([{"uri": "d", "added_at": "2020"}, {"uri": "x", "added_at": "2021"}])
    assert not verify_occurrences(baseline, [0, 1], [("d", "2026"), ("x", "2026")])
