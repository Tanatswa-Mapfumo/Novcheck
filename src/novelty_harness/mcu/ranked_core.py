"""ADR-134 (Proposed, opt-in): at most N core targets, the rest kept as elements by rank.

Research rule ``ranked-core-v1``. Applied after the alignment call, before the
reconciliation plan, only when the count would pass the run's maximum of targets.

The count is the upper bound the finish check can reach: every settled pair, every
unpaired part of either reading, and every combination of both readings. When it is
over the maximum, the targets are ranked in this fixed order and the first ones are
kept as core:

1. combinations (both readings);
2. settled pairs whose parts are not step-like;
3. unpaired members of a combination that are not step-like;
4. step-like parts (pairs, then unpaired), where a part is step-like when every quote of
   it is written as a sequence ("step 2", "first", "then", "finally", a numbered item);
5. the rest.

Inside a tier: pairs by how many combination links name them, then by features; an
unpaired part first when the other reading has a part whose label shares a plain word
with its label, then by links, features, reading and id. A combination left with fewer
than two core members is no longer a target; its place goes to the next part in line.
An open pair (UNRESOLVED or DISTINCT) never moves a target: each part keeps its own
place, so a weak open partner neither rides in on a true part nor drags one out. When the
cut falls between the two parts of any pair, the pair is written on the element's row
(``cut_pairs``: the core part and the relation), and the report names it on the core
part, so an open question the cap set aside is never dropped silently.

Nothing leaves the record. A part beyond the cut is an element: its features are
carried onto every remaining combination of its reading that held it (feature id
``rank:{reading}:{part}:{feature}``), so a source must show them before that combination
is found to exist; a part with no features, or that no remaining combination held, is
listed only. A
combination beyond the cut is listed only. Each element is written to
``part-scope-v1.json`` under ``ranked_elements`` with its rank and depth, and the reader
report lists every one.

The rule never removes a part by its shape: sequence wording only lowers the rank, so a
wrong mark costs depth above the maximum, and the report shows it.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import ConfigDict

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.mcu import MCUFeature
from novelty_harness.mcu.alignment import (
    CONFIRMED_NOTE,
    DecompositionAlignment,
    _plain_words,  # pyright: ignore[reportPrivateUsage]
)
from novelty_harness.mcu.models import CombinationCandidate, MCUCandidate, MCUDecomposition

Reading = Literal["A", "B"]
READINGS: tuple[Reading, Reading] = ("A", "B")
Tier = Literal["combination", "pair", "member", "step-like", "other"]
FEATURE_PREFIX = "rank"
TIERS: tuple[Tier, ...] = ("combination", "pair", "member", "step-like", "other")
UNSETTLED = frozenset({"UNRESOLVED", "DISTINCT"})
# Sequence wording, taken as written. Only lowers a part's rank; never removes it.
# A sequence word counts only where it opens the sentence or clause, so "a first valve",
# "next to the tank" or "the pump then fills" do not (review round 1, m5).
_STEP_NUMBER = r"(\d+|one|two|three|four|five|six|seven|eight|nine|ten)"
SEQUENCE_WORDING = re.compile(
    r"\bstep\s*" + _STEP_NUMBER + r"\b"
    r"|(^|[.;:]\s*|,\s*and\s+)(first|then|next|finally|afterwards|thereafter|subsequently)\b"
    r"|^\s*\(?(\d+|[ivx]{1,4}|[a-h])[.)]\s",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RankedElement:
    """One target beyond the cut, kept as an element."""

    reading: Reading
    item_id: str
    label: str
    kind: Literal["part", "combination"]
    tier: Tier
    rank: int  # its place in the order, from 1
    carried_to: tuple[str, ...]  # combinations its features were carried onto
    features: int
    # Pairs the cut fell across: ("A:<core part id>", relation), so the report can name
    # an open question (UNRESOLVED, DISTINCT) or a shown pair the cap set aside.
    cut_pairs: tuple[tuple[str, str], ...] = ()

    def record(self) -> dict[str, object]:
        return {
            "reading": self.reading,
            "item_id": self.item_id,
            "label": self.label,
            "kind": self.kind,
            "tier": self.tier,
            "rank": self.rank,
            "carried_to": list(self.carried_to),
            "features": self.features,
            "cut_pairs": [list(p) for p in self.cut_pairs],
        }


@dataclass(frozen=True)
class _Unit:
    tier: Tier
    key: tuple[object, ...]
    members: tuple[tuple[Reading, str], ...]  # one part, a settled pair, or a combination
    combination: bool = False


def step_like(candidate: MCUCandidate) -> bool:
    return all(SEQUENCE_WORDING.search(q) for q in candidate.source_support)


def settled_pairs(aligned: DecompositionAlignment) -> list[tuple[str, str]]:
    """Pairs settled as one part: equivalent, or confirmed by the alignment call."""
    found = [
        (p.left_mcu_id, p.right_mcu_id)
        for p in aligned.pairs
        if p.relation == "EQUIVALENT"
        or (CONFIRMED_NOTE in p.structural_reasons and p.relation not in UNSETTLED)
    ]
    # A part settled twice is counted once, with its first pair (safe: the count only
    # rises).
    seen_l: set[str] = set()
    seen_r: set[str] = set()
    unique: list[tuple[str, str]] = []
    for left, right in found:
        if left in seen_l or right in seen_r:
            continue
        seen_l.add(left)
        seen_r.add(right)
        unique.append((left, right))
    return unique


def upper_bound(
    left: MCUDecomposition, right: MCUDecomposition, aligned: DecompositionAlignment
) -> int:
    pairs = settled_pairs(aligned)
    paired_l = {a for a, _ in pairs}
    paired_r = {b for _, b in pairs}
    return (
        len(pairs)
        + sum(c.mcu.mcu_id not in paired_l for c in left.candidates)
        + sum(c.mcu.mcu_id not in paired_r for c in right.candidates)
        + len(left.combinations)
        + len(right.combinations)
    )


def _links(d: MCUDecomposition, mcu_id: str) -> int:
    return sum(
        mcu_id in (r.subject, r.object) for k in d.combinations for r in k.combination.relationships
    )


def _homes(d: MCUDecomposition, mcu_id: str) -> list[CombinationCandidate]:
    return [k for k in d.combinations if mcu_id in k.combination.member_ids]


def rank_units(
    left: MCUDecomposition, right: MCUDecomposition, aligned: DecompositionAlignment
) -> list[_Unit]:
    """Every target in the fixed order (ADR-134)."""
    reads: dict[Reading, MCUDecomposition] = {"A": left, "B": right}
    by_id: dict[Reading, dict[str, MCUCandidate]] = {
        r: {c.mcu.mcu_id: c for c in d.candidates} for r, d in reads.items()
    }
    words: dict[Reading, set[str]] = {r: set() for r in reads}
    for r in READINGS:
        d = reads[r]
        for c in d.candidates:
            words[r] |= _plain_words(c.mcu.label)
    other: dict[Reading, Reading] = {"A": "B", "B": "A"}
    units: list[_Unit] = []
    for r in READINGS:
        d = reads[r]
        for k in d.combinations:
            cid = k.combination.combination_id
            units.append(_Unit("combination", (r, cid), ((r, cid),), combination=True))
    pairs = settled_pairs(aligned)
    for a, b in pairs:
        ca, cb = by_id["A"][a], by_id["B"][b]
        tier: Tier = "step-like" if step_like(ca) or step_like(cb) else "pair"
        key = (
            0,
            -(_links(left, a) + _links(right, b)),
            -(len(ca.mcu.features) + len(cb.mcu.features)),
            a,
            b,
        )
        units.append(_Unit(tier, key, (("A", a), ("B", b))))
    paired = {("A", a) for a, _ in pairs} | {("B", b) for _, b in pairs}
    for r in READINGS:
        d = reads[r]
        for c in d.candidates:
            mid = c.mcu.mcu_id
            if (r, mid) in paired:
                continue
            if step_like(c):
                tier = "step-like"
            elif _homes(d, mid):
                tier = "member"
            else:
                tier = "other"
            listed = 0 if _plain_words(c.mcu.label) & words[other[r]] else 1
            key = (1, listed, -_links(d, mid), -len(c.mcu.features), r, mid)
            units.append(_Unit(tier, key, ((r, mid),)))
    order = {t: i for i, t in enumerate(TIERS)}
    return sorted(units, key=lambda u: (order[u.tier], u.key))


def _cut_pairs(
    aligned: DecompositionAlignment, r: Reading, mid: str, kept: set[tuple[Reading, str]]
) -> tuple[tuple[str, str], ...]:
    """Every pair between this element and a core part, with its relation."""
    found: list[tuple[str, str]] = []
    for p in aligned.pairs:
        if r == "A" and p.left_mcu_id == mid and ("B", p.right_mcu_id) in kept:
            found.append((f"B:{p.right_mcu_id}", p.relation))
        elif r == "B" and p.right_mcu_id == mid and ("A", p.left_mcu_id) in kept:
            found.append((f"A:{p.left_mcu_id}", p.relation))
    return tuple(sorted(found))


def apply_ranked_core(
    left: MCUDecomposition,
    right: MCUDecomposition,
    aligned: DecompositionAlignment,
    maximum: int,
) -> tuple[MCUDecomposition, MCUDecomposition, tuple[RankedElement, ...]]:
    """Keep at most ``maximum`` targets as core; return the readings without the parts
    beyond the cut (their features carried) and one row per element. Unchanged, with
    no rows, when the count is within the maximum."""
    if maximum < 1:
        raise ValueError("the maximum of targets must be positive")
    if upper_bound(left, right, aligned) <= maximum:
        return left, right, ()
    reads: dict[Reading, MCUDecomposition] = {"A": left, "B": right}
    units = rank_units(left, right, aligned)
    dropped: set[tuple[Reading, str]] = set()  # combinations no longer targets
    while True:
        live = [
            (i, u) for i, u in enumerate(units) if not (u.combination and u.members[0] in dropped)
        ]
        core = [u for _, u in live[:maximum]]
        kept = {m for u in core if not u.combination for m in u.members}
        newly = {
            u.members[0]
            for u in core
            if u.combination
            and sum(
                (u.members[0][0], m) in kept
                for k in reads[u.members[0][0]].combinations
                if k.combination.combination_id == u.members[0][1]
                for m in k.combination.member_ids
            )
            < 2
        }
        if not newly:
            break
        dropped |= newly
    for r in READINGS:
        if reads[r].candidates and not any(m[0] == r for m in kept):
            # Review round 1 (m4): the run stops here as the finish check would have,
            # rather than go on with a reading that has no parts.
            raise ValueError(f"the ranking cap would leave reading {r} with no parts")
    core_ids = {u.members for u in core}
    rank_of = {u.members: i for i, u in enumerate(units, 1)}
    rows: list[RankedElement] = []
    result: dict[Reading, MCUDecomposition] = {}
    for r in READINGS:
        d = reads[r]
        gone = {mid for mid in (c.mcu.mcu_id for c in d.candidates) if (r, mid) not in kept}
        gone_k = {
            k.combination.combination_id
            for k in d.combinations
            if (r, k.combination.combination_id) in dropped
            or ((r, k.combination.combination_id),) not in core_ids
        }
        carry: dict[str, list[MCUFeature]] = {}
        for c in d.candidates:
            mid = c.mcu.mcu_id
            if mid not in gone:
                continue
            unit = next(u for u in units if (r, mid) in u.members)
            # A part with no features carries nothing, so it is listed only (review
            # round 1, M1), never "checked with" a combination.
            holders = (
                tuple(
                    k.combination.combination_id
                    for k in _homes(d, mid)
                    if k.combination.combination_id not in gone_k
                )
                if c.mcu.features
                else ()
            )
            for holder in holders:
                carry.setdefault(holder, []).extend(
                    MCUFeature(
                        feature_id=f"{FEATURE_PREFIX}:{r}:{mid}:{f.feature_id}",
                        concept=f.concept,
                    )
                    for f in c.mcu.features
                )
            rows.append(
                RankedElement(
                    r,
                    mid,
                    c.mcu.label,
                    "part",
                    unit.tier,
                    rank_of[unit.members],
                    holders,
                    len(c.mcu.features),
                    _cut_pairs(aligned, r, mid, kept),
                )
            )
        combos: list[CombinationCandidate] = []
        for k in d.combinations:
            kid = k.combination.combination_id
            if kid in gone_k:
                own: tuple[tuple[Reading, str], ...] = ((r, str(kid)),)
                rows.append(
                    RankedElement(
                        r,
                        kid,
                        k.combination.label,
                        "combination",
                        "combination",
                        rank_of[own],
                        (),
                        len(k.combination.features),
                    )
                )
                continue
            members = tuple(m for m in k.combination.member_ids if m not in gone)
            links = tuple(
                x
                for x in k.combination.relationships
                if x.subject not in gone and x.object not in gone
            )
            combination = k.combination.model_copy(
                update={
                    "member_ids": members,
                    "relationships": links,
                    "features": (*k.combination.features, *carry.get(kid, ())),
                }
            )
            combos.append(k.model_copy(update={"combination": combination}))
        result[r] = MCUDecomposition.model_validate(
            {
                **d.model_dump(),
                "candidates": [c.model_dump() for c in d.candidates if c.mcu.mcu_id not in gone],
                "combinations": [k.model_dump() for k in combos],
            }
        )
    rows.sort(key=lambda e: e.rank)
    return result["A"], result["B"], tuple(rows)


RANKED_CUT_RECORD = "mcu_ranked_cut.json"


class CutOpenPair(ContractModel):
    """Step 2: an open pair (UNRESOLVED or DISTINCT) between a core part and an element.
    The core part is named by its reading's strategy and its id in that reading."""

    model_config = ConfigDict(frozen=True)
    strategy: Literal["INDEPENDENCE_FOCUSED", "RELATIONSHIP_FOCUSED"]
    mcu_id: str
    element_id: str
    relation: Literal["UNRESOLVED", "DISTINCT"]


