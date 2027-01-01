"""ADR-130 (Proposed): typed parts (research rule ``typed-parts-v1``).

A candidate that only restates one of the idea's constraints, claimed benefits or
context, and says nothing of how anything works, is not judged alone. It becomes an
attribute of the parts it names (or of the whole idea when it names none) and is listed
in the report. Applied to each reading after the structural scope (ADR-119) and before
alignment, only when the run names the rule.

A candidate becomes an attribute only when all of these hold:

1. it has no mechanism and no open questions, and no role of its own (purpose,
   intended effect, target or type);
2. its statement only restates framing fields of the idea as ADR-114 reads them (every
   sentence a whole sentence of a field), all of ONE kind: a constraint (type
   ``constraint``), a claimed advantage (``benefit``), or the problem, its users or
   setting, its significance, or the application setting (``context``). A sentence of
   the user's own evidence, a stated unknown or another kind keeps it a part;
3. no link of its reading names it (a combination's or another part's own link);
4. every combination of its reading that holds it keeps at least two other members;
5. a constraint has features to carry and no link of its own; a benefit or context
   is a member of no combination (removing it would loosen the combination).

Otherwise it stays a part exactly as today (the safe side: a part is judged).

Where an attribute goes:

- It attaches to the parts of its own reading whose id, label or feature words it
  shares, or to the members of a combination whose label it shares (the word rules of
  ADR-126 v2, names only, never statements). With no such part it attaches to the
  whole idea.
- A constraint narrows what it is attached to: its features are carried onto every
  combination of its reading that holds it or a part it names (every combination when
  it names none), as ADR-128 carries features, so a source must show them too before a
  combination is found to exist (only stricter). A constraint with no combination to
  carry it stays a part. A constraint does not change a single part's comparison: a
  part is compared at the level the idea states it.
- A benefit or context is a claim about the idea, not a structural feature. It is
  listed with what it is attached to and never checked as a feature.

Every attribute is returned as a record so it is written down and shown to the reader.
"""

import types
from dataclasses import dataclass
from typing import Literal, cast

from novelty_harness.adjudication.disagreement_scope import parts_overlapped_v2
from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.domain.mcu import MCUFeature, MCUGraph
from novelty_harness.mcu.models import CombinationCandidate, MCUCandidate, MCUDecomposition
from novelty_harness.mcu.part_scope import framing_fields, framing_path, sentence_paths

TYPED_PARTS = "typed-parts-v1"
Reading = Literal["A", "B"]
Kind = Literal["constraint", "benefit", "context"]
WHOLE_IDEA = "whole idea"
_KINDS: tuple[tuple[str, Kind], ...] = (
    ("constraints[", "constraint"),
    ("claimed_advantages[", "benefit"),
    ("problem.", "context"),
    ("context.", "context"),
)


@dataclass(frozen=True)
class TypedAttribute:
    reading: Reading
    kind: Kind
    item_id: str
    label: str
    framing_field: str  # the CIR path it restates (a path, never text)
    attached_to: tuple[str, ...]  # part ids of its reading, or (WHOLE_IDEA,)
    carried_onto: tuple[str, ...]  # combinations given its features (constraints)

    def record(self) -> dict[str, object]:
        return {
            "reading": self.reading,
            "kind": self.kind,
            "item_id": self.item_id,
            "label": self.label,
            "framing_field": self.framing_field,
            "attached_to": list(self.attached_to),
            "carried_onto": list(self.carried_onto),
        }


def _kind(path: str) -> Kind | None:
    return next((kind for prefix, kind in _KINDS if path.startswith(prefix)), None)


def _named_by_link(d: MCUDecomposition, mcu_id: str) -> bool:
    """Any link of the reading names it: a combination's, or another part's own."""
    return any(
        mcu_id in (r.subject, r.object) for k in d.combinations for r in k.combination.relationships
    ) or any(
        mcu_id in (r.subject, r.object)
        for c in d.candidates
        if c.mcu.mcu_id != mcu_id
        for r in c.mcu.relationships
    )


def _sentence_kinds(
    statement: str,
    fields: tuple[tuple[str, str], ...],
    original: str | None,
    concepts: list[str],
) -> set[Kind | None]:
    """The kind of the field each sentence restates (None for any other field)."""
    kinds: set[Kind | None] = set()
    for path in sentence_paths(statement, fields, original=original, concepts=concepts):
        kinds.add(_kind(path) if path else None)
    return kinds


def _attribute_kind(
    c: MCUCandidate,
    d: MCUDecomposition,
    fields: tuple[tuple[str, str], ...],
    original: str | None,
) -> tuple[Kind, str] | None:
    mcu = c.mcu
    if (mcu.mechanism and mcu.mechanism.strip()) or c.unresolved_questions:
        return None
    # A part the reading gives a role of its own (a purpose, an effect, a target or a
    # type) stays a part, however its sentence reads.
    if mcu.purpose or mcu.intended_effect or mcu.object_or_target or mcu.types:
        return None
    concepts = [f.concept for f in mcu.features]
    path = framing_path(mcu.statement, fields, original=original, concepts=concepts)
    kind = _kind(path) if path else None
    if path is None or kind is None or _named_by_link(d, mcu.mcu_id):
        return None
    # Every sentence must restate a field of the same kind: a sentence from the
    # user's evidence, an unknown or a field of another kind keeps it a part.
    if _sentence_kinds(mcu.statement, fields, original, concepts) != {kind}:
        return None
    # A constraint narrows what it is carried onto, so it needs features to carry and
    # no links of its own (a link would leave with it).
    if kind == "constraint" and (not mcu.features or mcu.relationships):
        return None
    return kind, path


