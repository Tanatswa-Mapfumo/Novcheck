"""ADR-140 (Proposed, opt-in): a typed decomposition answer (decomposition-a/b-v5).

Each reading states the idea's kind and gives every candidate a kind. Operating steps
that a listed component carries are attached to the whole-idea combination, not listed
as parts; behaviours (what a part does or never does) are attached to their part as
features a source must show; parts beyond the stated limit sit as sub-parts of a named
parent, never dropped. The typed answer is checked here at 0 calls, then folded into
the existing MCUDecomposition contract, so every later step reads what it reads today.
Without the rule nothing here runs (decomposition-a/b-v4 stay byte-identical).
"""

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import ConfigDict, Field

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.idea import NonBlankText
from novelty_harness.domain.ids import MCUId
from novelty_harness.domain.mcu import MCUFeature
from novelty_harness.mcu.models import (
    CombinationCandidate,
    MCUCandidate,
    MCUDecomposition,
)
from novelty_harness.mcu.reference_prompts import (
    PART_SCOPE_A_INSTRUCTION,
    PART_SCOPE_B_INSTRUCTION,
)

TYPED_A_VERSION = "decomposition-a-v5"
TYPED_B_VERSION = "decomposition-b-v5"
TYPED_RULE = "typed-decomposition-v1"
TOP_LEVEL_LIMIT = 8  # a limit whose way out is sub-parts, never a preferred count

IdeaKind = Literal["DEVICE", "METHOD", "SOFTWARE", "MATERIAL", "BUSINESS", "MIXED"]
PartKind = Literal["COMPONENT", "FUNCTION", "METHOD_STEP", "CONTENT", "SERVICE_ELEMENT"]
# The step rule is local and keyed on COMPONENT only (build thread, design change 1): a
# step a function, an ingredient or an offer names still stands as a part, so a method
# whose novelty is a step (a mixing or curing step of a material) keeps it as a part.
CARRIERS = frozenset({"COMPONENT"})

_TYPED = """
Typed answer (ADR-140, decomposition v5). This replaces the part-scope text's permission
to list "a step of its operation" as a candidate; everything else above still applies.
1. idea_kind: state what the idea is, from its own words: DEVICE (a physical device or
   system), METHOD (a process or procedure with no device that carries it), SOFTWARE,
   MATERIAL (a material, formulation or composition), BUSINESS, or MIXED.
2. Every candidate has a kind: COMPONENT (a physical part), FUNCTION (a separate thing
   the software or system does: it has its own input or trigger and its own result named
   in the input, and another part or the user calls on it), METHOD_STEP (a step of a
   method), CONTENT (data, a material, an ingredient or a formulation), SERVICE_ELEMENT
   (an offer, channel, price or role of a business idea).
   A FUNCTION is a part. A behaviour is not: a behaviour says how an existing part acts
   or must not act toward other parts ("only the timer switches the lamp", "the sensor
   never switches the lamp itself"). Put a behaviour's exact sentence in that part's
   behaviours list. Never fold separate functions into one part with behaviours.
3. Operating steps: when a listed COMPONENT carries a step (the step's sentence names
   it), the step is NOT a candidate: put its exact sentence, in the input's order, in
   the operation list of the whole-idea combination, with the ids of the candidates it
   involves. A step stands as a METHOD_STEP candidate only when no listed COMPONENT
   carries it, whatever the idea's kind (a step of making a material, or of a method,
   stays a part).
4. A host and what runs in it is one part (a timer running in a microcontroller is the
   timer, with the microcontroller as a feature). When the idea gives the host its own
   job, that job is a behaviour of the same part.
5. Combinations: exactly one combination has whole_idea true; its members are every
   top-level candidate. Add another combination only for a sub-assembly the idea itself
   calls new; a combination with the same members as the whole-idea one is refused.
   "What is new", "how the parts work together" and "the architecture" are the
   whole-idea combination, not further combinations.
6. Limit: at most 8 top-level candidates. This is a limit, not a target: never merge
   or drop parts to meet it. When the idea has more, give the further parts a parent_id
   naming a top-level candidate they belong to; such a sub-part keeps its own quotes and
   is listed in the report with its depth. Sub-parts have no sub-parts.
Native checks: every behaviour and operation sentence is an exact excerpt of the input;
a candidate whose every excerpt is worded as a step is a METHOD_STEP; a METHOD_STEP that
names a listed COMPONENT is refused (attach it as an operation step); more
than 8 top-level candidates, a parent_id that names no top-level candidate, a second
whole-idea combination, or a combination with the whole-idea members are refused.
"""
TYPED_A_INSTRUCTION = PART_SCOPE_A_INSTRUCTION + _TYPED
TYPED_B_INSTRUCTION = PART_SCOPE_B_INSTRUCTION + _TYPED