class RankedCut(ContractModel):
    """Step 2: every open pair the cap cut, written whenever the rule is on (empty when
    nothing was cut), so the disagreement scope can withhold "new" on each core part."""

    model_config = ConfigDict(frozen=True)
    rule: Literal["ranked-core-v1"] = "ranked-core-v1"
    open_pairs: tuple[CutOpenPair, ...] = ()


def ranked_cut(
    rows: Sequence[RankedElement], left: MCUDecomposition, right: MCUDecomposition
) -> RankedCut:
    strategies = {"A": left.strategy, "B": right.strategy}
    found: set[tuple[str, str, str, str]] = set()
    for row in rows:
        for core, relation in row.cut_pairs:
            if relation not in UNSETTLED:
                continue
            reading, _, mid = core.partition(":")
            found.add((strategies[reading], mid, row.item_id, relation))
    return RankedCut(
        open_pairs=tuple(
            CutOpenPair.model_validate({"strategy": s, "mcu_id": m, "element_id": e, "relation": r})
            for s, m, e, r in sorted(found)
        )
    )


def ranked_records(rows: Sequence[RankedElement]) -> list[dict[str, object]]:
    return [row.record() for row in rows]


def restrict_alignment(
    aligned: DecompositionAlignment, left: MCUDecomposition, right: MCUDecomposition
) -> DecompositionAlignment:
    """The alignment of the core parts: every pair between two kept parts as it was
    (the call is never asked again, and no pair is newly settled), and a kept part whose
    every pair went with an element listed as unmatched."""
    keep_l = {c.mcu.mcu_id for c in left.candidates}
    keep_r = {c.mcu.mcu_id for c in right.candidates}
    pairs = tuple(p for p in aligned.pairs if p.left_mcu_id in keep_l and p.right_mcu_id in keep_r)
    return aligned.model_copy(
        update={
            "pairs": pairs,
            "unmatched_left": tuple(
                c.mcu.mcu_id
                for c in left.candidates
                if not any(p.left_mcu_id == c.mcu.mcu_id for p in pairs)
            ),
            "unmatched_right": tuple(
                c.mcu.mcu_id
                for c in right.candidates
                if not any(p.right_mcu_id == c.mcu.mcu_id for p in pairs)
            ),
        }
    )
