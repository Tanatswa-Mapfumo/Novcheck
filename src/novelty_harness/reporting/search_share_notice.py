"""ADR-159: what became of every target's guaranteed searches, as the reader is told it.

Plain report data. ``application/search_share.py`` works it out from the sealed search
result after the report is accepted; no gate, finding or request reads it. None for every
run made without the setting, and then no report byte changes.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ShareCounts:
    answered: int = 0
    failed: int = 0
    not_run: int = 0


@dataclass(frozen=True)
class ShareSearch:
    state: str
    reason: str = ""  # why it was not sent
    asked: int | None = None  # results asked for, None when nothing tells
    kept: int = 0


@dataclass(frozen=True)
class ShareRow:
    target_id: str
    combination: bool
    required: int
    searches: tuple[ShareSearch, ...]
    extras: ShareCounts
    cut_short: bool
    nothing_found: bool


@dataclass(frozen=True)
class SearchShareNotice:
    """Without ``rows`` nothing could be worked out."""

    part_searches: int = 0
    combination_searches: int = 0
    fits: bool = False
    rows: tuple[ShareRow, ...] = ()
    later_steps: ShareCounts = ShareCounts()
    # Whether the run's settings and its own record file say the same.
    confirmed: bool = False