class TypedCandidate(MCUCandidate):
    model_config = ConfigDict(frozen=True)
    kind: PartKind
    behaviours: tuple[NonBlankText, ...] = ()
    parent_id: MCUId | None = None


class OperationStep(ContractModel):
    model_config = ConfigDict(frozen=True)
    quote: NonBlankText
    involves: tuple[MCUId, ...] = Field(min_length=1)


class TypedCombination(CombinationCandidate):
    model_config = ConfigDict(frozen=True)
    whole_idea: bool = False
    operation: tuple[OperationStep, ...] = ()


class TypedDecomposition(ContractModel):
    model_config = ConfigDict(frozen=True)
    strategy: Literal["INDEPENDENCE_FOCUSED", "RELATIONSHIP_FOCUSED"]
    prompt_version: NonBlankText
    idea_kind: IdeaKind
    candidates: tuple[TypedCandidate, ...]
    global_unknowns: tuple[NonBlankText, ...] = ()
    combinations: tuple[TypedCombination, ...] = ()


# Native rejection messages; each has a note in web/semantic.py for the re-ask.
QUOTE_NOT_IN_INPUT = "typed: a behaviour or operation sentence is not an exact excerpt"
STEP_NOT_TYPED = "typed: a candidate worded only as a step is not a METHOD_STEP"
STEP_CARRIED = "typed: a METHOD_STEP names a listed COMPONENT"
TOO_MANY_TOP_LEVEL = "typed: more than 8 top-level candidates"
BAD_PARENT = "typed: a parent_id names no top-level candidate"
WHOLE_IDEA_COUNT = "typed: not exactly one whole-idea combination"
WHOLE_IDEA_MEMBERS = "typed: the whole-idea combination's members are not the top level"
WHOLE_IDEA_REPEATED = "typed: another combination has the whole-idea members"
OPERATION_ELSEWHERE = "typed: operation steps outside the whole-idea combination"
OPERATION_UNKNOWN_ID = "typed: an operation step involves an unknown candidate"
TYPED_MESSAGES = (
    QUOTE_NOT_IN_INPUT,
    STEP_NOT_TYPED,
    STEP_CARRIED,
    TOO_MANY_TOP_LEVEL,
    BAD_PARENT,
    WHOLE_IDEA_COUNT,
    WHOLE_IDEA_MEMBERS,
    WHOLE_IDEA_REPEATED,
    OPERATION_ELSEWHERE,
    OPERATION_UNKNOWN_ID,
)

_NUMBER = r"(\d+|one|two|three|four|five|six|seven|eight|nine|ten)"
# The same sequence wording ADR-134 uses for "step-like" (at the start of the excerpt).
_STEP_WORDING = re.compile(
    r"^\s*(step\s*" + _NUMBER + r"\b"
    r"|(first|then|next|finally|afterwards|thereafter|subsequently)\b"
    r"|\(?(\d+|[ivx]{1,4}|[a-h])[.)]\s)",
    re.IGNORECASE,
)
_WORD = re.compile(r"[a-z0-9]+")
_GENERIC = frozenset(
    {"the", "a", "an", "and", "of", "with", "in", "for", "to", "its", "unit", "part", "module"}
)


