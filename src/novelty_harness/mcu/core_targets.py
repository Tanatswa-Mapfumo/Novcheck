"""ADR-133 (Proposed): core targets (research rule ``core-targets-v1``), first step.

A reading sometimes lists the idea's operating sequence as parts: one combination whose
members are all steps. Each step then becomes a target of its own, and the same idea
splits into very different counts on different runs (run 18: five steps, 13 targets
against 8). The sequence is how the device works, not a contribution beside it.

Applied to each reading after the structural scope (ADR-119) and typed parts (ADR-130)
when named, and before alignment, only when the run names the rule. A combination is a
sequence when all of these hold:

1. every member is a step: a member of this combination only, with features to carry
   and no open questions, named by no link of the combination, and every quote of it
   lies inside the combination's quotes;
2. no candidate of the other reading quotes a sentence a step quotes, unless it is itself
   a step of a sequence that folds there (a sentence the other reading makes a part of its own keeps
   the steps where they are);
3. the reading has exactly one other combination (the device), which keeps at least two
   members that are not steps and has a link of its own between two of its members
   (shape alone cannot tell steps from components; the device is the one with structure),
   and every member of which shares text with a part of the other reading that is not a
   step there (both readings agree the device's members are parts).

A sentence counts as shared when one quote holds the other, or a run of words they share
covers at least half of the shorter quote.

A sequence is folded into the device: its steps leave the parts, the sequence leaves
the combinations, and every feature of every step (and any feature already carried onto
the sequence) is carried onto the device (as ADR-128
carries features), so a source must show them too before the device is found to exist.
Nothing is dropped: each step is recorded as an element of the device and listed in the
report with the depth it received. Otherwise everything stays as it was (the safe side).
"""

import re
from dataclasses import dataclass
from typing import Literal

from novelty_harness.domain.mcu import MCUFeature
from novelty_harness.mcu.alignment import _plain_words  # pyright: ignore[reportPrivateUsage]
from novelty_harness.mcu.models import CombinationCandidate, MCUDecomposition

Reading = Literal["A", "B"]
FEATURE_PREFIX = "seq"


@dataclass(frozen=True)
class FoldedElement:
    reading: Reading
    item_id: str
    label: str
    sequence_id: str  # the folded combination
    device_id: str  # the combination it is now an element of
    features: int  # how many of its features were carried onto the device

    def record(self) -> dict[str, object]:
        return {
            "reading": self.reading,
            "item_id": self.item_id,
            "label": self.label,
            "sequence_id": self.sequence_id,
            "device_id": self.device_id,
            "features": self.features,
        }


def _inside(texts: tuple[str, ...], holders: tuple[str, ...]) -> bool:
    return bool(texts) and all(any(t in h for h in holders) for t in texts)


_WORD = re.compile(r"[a-z0-9]+")


def _longest_run(left: list[str], right: list[str]) -> int:
    best = 0
    previous = [0] * (len(right) + 1)
    for word in left:
        current = [0] * (len(right) + 1)
        for j, other in enumerate(right, 1):
            if word == other:
                current[j] = previous[j - 1] + 1
                best = max(best, current[j])
        previous = current
    return best


def _shares_text(left: str, right: str) -> bool:
    """One quote holds the other, or a run of words they share covers at least half of
    the shorter one (review round 2: a partial overlap counts; a shared component name
    alone does not)."""
    if left in right or right in left:
        return True
    a, b = _WORD.findall(left.casefold()), _WORD.findall(right.casefold())
    shorter = min(len(a), len(b))
    return shorter > 0 and _longest_run(a, b) * 2 >= shorter


def _names(c: object) -> set[str]:
    # Plain label words (ADR-120 amendment: as written, generic nouns and function words
    # dropped), so a looser match never comes from a word that names no particular part.
    return _plain_words(c.mcu.label)  # type: ignore[attr-defined]


def _same_part(left: object, right: object) -> bool:
    """Review round 3: the two parts name one thing. Their labels share a plain word,
    or one quote holds the other (never a partial run, which a differing name passes)."""
    if _names(left) & _names(right):
        return True
    return any(
        q in e or e in q
        for q in left.source_support  # type: ignore[attr-defined]
        for e in right.source_support  # type: ignore[attr-defined]
    )


def _distinct_partners(members: list[object], others: list[object]) -> bool:
    """Every member matches a different part of the other reading (review round 3, m4:
    one whole-device part must not stand in for every member)."""
    taken: dict[int, int] = {}

    def place(i: int, seen: set[int]) -> bool:
        for j, other in enumerate(others):
            if j in seen or not _same_part(members[i], other):
                continue
            seen.add(j)
            if j not in taken or place(taken[j], seen):
                taken[j] = i
                return True
        return False

    return all(place(i, set()) for i in range(len(members)))


def _has_member_link(k: CombinationCandidate) -> bool:
    members = set(k.combination.member_ids)
    return any(r.subject in members and r.object in members for r in k.combination.relationships)


def _homes(d: MCUDecomposition, mcu_id: str) -> list[CombinationCandidate]:
    return [k for k in d.combinations if mcu_id in k.combination.member_ids]


def _linked(d: MCUDecomposition, mcu_id: str) -> bool:
    # A part's own links name features, never parts, so only combination links can.
    return any(
        mcu_id in (r.subject, r.object) for k in d.combinations for r in k.combination.relationships
    )


