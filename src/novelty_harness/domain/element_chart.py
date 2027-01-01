"""The element chart's and the element rule's plain data (ADR-143 and ADR-144): the
chart's cells, rows, columns and findings, the rule's decision record, its marks and
floor, and the pure text helpers the reader's excerpts use. Standard library only, so
the report can read them without importing evidence or adjudication code; the chart is
built in ``novelty_harness.evidence.element_chart`` and the rule decides in
``novelty_harness.adjudication.element_test``, both of which re-export these names."""

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

CHART_NAME = "element-chart-v1"
# Kinds a finding names apart: when they are the only elements a source does not show,
# the source shows the mechanism, features and links (ruling of 1 Jan 2027, point 4).
SECONDARY_KINDS = frozenset({"PURPOSE", "CONTEXT", "INTENDED_OUTCOME", "TARGET"})


class CellState(StrEnum):
    SHOWN = "SHOWN"
    NOT_SHOWN = "NOT_SHOWN"
    CONTRADICTED = "CONTRADICTED"
    CANNOT_TELL = "CANNOT_TELL"


class Finding(StrEnum):
    ALL_IN_ONE = "ALL_IN_ONE"
    PIECES_SPREAD = "PIECES_SPREAD"
    NOT_SHOWN = "NOT_SHOWN"
    CANNOT_TELL = "CANNOT_TELL"


@dataclass(frozen=True)
class Cell:
    source_id: str
    state: CellState
    passage_ids: tuple[str, ...]
    quote: str | None  # the first cited passage's exact text (SHOWN only)


@dataclass(frozen=True)
class Row:
    commitment_id: str
    kind: str  # the comparison dimension: MECHANISM, FEATURES, RELATIONSHIPS, ...
    text: str
    material: bool
    cells: tuple[Cell, ...]  # one per compared source, in the chart's source order
    # Reader layout (summary only): the element in words (a link's features by name,
    # an arrangement's name once), the words an excerpt is matched on, and the
    # arrangement a member's feature or link sits under in a combination.
    display: str = ""
    match_words: str = ""
    parent: str | None = None

    @property
    def shown_anywhere(self) -> bool:
        return any(c.state == CellState.SHOWN for c in self.cells)


@dataclass(frozen=True)
class Column:
    source_id: str
    title: str
    text_compared: str  # "abstract", "full text" or "abstract and full text"
    context_complete: bool
    verification_state: str
    source_type: str = ""  # the source record's kind (PAPER, PATENT, WEB, ...)
    not_counted: str = ""  # why findings leave this column out; empty when counted
    comparisons: int = 1  # Phase 6 comparisons merged into this column
    classification_ids: tuple[str, ...] = ()  # Phase 6 classifications of this column

    @property
    def counted(self) -> bool:
        return not self.not_counted


@dataclass(frozen=True)
class TargetChart:
    target_id: str
    target_kind: str  # PART or COMBINATION
    columns: tuple[Column, ...]
    rows: tuple[Row, ...]

    def material_rows(self) -> tuple[Row, ...]:
        return tuple(r for r in self.rows if r.material) or self.rows

    def counted_columns(self) -> tuple[int, ...]:
        return tuple(i for i, col in enumerate(self.columns) if col.counted)

    def _shows_all_at(self, i: int) -> bool:
        rows = self.material_rows()
        return bool(rows) and all(r.cells[i].state == CellState.SHOWN for r in rows)

    def shows_all(self) -> tuple[str, ...]:
        """Counted sources that show every material element."""
        return tuple(
            self.columns[i].source_id for i in self.counted_columns() if self._shows_all_at(i)
        )

    def uncounted_showing_all(self) -> tuple[int, ...]:
        """Columns left out of the findings that still show every material element."""
        return tuple(
            i for i, col in enumerate(self.columns) if not col.counted and self._shows_all_at(i)
        )

    def shown_somewhere(self, row: Row) -> bool:
        """Shown by at least one counted source."""
        return any(row.cells[i].state == CellState.SHOWN for i in self.counted_columns())

    def not_showing(self) -> tuple[str, ...]:
        """Sources whose compared text does not show the target: complete context and at
        least one material element not shown or contradicted."""
        return tuple(self.columns[i].source_id for i in self.not_showing_columns())

    def not_showing_columns(self) -> tuple[int, ...]:
        rows = self.material_rows()
        return tuple(
            i
            for i in self.counted_columns()
            if self.columns[i].context_complete
            and any(r.cells[i].state in {CellState.NOT_SHOWN, CellState.CONTRADICTED} for r in rows)
        )

    def only_secondary_missing(self, i: int) -> bool:
        """True when the only material elements column ``i`` does not show are purpose,
        target, context or outcome (it shows the mechanism, every feature and link)."""
        missing = [r for r in self.material_rows() if r.cells[i].state != CellState.SHOWN]
        return bool(missing) and all(r.kind in SECONDARY_KINDS for r in missing)

    @property
    def finding(self) -> Finding:
        rows = self.material_rows()
        counted = self.counted_columns()
        if not counted or not rows:
            return Finding.CANNOT_TELL
        if self.shows_all():
            return Finding.ALL_IN_ONE
        if all(self.shown_somewhere(r) for r in rows):
            return Finding.PIECES_SPREAD
        if len(self.not_showing_columns()) == len(counted):
            return Finding.NOT_SHOWN
        return Finding.CANNOT_TELL