def plain(answer: TypedDecomposition) -> MCUDecomposition:
    """Every candidate and combination as the v4 contract has them (typed fields left
    out), in the answer's order, so grounding, part scope and retention read positions
    that match the answer."""
    return MCUDecomposition(
        strategy=answer.strategy,
        prompt_version=answer.prompt_version,
        candidates=tuple(
            MCUCandidate(
                mcu=c.mcu,
                source_support=c.source_support,
                rationale=c.rationale,
                unresolved_questions=c.unresolved_questions,
            )
            for c in answer.candidates
        ),
        global_unknowns=answer.global_unknowns,
        combinations=tuple(
            CombinationCandidate(combination=k.combination, source_support=k.source_support)
            for k in answer.combinations
        ),
    )


def step_worded(candidate: MCUCandidate) -> bool:
    return all(_STEP_WORDING.search(text) for text in candidate.source_support)


def _names(candidate: TypedCandidate) -> set[str]:
    """The words of a candidate's label that name it (generic words left out)."""
    return {w for w in _WORD.findall(candidate.mcu.label.casefold()) if w not in _GENERIC}


def validate_typed(answer: TypedDecomposition, original: str) -> None:
    """ADR-140 native checks, at 0 calls. Raises ValueError with a TYPED_MESSAGES text."""
    by_id = {c.mcu.mcu_id: c for c in answer.candidates}
    top = [c for c in answer.candidates if c.parent_id is None]
    for c in answer.candidates:
        if any(b not in original for b in c.behaviours):
            raise ValueError(QUOTE_NOT_IN_INPUT)
    for k in answer.combinations:
        if any(step.quote not in original for step in k.operation):
            raise ValueError(QUOTE_NOT_IN_INPUT)
    for c in answer.candidates:
        if c.parent_id is not None and (
            c.parent_id not in by_id or by_id[c.parent_id].parent_id is not None
        ):
            raise ValueError(BAD_PARENT)
    if len(top) > TOP_LEVEL_LIMIT:
        raise ValueError(TOO_MANY_TOP_LEVEL)
    carriers = [c for c in answer.candidates if c.kind in CARRIERS]
    for c in answer.candidates:
        if c.kind != "METHOD_STEP" and step_worded(c):
            raise ValueError(STEP_NOT_TYPED)
        if c.kind == "METHOD_STEP":
            words = set(_WORD.findall(" ".join(c.source_support).casefold()))
            if any(_names(other) and _names(other) <= words for other in carriers):
                raise ValueError(STEP_CARRIED)
    wholes = [k for k in answer.combinations if k.whole_idea]
    if (len(top) >= 2 and len(wholes) != 1) or len(wholes) > 1:
        raise ValueError(WHOLE_IDEA_COUNT)
    top_ids = {c.mcu.mcu_id for c in top}
    for whole in wholes:
        if set(whole.combination.member_ids) != top_ids:
            raise ValueError(WHOLE_IDEA_MEMBERS)
        if any(
            set(k.combination.member_ids) == top_ids for k in answer.combinations if k is not whole
        ):
            raise ValueError(WHOLE_IDEA_REPEATED)
    for k in answer.combinations:
        if k.operation and not k.whole_idea:
            raise ValueError(OPERATION_ELSEWHERE)
        if any(i not in by_id for step in k.operation for i in step.involves):
            raise ValueError(OPERATION_UNKNOWN_ID)


@dataclass(frozen=True)
class TypedRow:
    """What the fold did with one item (ids, kinds and counts only)."""

    item_id: str
    kind: str
    depth: int
    parent: str
    behaviours: int
    steps: int

    def record(self) -> dict[str, object]:
        return {
            "item_id": self.item_id,
            "kind": self.kind,
            "depth": self.depth,
            "parent": self.parent,
            "behaviours": self.behaviours,
            "steps": self.steps,
        }


def _with_support(support: tuple[str, ...], extra: tuple[str, ...]) -> tuple[str, ...]:
    return support + tuple(t for t in dict.fromkeys(extra) if t not in support)


