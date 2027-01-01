"""ADR-119 (Proposed): steps and the whole configuration are not parts.

Applied to the two decompositions after they are accepted and before alignment, only
for decomposition scope ``part-scope-v3``. Every decision is made on the idea's own
quoted text (excerpts), never on ids or labels, and every candidate or combination
set aside is returned as a record so it can be written down and shown to the reader.

S1, a step: a candidate with no features and no open questions, member of exactly one
combination, named by none of that combination's links, whose every excerpt lies inside
that combination's excerpts. It stays a part otherwise (a step with a feature, or with
text outside its combination). When a combination would keep fewer than two members, it
is set aside too, but only if another combination that is kept, in either reading,
holds all of its excerpts; if not, none of its steps is set aside.

S2, the whole configuration given as a part: a candidate with no open questions whose
excerpts are exactly the excerpts of a kept combination of the other reading, named by
no link of its own reading, and whose removal leaves every combination of its reading
that holds it with at least two members.
"""

from dataclasses import dataclass
from typing import Literal

from novelty_harness.domain.mcu import MCUFeature
from novelty_harness.mcu.models import CombinationCandidate, MCUCandidate, MCUDecomposition

Reading = Literal["A", "B"]
STEP = "step"
WHOLE_CONFIGURATION = "whole-configuration"


@dataclass(frozen=True)
class StructuralSetAside:
    reading: Reading
    rule: Literal["step", "whole-configuration"]
    kind: Literal["candidate", "combination"]
    item_id: str
    label: str
    # Where its text is kept: the reading and combination whose excerpts hold it.
    held_by_reading: Reading
    held_by_combination: str

    def record(self) -> dict[str, str]:
        return {
            "reading": self.reading,
            "rule": self.rule,
            "kind": self.kind,
            "item_id": self.item_id,
            "label": self.label,
            "held_by_reading": self.held_by_reading,
            "held_by_combination": self.held_by_combination,
        }


def _inside(texts: tuple[str, ...], holders: tuple[str, ...]) -> bool:
    return bool(texts) and all(any(t in h for h in holders) for t in texts)


def _named(combination: CombinationCandidate, mcu_id: str) -> bool:
    return any(mcu_id in (r.subject, r.object) for r in combination.combination.relationships)


def _membership(d: MCUDecomposition, mcu_id: str) -> list[CombinationCandidate]:
    return [k for k in d.combinations if mcu_id in k.combination.member_ids]


def _steps(d: MCUDecomposition) -> dict[str, set[str]]:
    """Per combination id, its members that are steps by S1's candidate test."""
    found: dict[str, set[str]] = {}
    for c in d.candidates:
        homes = _membership(d, c.mcu.mcu_id)
        if c.mcu.features or c.unresolved_questions or len(homes) != 1:
            continue
        (home,) = homes
        if not _named(home, c.mcu.mcu_id) and _inside(c.source_support, home.source_support):
            found.setdefault(home.combination.combination_id, set()).add(c.mcu.mcu_id)
    return found


def _rebuild(
    d: MCUDecomposition,
    drop_candidates: set[str],
    drop_combinations: set[str],
    carried: dict[str, tuple[MCUFeature, ...]] | None = None,
) -> MCUDecomposition:
    combos: list[CombinationCandidate] = []
    for k in d.combinations:
        kid = k.combination.combination_id
        if kid in drop_combinations:
            continue
        members = tuple(m for m in k.combination.member_ids if m not in drop_candidates)
        combination = {**k.combination.model_dump(), "member_ids": members}
        if carried and kid in carried:  # ADR-128
            combination["features"] = (*k.combination.features, *carried[kid])
        combos.append(
            CombinationCandidate.model_validate({**k.model_dump(), "combination": combination})
        )
    return MCUDecomposition.model_validate(
        {
            **d.model_dump(),
            "candidates": [
                c.model_dump() for c in d.candidates if c.mcu.mcu_id not in drop_candidates
            ],
            "combinations": [k.model_dump() for k in combos],
        }
    )


def carried_features(
    readings: dict[Reading, MCUDecomposition], records: tuple[StructuralSetAside, ...]
) -> dict[Reading, dict[str, tuple[MCUFeature, ...]]]:
    """ADR-128: each set-aside candidate's features, keyed by the reading and combination
    that hold its text. A carried feature's id names its candidate, so features of two
    candidates never collide."""
    carried: dict[Reading, dict[str, tuple[MCUFeature, ...]]] = {"A": {}, "B": {}}
    for row in records:
        if row.kind != "candidate":
            continue
        (candidate,) = (c for c in readings[row.reading].candidates if c.mcu.mcu_id == row.item_id)
        features = tuple(
            MCUFeature(
                feature_id=f"carried:{row.reading}:{row.item_id}:{f.feature_id}",
                concept=f.concept,
            )
            for f in candidate.mcu.features
        )
        if features:
            held = carried[row.held_by_reading]
            held[row.held_by_combination] = (*held.get(row.held_by_combination, ()), *features)
    return carried


