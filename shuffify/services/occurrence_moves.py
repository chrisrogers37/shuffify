"""Plan and check an in-place reorder that keeps every row's ``added_at``.

Spotify's replace write gives every row a new ``added_at``; a positional move
(``range_start``/``insert_before``) does not. These helpers are pure: they
compute the moves for a permutation given as per-slot source indices, and
compare what Spotify returns with the rows each slot should hold. Nothing
here talks to Spotify.
"""

from typing import List, Optional, Sequence, Tuple

Fingerprint = Tuple[str, Optional[str]]


def plan_moves(sources: Sequence[Optional[int]]) -> List[Tuple[int, int]]:
    """Moves of one row, as (range_start, insert_before), that turn the
    baseline order into the slot order ``sources`` (baseline index per slot).

    ``insert_before`` follows Spotify: the index in the list before the row
    is taken out. Only a pure permutation can be moved; adds and removals
    need a different write, so None entries or a non-permutation raise
    ValueError.
    """
    if any(source is None for source in sources) or sorted(sources) != list(range(len(sources))):
        raise ValueError("Only a rearrangement of the existing rows can be moved in place.")
    current = list(range(len(sources)))
    moves = []
    for slot, want in enumerate(sources):
        at = current.index(want)
        if at == slot:
            continue
        moves.append((at, slot + 1 if at < slot else slot))
        current.insert(slot, current.pop(at))
    return moves


def apply_moves(rows: Sequence, moves: Sequence[Tuple[int, int]]) -> list:
    """Apply ``plan_moves`` output the way Spotify does, for checking."""
    rows = list(rows)
    for start, before in moves:
        row = rows.pop(start)
        rows.insert(before - 1 if before > start else before, row)
    return rows


def fingerprints(tracks: Sequence[dict]) -> List[Fingerprint]:
    """(uri, added_at) per row: the identity Spotify lets us observe."""
    return [(track["uri"], track.get("added_at")) for track in tracks]


def verify_occurrences(
    baseline: Sequence[Fingerprint],
    sources: Sequence[int],
    observed: Sequence[Fingerprint],
) -> bool:
    """True when each slot holds the very row (same URI *and* added_at) that
    ``sources`` assigned to it.

    A URI-only comparison cannot see two copies swap. Rows with the same
    fingerprint are indistinguishable, so their swap is not a difference.
    """
    return [baseline[source] for source in sources] == list(observed)