def fold(answer: TypedDecomposition) -> tuple[MCUDecomposition, list[TypedRow]]:
    """The checked typed answer as the v4 contract.

    - A behaviour becomes a feature ``behaviour:N`` of its part (its sentence joins the
      part's support), so a source must show it (Gate A and the comparison read features).
    - A sub-part folds into its parent: its quotes join the parent's support and its
      statement and features become the parent's features ``sub:<id>`` and
      ``sub:<id>:<feature>``; it is listed with depth 2.
    - Operation steps become the whole-idea combination's features ``step:N`` (the
      ADR-128 carried-feature slot), and their sentences join its support.
    - A combination member that is a sub-part is replaced by its parent.
    """
    parent_of = {c.mcu.mcu_id: c.parent_id for c in answer.candidates if c.parent_id}
    subs: dict[str, list[TypedCandidate]] = {}
    for c in answer.candidates:
        if c.parent_id is not None:
            subs.setdefault(c.parent_id, []).append(c)
    rows: list[TypedRow] = []
    candidates: list[MCUCandidate] = []
    for c in answer.candidates:
        if c.parent_id is not None:
            continue
        features = list(c.mcu.features)
        support = _with_support(c.source_support, c.behaviours)
        for n, sentence in enumerate(c.behaviours, 1):
            features.append(MCUFeature(feature_id=f"behaviour:{n}", concept=sentence))
        for sub in subs.get(c.mcu.mcu_id, []):
            sid = sub.mcu.mcu_id
            support = _with_support(support, (*sub.source_support, *sub.behaviours))
            features.append(MCUFeature(feature_id=f"sub:{sid}", concept=sub.mcu.statement))
            features.extend(
                MCUFeature(feature_id=f"sub:{sid}:{f.feature_id}", concept=f.concept)
                for f in sub.mcu.features
            )
            features.extend(
                MCUFeature(feature_id=f"sub:{sid}:behaviour:{n}", concept=b)
                for n, b in enumerate(sub.behaviours, 1)
            )
            rows.append(TypedRow(sid, sub.kind, 2, c.mcu.mcu_id, len(sub.behaviours), 0))
        rows.append(TypedRow(c.mcu.mcu_id, c.kind, 1, "", len(c.behaviours), 0))
        candidates.append(
            MCUCandidate(
                mcu=c.mcu.model_copy(update={"features": tuple(features)}),
                source_support=support,
                rationale=c.rationale,
                unresolved_questions=c.unresolved_questions,
            )
        )
    combinations: list[CombinationCandidate] = []
    for k in answer.combinations:
        members = tuple(dict.fromkeys(parent_of.get(m, m) for m in k.combination.member_ids))
        if len(members) < 2:
            continue  # a sub-assembly inside one parent is that parent's detail
        steps = tuple(
            MCUFeature(feature_id=f"step:{n}", concept=s.quote)
            for n, s in enumerate(k.operation, 1)
        )
        combination = k.combination.model_copy(update={"member_ids": members, "features": steps})
        combinations.append(
            CombinationCandidate(
                combination=combination,
                source_support=_with_support(k.source_support, tuple(s.quote for s in k.operation)),
            )
        )
        rows.append(
            TypedRow(
                k.combination.combination_id,
                "WHOLE_IDEA" if k.whole_idea else "COMBINATION",
                1,
                "",
                0,
                len(steps),
            )
        )
    folded = MCUDecomposition(
        strategy=answer.strategy,
        prompt_version=answer.prompt_version,
        candidates=tuple(candidates),
        global_unknowns=answer.global_unknowns,
        combinations=tuple(combinations),
    )
    return folded, rows


def typed_record(answer: TypedDecomposition, rows: list[TypedRow]) -> dict[str, object]:
    """ADR-140: one reading's record (kinds, depth, counts; ids only, no idea text)."""
    return {
        "rule": TYPED_RULE,
        "prompt_version": answer.prompt_version,
        "idea_kind": answer.idea_kind,
        "top_level_parts": sum(1 for c in answer.candidates if c.parent_id is None),
        "sub_parts": sum(1 for c in answer.candidates if c.parent_id is not None),
        "rows": [row.record() for row in rows],
    }


def idea_kind_note(records: dict[str, dict[str, object]]) -> dict[str, object]:
    """ADR-140: the two readings' idea kinds and whether they differ (counted, never
    used to choose a reading)."""
    kinds = {task: str(record.get("idea_kind", "")) for task, record in records.items()}
    return {"idea_kinds": kinds, "idea_kind_differs": len(set(kinds.values())) > 1}