@dataclass(frozen=True)
class ElementChartNotice:
    targets: tuple[TargetChart, ...]

    def get(self, target_id: str) -> TargetChart | None:
        return next((t for t in self.targets if t.target_id == target_id), None)


UNNAMED = "a feature whose name is not in the record"


_STOP = frozenset(
    "the a an and or of to in on for with by from as at is are be its it this that "
    "which when into than then each per via not no".split()
)


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.casefold()) if len(w) > 2 and w not in _STOP}


# H1 (the Mac's read): split only at . ! or ? followed by white space and a capital
# letter, never after a short or dotted word (e.g., i.e., et al., Fig., U.S., J.) and
# never inside a number; when in doubt, do not split.
_ABBREVIATIONS = frozenset(
    "al approx cf dept eq eqs etc fig figs inc ltd mr mrs ms no nos dr prof ref refs resp "
    "sec sect st vol vs".split()
)
# A sentence holding one of these words is never quoted beside "shown".
# A heuristic (J2): a sentence holding one of these is never quoted beside "shown"; the
# evidence section, which prints every cited passage whole, is the backstop.
NEGATIONS = frozenset(
    "not no never without neither nor none cannot nothing lack lacks lacking absent "
    "absence fail fails failed unable unlike instead rather avoid avoids avoided omit "
    "omits omitted omitting except exclude excludes excluding eliminate eliminates".split()
)
_FREE_OF = re.compile(r"\bfree\s+of\b", re.IGNORECASE)
_BOUNDARY = re.compile(r"[.!?]+(?=\s+[A-Z])")


def _splits_here(text: str, end: int) -> bool:
    if text[end - 1] in "!?":
        return True
    words = text[:end].rstrip(".!?").split()
    bare = words[-1].strip("()[]\"'") if words else ""
    return not (not bare or "." in bare or len(bare) <= 3 or bare.casefold() in _ABBREVIATIONS)


def sentences(text: str) -> list[str]:
    """Exact slices of ``text``, split as above."""
    out: list[str] = []
    start = 0
    for match in _BOUNDARY.finditer(text):
        end = match.end()
        if _splits_here(text, end):
            piece = text[start:end].strip()
            if piece:
                out.append(piece)
            start = end
    tail = text[start:].strip()
    if tail:
        out.append(tail)
    return out


def _negated(sentence: str) -> bool:
    words = re.findall(r"[a-z']+", sentence.casefold())
    return bool(_FREE_OF.search(sentence)) or any(
        w in NEGATIONS or w.endswith("n't") for w in words
    )


def excerpt(passage: str, match_words: str) -> str | None:
    """The sentence of the cited passage that holds the most of the element's own words,
    the earliest on a tie; None when no sentence holds any, and a sentence holding a
    negation word is never chosen. Exact text of the passage."""
    wanted = _words(match_words)
    if not wanted:
        return None
    best: tuple[int, str] | None = None
    for sentence in sentences(passage):
        if _negated(sentence):
            continue
        score = len(wanted & _words(sentence))
        if score and (best is None or score > best[0]):
            best = (score, sentence)
    return None if best is None else best[1]