def _sequences(d: MCUDecomposition) -> dict[str, tuple[str, ...]]:
    """Combination id -> its members, for every combination made only of steps."""
    by_id = {c.mcu.mcu_id: c for c in d.candidates}
    found: dict[str, tuple[str, ...]] = {}
    for k in d.combinations:
        members = k.combination.member_ids
        if all(
            m in by_id
            and not by_id[m].unresolved_questions
            and by_id[m].mcu.features  # a step with nothing to carry stays a part
            and _homes(d, m) == [k]
            and not _linked(d, m)
            and _inside(by_id[m].source_support, k.source_support)
            for m in members
        ):
            found[k.combination.combination_id] = members
    return found


def _fold(
    name: Reading,
    d: MCUDecomposition,
    other: MCUDecomposition,
    other_steps: set[str],
    allowed: set[str] | None = None,
) -> tuple[MCUDecomposition, list[FoldedElement]]:
    sequences = _sequences(d)
    if not sequences:
        return d, []
    by_id = {c.mcu.mcu_id: c for c in d.candidates}
    # Sentences the other reading quotes in a part that is not one of its own steps.
    elsewhere = {
        quote
        for c in other.candidates
        if c.mcu.mcu_id not in other_steps
        for quote in c.source_support
    }
    steps_of = {m for members in sequences.values() for m in members}
    records: list[FoldedElement] = []
    carry: dict[str, list[MCUFeature]] = {}
    gone_c: set[str] = set()
    gone_k: set[str] = set()
    for kid, members in sequences.items():
        if allowed is not None and kid not in allowed:
            continue
        devices = [k for k in d.combinations if k.combination.combination_id != kid]
        if len(devices) != 1:
            continue
        (device,) = devices
        if len([m for m in device.combination.member_ids if m not in steps_of]) < 2:
            continue
        # Review round 2 (H1): shape alone cannot tell steps from components, so the
        # device must be the one with structure: a link of its own between members.
        if not _has_member_link(device):
            continue
        # ...and the other reading must list every device member as a part of its own,
        # each a different part that is not a step there, so the components are what
        # both readings agree on (review round 2, H1; round 3, m3 and m4).
        other_parts = [c for c in other.candidates if c.mcu.mcu_id not in other_steps]
        mine = [c for c in d.candidates if c.mcu.mcu_id not in steps_of]
        device_members = [by_id[m] for m in device.combination.member_ids if m in by_id]
        if not _distinct_partners(list(device_members), list(other_parts)):
            continue
        # Review round 3 (M1): every part of the other reading must name something this
        # reading keeps as a part. A component the other reading lists that is here only
        # in the would-be steps (say a paraphrased battery) means they are not steps.
        if not all(any(_same_part(o, c) for c in mine) for o in other_parts):
            continue
        # ...and most steps must name a device member: steps tell what the device does.
        device_words: set[str] = set()
        for c in device_members:
            device_words |= _names(c)
        naming = sum(1 for m in members if _names(by_id[m]) & device_words)
        if naming * 2 < len(members):
            continue
        if any(
            _shares_text(q, e) for m in members for q in by_id[m].source_support for e in elsewhere
        ):
            continue
        did = device.combination.combination_id
        # The sequence's own carried features (ADR-128, ADR-130) go with it.
        sequence = next(k for k in d.combinations if k.combination.combination_id == kid)
        carry.setdefault(did, []).extend(sequence.combination.features)
        for m in members:
            features = by_id[m].mcu.features
            carry.setdefault(did, []).extend(
                MCUFeature(
                    feature_id=f"{FEATURE_PREFIX}:{name}:{m}:{f.feature_id}", concept=f.concept
                )
                for f in features
            )
            records.append(FoldedElement(name, m, by_id[m].mcu.label, kid, did, len(features)))
            gone_c.add(m)
        gone_k.add(kid)
    if not records:
        return d, []
    combos: list[CombinationCandidate] = []
    for k in d.combinations:
        kid = k.combination.combination_id
        if kid in gone_k:
            continue
        extra = carry.get(kid)
        if extra:
            k = k.model_copy(
                update={
                    "combination": k.combination.model_copy(
                        update={"features": (*k.combination.features, *extra)}
                    )
                }
            )
        combos.append(k)
    folded = MCUDecomposition.model_validate(
        {
            **d.model_dump(),
            "candidates": [c.model_dump() for c in d.candidates if c.mcu.mcu_id not in gone_c],
            "combinations": [k.model_dump() for k in combos],
        }
    )
    return folded, records


def apply_core_targets(
    left: MCUDecomposition, right: MCUDecomposition
) -> tuple[MCUDecomposition, MCUDecomposition, tuple[FoldedElement, ...]]:
    """Fold each reading's operating sequence into its device; the same objects come back
    when nothing folds.

    A reading's steps are exempt from the other reading's cross-reading test only while
    they really fold, so the folds are settled together: start from every sequence
    that could fold and drop any that does not, until nothing changes (review F1)."""
    folding: dict[Reading, set[str]] = {"A": set(_sequences(left)), "B": set(_sequences(right))}
    readings: dict[Reading, MCUDecomposition] = {"A": left, "B": right}
    while True:
        steps = {
            name: {
                m
                for kid, ms in _sequences(readings[name]).items()
                if kid in folding[name]
                for m in ms
            }
            for name in readings
        }
        found: dict[Reading, set[str]] = {
            name: {
                row.sequence_id
                for row in _fold(
                    name,
                    readings[name],
                    readings["B" if name == "A" else "A"],
                    steps["B" if name == "A" else "A"],
                    folding[name],
                )[1]
            }
            for name in readings
        }
        if found == folding:
            break
        folding = found
    a, rows_a = _fold("A", left, right, steps["B"], folding["A"])
    b, rows_b = _fold("B", right, left, steps["A"], folding["B"])
    return a, b, (*rows_a, *rows_b)