def _shares_text(c: MCUCandidate, d: MCUCandidate) -> bool:
    """One candidate's excerpt holds, or lies inside, one of the other's."""
    return any(t in u or u in t for t in c.source_support for u in d.source_support)


def _sentences(text: str) -> set[str]:
    flat = " ".join(text.split())
    for mark in ".!?;":
        flat = flat.replace(mark + " ", mark + "\n")
    # Review F5: compared without closing punctuation, so a quote cut before its
    # period still matches.
    return {
        part.strip().rstrip(".!?;").strip()
        for part in flat.split("\n")
        if part.strip().rstrip(".!?;").strip()
    }


def _shares_sentence(c: MCUCandidate, d: MCUCandidate) -> bool:
    """ADR-119 amendment (review F2): one excerpt holds or lies inside the other's, or
    the two quote a common sentence (partly overlapping quotes)."""
    if _shares_text(c, d):
        return True
    mine: set[str] = set()
    for t in c.source_support:
        mine |= _sentences(t)
    return any(mine & _sentences(t) for t in d.source_support)


def apply_structural_scope(
    left: MCUDecomposition,
    right: MCUDecomposition,
    *,
    carry_features: bool = False,
    keep_shared_steps: bool = False,
    steps: bool = True,
) -> tuple[MCUDecomposition, MCUDecomposition, tuple[StructuralSetAside, ...]]:
    """S1 and S2 as described above. With ``keep_shared_steps`` (structural-scope-v2,
    ADR-119 amendment): whenever the outcome sets aside, as steps in both readings, a
    candidate of A (or S2 sets the A one aside) and one of B that share text or a
    sentence, the A candidate is kept, out of S1 and S2,
    as a part and the whole scope is applied again. Kept candidates only grow, so this
    ends; at the end no such pair has left both readings (review F1: the check is on
    the outcome, so a chain through a newly kept combination is caught too).
    ``steps=False`` (ADR-140, typed-decomposition-v1 only): S1 is not applied, S2 is
    (the typed answer decides steps at source; a part restating the other reading's
    whole configuration is still set aside as before)."""
    if not keep_shared_steps:
        return _apply(left, right, carry_features, frozenset(), steps)
    guarded: frozenset[str] = frozenset()
    while True:
        result = _apply(left, right, carry_features, guarded, steps)
        b_by_id = {c.mcu.mcu_id: c for c in right.candidates}
        dropped = {
            name: [
                r.item_id
                for r in result[2]
                if r.reading == name
                and r.kind == "candidate"
                # Review F4: an A candidate S2 sets aside counts as dropped too, and
                # once guarded it is no longer eligible for S2 either.
                and (r.rule == STEP or name == "A")
            ]
            for name in ("A", "B")
        }
        lost = {
            a.mcu.mcu_id
            for a in left.candidates
            if a.mcu.mcu_id in dropped["A"]
            and any(_shares_sentence(a, b_by_id[b]) for b in dropped["B"])
        }
        if not lost:
            return result
        guarded = guarded | lost


