"""Plan and check an in-place reorder that keeps every row's ``added_at``.

Spotify's replace write gives every row a new ``added_at``; a positional move
(``range_start``/``insert_before``) does not. These helpers are pure: they
compute the moves for a permutation given as per-slot source indices, and
compare what Spotify returns with the rows each slot should hold. Nothing
here talks to Spotify.
"""

from bisect import bisect_left
from typing import List, Optional, Sequence, Tuple

Fingerprint = Tuple[str, Optional[str]]

# At 200 ms per request this budgets 150 s of provider I/O within the
# worker's 240 s attempt, leaving room for checkpoints and latency.
_POSITIONAL_REQUEST_BUDGET = 750


def _stationary_sources(sources: Sequence[Optional[int]]) -> set[int]:
    """Find a longest increasing subsequence of baseline indices to leave in place."""
    if any(source is None for source in sources) or sorted(sources) != list(range(len(sources))):
        raise ValueError("Only a rearrangement of the existing rows can be moved in place.")
    tails = []
    tail_slots = []
    previous = [-1] * len(sources)
    for slot, source in enumerate(sources):
        rank = bisect_left(tails, source)
        if rank:
            previous[slot] = tail_slots[rank - 1]
        if rank == len(tails):
            tails.append(source)
            tail_slots.append(slot)
        else:
            tails[rank] = source
            tail_slots[rank] = slot

    stationary = set()
    slot = tail_slots[-1] if tail_slots else -1
    while slot != -1:
        stationary.add(sources[slot])
        slot = previous[slot]
    return stationary


def positional_save_fits_budget(sources: Sequence[int], *, read_page_size: int) -> bool:
    """Estimate playlist requests for an uninterrupted save with full Spotify pages.

    Preparation and service readback each scan once. The journal uses paired
    scans for freezing, opening and closing dispatch, accepting the step,
    preflighting each move, and final worker verification before publication.
    Each scan is bracketed by two metadata reads,
    and each pair includes a final metadata check. Retries and short pages
    remain subject to the worker's existing deadlines and retry budgets.
    """
    rows = len(sources)
    pages = max(1, (rows + read_page_size - 1) // read_page_size)
    scan = pages + 2
    paired_scan = 2 * scan + 1
    moves = rows - len(_stationary_sources(sources))
    requests = 2 * scan + (5 + moves) * paired_scan + moves
    return requests <= _POSITIONAL_REQUEST_BUDGET


def plan_moves(sources: Sequence[Optional[int]]) -> List[Tuple[int, int]]:
    """Moves of one row, as (range_start, insert_before), that turn the
    baseline order into the slot order ``sources`` (baseline index per slot).

    ``insert_before`` follows Spotify: the index in the list before the row
    is taken out. Only a pure permutation can be moved; adds and removals
    need a different write, so None entries or a non-permutation raise
    ValueError. Rows retained in baseline order stay in place relative to
    one another, minimizing the number of single-row writes.
    """
    stationary = _stationary_sources(sources)
    anchors = (source for source in sources if source in stationary)
    anchor = next(anchors, None)
    current = list(range(len(sources)))
    moves = []
    for source in sources:
        if source == anchor:
            anchor = next(anchors, None)
            continue
        start = current.index(source)
        before = len(current) if anchor is None else current.index(anchor)
        moves.append((start, before))
        current.insert(before - 1 if start < before else before, current.pop(start))
    return moves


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
