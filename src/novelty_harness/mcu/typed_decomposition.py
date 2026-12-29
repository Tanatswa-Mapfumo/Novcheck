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
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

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

if TYPE_CHECKING:
    from novelty_harness.mcu.part_scope import ScopeFlag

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
   top-level candidate. With a single top-level candidate there is no whole-idea
   combination: put the steps it carries, exactly, in its behaviours list instead.
   Combinations, their members and their relationships name top-level candidates
   only; a sub-part's place in its parent is told by its own quotes. Add another
   combination only for a sub-assembly of top-level parts the idea itself calls new;
   a combination with the same members as the whole-idea one is refused.
   "What is new", "how the parts work together" and "the architecture" are the
   whole-idea combination, not further combinations.
6. Limit: at most 8 top-level candidates. This is a limit, not a target: never merge
   or drop parts to meet it. When the idea has more, give the further parts a parent_id
   naming a top-level candidate they belong to; such a sub-part keeps its own quotes and
   is listed in the report with its depth. Sub-parts have no sub-parts.
Feature ids starting with "behaviour:", "sub:", "step:" or "field:" are reserved.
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
SUB_PART_IN_COMBINATION = "typed: a combination names a sub-part"
RESERVED_FEATURE_ID = "typed: a feature id uses a reserved prefix"
FOLD_REFUSED = "typed: the folded reading does not hold together"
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
    SUB_PART_IN_COMBINATION,
    RESERVED_FEATURE_ID,
    FOLD_REFUSED,
)
_RESERVED = ("behaviour:", "sub:", "step:", "field:")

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
    subs = {c.mcu.mcu_id for c in answer.candidates if c.parent_id is not None}
    for k in answer.combinations:
        named = set(k.combination.member_ids) | {
            x for r in k.combination.relationships for x in (r.subject, r.object)
        }
        if named & subs:
            raise ValueError(SUB_PART_IN_COMBINATION)
    if any(f.feature_id.startswith(_RESERVED) for c in answer.candidates for f in c.mcu.features):
        raise ValueError(RESERVED_FEATURE_ID)
    # Review round 1 M1: whatever the fold builds is checked here, inside the re-ask
    # loop, so an answer the runner accepts never fails later outside it.
    from novelty_harness.mcu.decomposition import validate_decomposition

    try:
        validate_decomposition(fold(answer)[0], original)
    except ValueError as error:
        raise ValueError(FOLD_REFUSED) from error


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


_SUB_FIELDS = ("mechanism", "purpose", "object_or_target", "intended_effect", "context")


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
    reading = "A" if answer.strategy == "INDEPENDENCE_FOCUSED" else "B"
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
        relationships = list(c.mcu.relationships)
        questions = list(c.unresolved_questions)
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
            # Review round 1 M4b: the sub-part's stated fields, links and questions stay.
            features.extend(
                MCUFeature(feature_id=f"sub:{sid}:field:{name}", concept=value)
                for name in _SUB_FIELDS
                if (value := getattr(sub.mcu, name))
            )
            relationships.extend(
                r.model_copy(
                    update={"subject": f"sub:{sid}:{r.subject}", "object": f"sub:{sid}:{r.object}"}
                )
                for r in sub.mcu.relationships
            )
            questions.extend(q for q in sub.unresolved_questions if q not in questions)
            rows.append(TypedRow(sid, sub.kind, 2, c.mcu.mcu_id, len(sub.behaviours), 0))
        rows.append(TypedRow(c.mcu.mcu_id, c.kind, 1, "", len(c.behaviours), 0))
        candidates.append(
            MCUCandidate(
                mcu=c.mcu.model_copy(
                    update={"features": tuple(features), "relationships": tuple(relationships)}
                ),
                source_support=support,
                rationale=c.rationale,
                unresolved_questions=tuple(questions),
            )
        )
    combinations: list[CombinationCandidate] = []
    for k in answer.combinations:
        members = tuple(dict.fromkeys(parent_of.get(m, m) for m in k.combination.member_ids))
        if len(members) < 2:
            continue  # a sub-assembly inside one parent is that parent's detail
        steps = tuple(
            # Review round 1 M2: named by reading, so two readings' steps never collide
            # when reconciliation merges equal whole-idea combinations.
            MCUFeature(feature_id=f"step:{reading}:{n}", concept=s.quote)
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


def moved_to_operation(
    flags: "Iterable[ScopeFlag]", answer: TypedDecomposition
) -> "tuple[ScopeFlag, ...]":
    """ADR-114 retention against a typed answer (review rounds 1 and 2): an earlier
    candidate the step rule moved is held where it went, and nothing else is excused.

    A candidate of an earlier answer is held, and left out of the retention check, only
    when all of these hold: its statement is worded as a step; it is, as a whole, one
    of this answer's operation steps or (with a single top-level part) a behaviour; and
    every feature concept, relationship concept and material field value it had lies
    in that sentence. That sentence is a feature a source has to show, so nothing of
    the candidate is lost. Every other candidate is checked exactly as before."""
    from novelty_harness.mcu.part_scope import _fold  # pyright: ignore[reportPrivateUsage]

    moved = {_fold(s.quote) for k in answer.combinations for s in k.operation}
    moved |= {_fold(b) for c in answer.candidates for b in c.behaviours}

    def held(flag: "ScopeFlag") -> bool:
        if flag.statement not in moved or not _STEP_WORDING.search(flag.statement):
            return False
        words = [*flag.features, *(x for r in flag.relations for x in (r[0], r[2]))]
        words += [value for _, value in flag.fields]
        return all(_fold(w) in flag.statement for w in words)

    return tuple(f for f in flags if not held(f))


def retention_view(answer: TypedDecomposition) -> MCUDecomposition:
    """Review round 2 MAT-3: the answer as ADR-114's retention rule reads it. Every
    candidate stays at its position (as plain()); each combination also counts the
    sub-parts of its members as members, as the fold does, so an earlier combination
    whose member became a sub-part is still stated."""
    flat = plain(answer)
    subs: dict[str, list[str]] = {}
    for c in answer.candidates:
        if c.parent_id is not None:
            subs.setdefault(c.parent_id, []).append(c.mcu.mcu_id)
    combinations = tuple(
        k.model_copy(
            update={
                "combination": k.combination.model_copy(
                    update={
                        "member_ids": tuple(
                            dict.fromkeys(
                                x for m in k.combination.member_ids for x in (m, *subs.get(m, ()))
                            )
                        )
                    }
                )
            }
        )
        for k in flat.combinations
    )
    return flat.model_copy(update={"combinations": combinations})