FLOOR = 3  # rulings 3, 11 and 12: distinct related works before "not found" can count
# Gate D marks (one per target under the rule; the policy checks each again).
ELEMENT_EXISTS_LIMIT = "element_test_one_source_shows_all"
ELEMENT_NOT_FOUND_LIMIT = "element_test_not_found_floor_met"
ELEMENT_BELOW_FLOOR_LIMIT = "element_test_not_found_below_floor"
ELEMENT_UNDECIDED_LIMIT = "element_test_undecided"
ELEMENT_MARKS = (
    ELEMENT_EXISTS_LIMIT,
    ELEMENT_NOT_FOUND_LIMIT,
    ELEMENT_BELOW_FLOOR_LIMIT,
    ELEMENT_UNDECIDED_LIMIT,
)
# The policy's record that the debate's verdict differs from the chart's (not applied).
DEBATE_DIFFERS_PREFIX = "element_test_debate_would_say_"
# Ruling 15 (a): one mark per source family not searched (no registered provider) beside a
# "potentially new" under the rule; the reader never prints that verdict without them.
UNSEARCHED_PREFIX = "element_test_not_searched_"

DecisionKind = Literal["EXISTS", "NOT_FOUND", "BELOW_FLOOR", "UNDECIDED"]


@dataclass(frozen=True)
class ElementDecision:
    kind: DecisionKind
    # EXISTS: the classification ids of the sources that show every element, and their
    # cited passage ids; NOT_FOUND / BELOW_FLOOR: every compared classification id.
    classification_ids: tuple[str, ...]
    passage_ids: tuple[str, ...]
    sources: int  # distinct counted sources
    # Why an UNDECIDED decision is undecided, for the reader's words: "GUARD" (one
    # source shows every element but its comparison is not decisive or fully supported,
    # m2), "OPEN" (a counted comparison is unassessable, unresolved or contradictory,
    # ruling 11 b), "HELD" (ruling 10), or "" (anything else).
    reason: str = ""
    floor_works: int = 0  # rulings 11 a, 12 and 13: distinct works on the floor (the target's)
    unrelated: int = 0  # counted sources with a gap left off the floor (not a near miss)
    # Ruling 13's record: each floor work of the target, recomputed from the sealed packet
    # at 0 calls (it is not stored); nothing in the rule reads it.
    floor: tuple["FloorWork", ...] = ()
    # Ruling 16: related works with a named gap that the target's own searches (or a
    # member's) did not find; recorded and counted by the reader, never on the floor.
    elsewhere: tuple["FloorWork", ...] = ()
    # Related works some source of which has no recorded routing: never on the floor.
    unrouted: tuple["FloorWork", ...] = ()

    @property
    def mark(self) -> str:
        return {
            "EXISTS": ELEMENT_EXISTS_LIMIT,
            "NOT_FOUND": ELEMENT_NOT_FOUND_LIMIT,
            "BELOW_FLOOR": ELEMENT_BELOW_FLOOR_LIMIT,
            "UNDECIDED": ELEMENT_UNDECIDED_LIMIT,
        }[self.kind]


@dataclass(frozen=True)
class FloorWork:
    """One floor work, for scoring a stricter floor at 0 calls (the build thread's
    addition to ruling 13). Nothing in the rule reads it."""

    work: str
    source_ids: tuple[str, ...]
    relations: tuple[str, ...]
    shows: tuple[str, ...]  # allow-list element ids shown in the work's columns
    misses: tuple[str, ...]  # allow-list element ids not shown or contradicted


# n3: the kinds of row whose absence is a real gap (mechanism, feature or link).
GAP_KINDS = frozenset({"MECHANISM", "ARCHITECTURE", "FEATURES", "RELATIONSHIPS", "CONTROL_FLOW"})


def real_gap(chart: TargetChart, i: int) -> bool:
    """Column ``i`` does not show (or contradicts) a mechanism, feature or link: an
    allow-list of kinds (n3), so a problem, constraint or test row is never a gap."""
    return any(
        r.kind in GAP_KINDS and r.cells[i].state in {CellState.NOT_SHOWN, CellState.CONTRADICTED}
        for r in chart.material_rows()
    )


def held_by_ruling_10(chart: TargetChart) -> tuple[int, ...]:
    """Ruling 10: counted columns whose only elements not shown (or contradicted) are
    purpose, target, context or outcome, whatever else cannot be told in them."""
    return tuple(i for i in chart.not_showing_columns() if not real_gap(chart, i))