def _apply_one(
    name: Reading, d: MCUDecomposition, idea: CanonicalIdeaRepresentation
) -> tuple[MCUDecomposition, list[TypedAttribute]]:
    fields = framing_fields(idea)
    found: dict[str, tuple[Kind, str]] = {}
    for c in d.candidates:
        typed = _attribute_kind(c, d, fields, idea.original_input)
        if typed is not None:
            found[c.mcu.mcu_id] = typed
    # Rule 4: a combination must keep two members that are not attributes; if one
    # would not, none of its attribute members leaves it (the safe side).
    for k in d.combinations:
        members = k.combination.member_ids
        if len([m for m in members if m not in found]) < 2:
            for m in members:
                found.pop(m, None)
    # A benefit or context that is a member of a combination stays a part: removing it
    # would loosen the combination with nothing carried in its place (review round 2).
    held = {m for k in d.combinations for m in k.combination.member_ids}
    for m in [m for m, (kind, _) in found.items() if kind != "constraint" and m in held]:
        found.pop(m)
    if not found:
        return d, []
    remaining = [c for c in d.candidates if c.mcu.mcu_id not in found]
    # Names only: a part's id, label and feature words, a combination's label. A
    # statement is not used, since an idea's framing shares phrases with most parts.
    graph = types.SimpleNamespace(
        mcus=[
            types.SimpleNamespace(
                mcu_id=c.mcu.mcu_id, label=c.mcu.label, features=c.mcu.features, statement=""
            )
            for c in remaining
        ],
        combinations=[
            types.SimpleNamespace(
                label=k.combination.label, statement="", member_ids=k.combination.member_ids
            )
            for k in d.combinations
        ],
    )
    by_id = {c.mcu.mcu_id: c for c in d.candidates}
    carry_combos: dict[str, list[MCUFeature]] = {}
    records: list[TypedAttribute] = []
    for c in d.candidates:
        mcu_id = c.mcu.mcu_id
        if mcu_id not in found:
            continue
        kind, path = found[mcu_id]
        text = " ".join((c.mcu.label, c.mcu.statement, *(f.concept for f in c.mcu.features)))
        view = cast(MCUGraph, graph)  # a duck-typed view: names only
        named = tuple(m for m in parts_overlapped_v2(text, view) if m not in found)
        carried: tuple[str, ...] = ()
        if kind == "constraint":
            # A constraint narrows the combinations holding what it names (every
            # combination of the reading when it names nothing), so a source must show
            # it too. With none to carry it, it stays a part (the safe side).
            carried = tuple(
                k.combination.combination_id
                for k in d.combinations
                if not named
                or set(named) & set(k.combination.member_ids)
                # always onto a combination that held it, so none is loosened
                or mcu_id in k.combination.member_ids
            )
            if not carried:
                continue
            for kid in carried:
                carry_combos.setdefault(kid, []).extend(
                    MCUFeature(
                        feature_id=f"typed:{name}:{mcu_id}:{f.feature_id}", concept=f.concept
                    )
                    for f in by_id[mcu_id].mcu.features
                )
        records.append(
            TypedAttribute(
                reading=name,
                kind=kind,
                item_id=mcu_id,
                label=c.mcu.label,
                framing_field=path,
                attached_to=named or (WHOLE_IDEA,),
                carried_onto=carried,
            )
        )
    typed = {row.item_id for row in records}
    if not typed:
        return d, []
    candidates = [c for c in d.candidates if c.mcu.mcu_id not in typed]
    combos: list[CombinationCandidate] = []
    for k in d.combinations:
        members = tuple(m for m in k.combination.member_ids if m not in typed)
        update: dict[str, object] = {"member_ids": members}
        extra = carry_combos.get(k.combination.combination_id)
        if extra:
            update["features"] = (*k.combination.features, *extra)
        combos.append(k.model_copy(update={"combination": k.combination.model_copy(update=update)}))
    rebuilt = MCUDecomposition.model_validate(
        {
            **d.model_dump(),
            "candidates": [c.model_dump() for c in candidates],
            "combinations": [k.model_dump() for k in combos],
        }
    )
    return rebuilt, records


def apply_typed_parts(
    left: MCUDecomposition,
    right: MCUDecomposition,
    idea: CanonicalIdeaRepresentation,
) -> tuple[MCUDecomposition, MCUDecomposition, tuple[TypedAttribute, ...]]:
    """Each reading on its own, as described above. A reading with nothing to type is
    returned unchanged (the same object)."""
    a, rows_a = _apply_one("A", left, idea)
    b, rows_b = _apply_one("B", right, idea)
    return a, b, (*rows_a, *rows_b)