def _apply(
    left: MCUDecomposition,
    right: MCUDecomposition,
    carry_features: bool,
    guarded: frozenset[str],
    with_steps: bool = True,
) -> tuple[MCUDecomposition, MCUDecomposition, tuple[StructuralSetAside, ...]]:
    readings: dict[Reading, MCUDecomposition] = {"A": left, "B": right}
    steps = {name: _steps(d) if with_steps else {} for name, d in readings.items()}
    if guarded:  # ADR-119 amendment, structural-scope-v2
        steps["A"] = {k: ids - guarded for k, ids in steps["A"].items() if ids - guarded}
    # Combinations that keep two or more members after their steps leave.
    kept: dict[Reading, list[CombinationCandidate]] = {
        name: [
            k
            for k in d.combinations
            if len(k.combination.member_ids)
            - len(steps[name].get(k.combination.combination_id, ()))
            >= 2
        ]
        for name, d in readings.items()
    }
    records: list[StructuralSetAside] = []
    drop_c: dict[Reading, set[str]] = {"A": set(), "B": set()}
    drop_k: dict[Reading, set[str]] = {"A": set(), "B": set()}
    for name, d in readings.items():
        by_id = {c.mcu.mcu_id: c for c in d.candidates}
        for k in d.combinations:
            kid = k.combination.combination_id
            ids = steps[name].get(kid, set())
            if not ids:
                continue
            holder: tuple[Reading, str] | None = (name, kid)
            if k not in kept[name]:
                holder = next(
                    (
                        (other, h.combination.combination_id)
                        for other in readings
                        for h in kept[other]
                        if h is not k and _inside(k.source_support, h.source_support)
                    ),
                    None,
                )
                if holder is None:
                    continue  # nothing else holds the combination's text: all stay
                drop_k[name].add(kid)
                records.append(
                    StructuralSetAside(name, STEP, "combination", kid, k.combination.label, *holder)
                )
            for mcu_id in sorted(ids, key=[c.mcu.mcu_id for c in d.candidates].index):
                drop_c[name].add(mcu_id)
                records.append(
                    StructuralSetAside(
                        name, STEP, "candidate", mcu_id, by_id[mcu_id].mcu.label, *holder
                    )
                )
    eligible: dict[Reading, dict[str, str]] = {}
    for name, d in readings.items():
        other: Reading = "B" if name == "A" else "A"

        def overlapping(c: MCUCandidate, of: MCUDecomposition) -> list[MCUCandidate]:
            """Candidates (as answered, before S1) sharing any text with c: one of its
            excerpts holds, or lies inside, one of c's excerpts."""
            return [
                x
                for x in of.candidates
                if any(t in u or u in t for t in c.source_support for u in x.source_support)
            ]

        # First every eligible candidate, judged on the readings as S1 left them, so
        # the answer's order never decides which one goes (review R2).
        eligible[name] = {}
        for c in d.candidates:
            mcu_id = c.mcu.mcu_id
            if (
                mcu_id in drop_c[name]
                or c.unresolved_questions
                or (name == "A" and mcu_id in guarded)
            ):
                continue
            # Reviews M2, R1 and R1'': never when any candidate of the other reading, a
            # step S1 sets aside included, shares text with it (a possible counterpart),
            # when another candidate of this reading quotes exactly the same text, or
            # when this reading has it
            # as a combination too.
            if (
                overlapping(c, readings[other])
                or sum(set(x.source_support) == set(c.source_support) for x in d.candidates) > 1
                or any(set(k.source_support) == set(c.source_support) for k in d.combinations)
                or any(_named(k, mcu_id) for k in d.combinations)
            ):
                continue
            match = next(
                (
                    h
                    for h in kept[other]
                    if h.combination.combination_id not in drop_k[other]
                    and set(h.source_support) == set(c.source_support)
                ),
                None,
            )
            if match is not None:
                eligible[name][mcu_id] = match.combination.combination_id
    # Review R1'': S2 sets aside in at most one reading, so through any chain of
    # combinations a part can never leave both readings. If both have candidates,
    # none is set aside.
    if eligible["A"] and eligible["B"]:
        eligible = {"A": {}, "B": {}}
    for name, d in readings.items():
        other = "B" if name == "A" else "A"
        chosen = eligible[name]
        # A combination they would leave with fewer than two members keeps all of them.
        blocked = {
            m
            for k in d.combinations
            if k.combination.combination_id not in drop_k[name]
            and len(set(k.combination.member_ids) - drop_c[name] - set(chosen)) < 2
            for m in k.combination.member_ids
        }
        for c in d.candidates:
            mcu_id = c.mcu.mcu_id
            if mcu_id not in chosen or mcu_id in blocked:
                continue
            drop_c[name].add(mcu_id)
            records.append(
                StructuralSetAside(
                    name,
                    WHOLE_CONFIGURATION,
                    "candidate",
                    mcu_id,
                    c.mcu.label,
                    other,
                    chosen[mcu_id],
                )
            )
    carried: dict[Reading, dict[str, tuple[MCUFeature, ...]]] = (
        carried_features(readings, tuple(records)) if carry_features else {"A": {}, "B": {}}
    )
    rebuilt = {
        name: _rebuild(d, drop_c[name], drop_k[name], carried[name]) for name, d in readings.items()
    }
    for name, held in carried.items():
        kept_ids = {k.combination.combination_id for k in rebuilt[name].combinations}
        if not set(held) <= kept_ids:
            raise ValueError("a set-aside candidate's features have no holding combination")
    return rebuilt["A"], rebuilt["B"], tuple(records)
