"""ADR-140 (Proposed, opt-in): a typed decomposition answer (decomposition-a/b-v5).

Each reading states the idea's kind and gives every candidate a kind. An operating
step the model itself ties to listed components (carried_by) is attached by the
application to the whole-idea combination, never by a re-ask (option A, after three
review rounds found every "move it" re-ask in conflict with ADR-114's retention);
behaviours (what a part does or never does) are attached to their part as
features a source must show; parts beyond the stated limit sit as sub-parts of a named
parent, never dropped. The typed answer is checked here at 0 calls, then folded into
the existing MCUDecomposition contract, so every later step reads what it reads today.
Without the rule nothing here runs (decomposition-a/b-v4 stay byte-identical).
"""

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Literal

from pydantic import ConfigDict, Field

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.idea import NonBlankText
from novelty_harness.domain.ids import MCUId
from novelty_harness.domain.mcu import MCUCombination, MCUFeature, MCURelationship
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
    pass

TYPED_A_VERSION = "decomposition-a-v5"
TYPED_B_VERSION = "decomposition-b-v5"
TYPED_RULE = "typed-decomposition-v1"
TOP_LEVEL_LIMIT = 8  # a limit whose way out is sub-parts, never a preferred count

IdeaKind = Literal["DEVICE", "METHOD", "SOFTWARE", "MATERIAL", "BUSINESS", "MIXED"]
PartKind = Literal["COMPONENT", "FUNCTION", "METHOD_STEP", "CONTENT", "SERVICE_ELEMENT"]
# The step rule is local and keyed on COMPONENT only (build thread, design change 1): a
# step tied to a function, an ingredient or an offer is refused as a tie, and a step
# tied to nothing stays a part, so a material's novel making step keeps its place.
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
3. Operating steps: a step that listed COMPONENT candidates carry (the step is done by
   or with them) is either an exact sentence, in the input's order, in the operation
   list of the whole-idea combination with the ids it involves, or a METHOD_STEP
   candidate whose carried_by lists the ids of the COMPONENT candidates that carry it.
   Either way it is attached to the idea as a whole and is not judged as a part of its
   own. A step no listed COMPONENT carries is a METHOD_STEP with carried_by empty and
   stays a part, whatever the idea's kind (a step of making a material, or of a
   method, stays a part). Only a METHOD_STEP has carried_by.
4. A host and what runs in it is one part (a timer running in a microcontroller is the
   timer, with the microcontroller as a feature). When the idea gives the host its own
   job, that job is a behaviour of the same part.
5. Combinations: exactly one combination has whole_idea true; its members are every
   top-level candidate. A single top-level candidate is only for an idea that really is
   one part with nothing under it; then there is no whole-idea combination. An idea with
   two or more parts in all is stated as those parts plus the whole-idea combination,
   never as one part that holds the others. A combination may name any candidate: a
   sub-part is read as its parent and an attached step as the components that carry
   it. Add another combination only for a sub-assembly the idea itself calls new.
   "What is new", "how the parts work together" and "the architecture" are the
   whole-idea combination.
6. Limit: at most 8 top-level candidates (attached steps and sub-parts not counted).
   This is a limit, not a target: never merge or drop parts to meet it. When the idea
   has more, and only then, give the further parts a parent_id naming a top-level
   candidate they belong to; such a sub-part keeps its own quotes and is listed in the
   report with its depth. Sub-parts have no sub-parts.
Feature ids starting with "behaviour:", "sub:", "step:", "field:", "assembly:" or
"wrap:" are reserved. No answer is ever asked to move a part.
Native checks: every behaviour and operation sentence is an exact excerpt of the input;
a carried_by id must name a listed COMPONENT, and only a top-level METHOD_STEP has
carried_by; more than 8 top-level candidates, a parent_id that names no top-level part,
not exactly one whole-idea combination (two or more top-level candidates), or a
whole-idea combination that does not hold every top-level candidate is refused.
"""
TYPED_A_INSTRUCTION = PART_SCOPE_A_INSTRUCTION + _TYPED
TYPED_B_INSTRUCTION = PART_SCOPE_B_INSTRUCTION + _TYPED


class TypedCandidate(MCUCandidate):
    model_config = ConfigDict(frozen=True)
    kind: PartKind
    behaviours: tuple[NonBlankText, ...] = ()
    parent_id: MCUId | None = None
    # Option A: the listed COMPONENT candidates that carry this step (METHOD_STEP only).
    # The model's own tie; nothing is ever inferred from wording or shape.
    carried_by: tuple[MCUId, ...] = ()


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


# Native rejection messages; each has a note in web/semantic.py for the re-ask. None of
# them asks for a part to move (option A).
QUOTE_NOT_IN_INPUT = "typed: a behaviour or operation sentence is not an exact excerpt"
TOO_MANY_TOP_LEVEL = "typed: more than 8 top-level candidates"
BAD_PARENT = "typed: a parent_id names no top-level part"
CARRIER_UNKNOWN = "typed: a carried_by id is not a listed COMPONENT"
CARRIER_MISPLACED = "typed: carried_by is given on a candidate that is not a top-level step"
WHOLE_IDEA_COUNT = "typed: not exactly one whole-idea combination"
WHOLE_IDEA_MEMBERS = "typed: the whole-idea combination does not hold every top-level part"
OPERATION_ELSEWHERE = "typed: operation steps outside the whole-idea combination"
OPERATION_UNKNOWN_ID = "typed: an operation step involves an unknown candidate"
RESERVED_FEATURE_ID = "typed: a feature id uses a reserved prefix"
FOLD_REFUSED = "typed: the folded reading does not hold together"
TYPED_MESSAGES = (
    QUOTE_NOT_IN_INPUT,
    TOO_MANY_TOP_LEVEL,
    BAD_PARENT,
    CARRIER_UNKNOWN,
    CARRIER_MISPLACED,
    WHOLE_IDEA_COUNT,
    WHOLE_IDEA_MEMBERS,
    OPERATION_ELSEWHERE,
    OPERATION_UNKNOWN_ID,
    RESERVED_FEATURE_ID,
    FOLD_REFUSED,
)
_RESERVED = ("behaviour:", "sub:", "step:", "field:", "assembly:", "wrap:")
_FIELDS = ("mechanism", "purpose", "object_or_target", "intended_effect", "context")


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


def attached_steps(answer: TypedDecomposition) -> tuple[TypedCandidate, ...]:
    """The steps the fold attaches: exactly the top-level METHOD_STEP candidates the
    model tied to listed components (build thread condition 1)."""
    return tuple(
        c
        for c in answer.candidates
        if c.kind == "METHOD_STEP" and c.parent_id is None and c.carried_by
    )


@dataclass(frozen=True)
class Shape:
    """What the application did with the answer's hierarchy before the fold (ids and
    counts only). ``kind``: AS_ANSWERED, LIFTED, WRAPPER (a wrapper became the
    whole-idea combination) or WRAPPED_KEPT (a wrapper that could not be converted,
    counted by the scorer)."""

    kind: Literal["AS_ANSWERED", "LIFTED", "WRAPPER", "WRAPPED_KEPT"]
    lifted: tuple[str, ...] = ()
    wrapper: str = ""
    combination_id: str = ""
    questions_to_global: int = 0
    reason: str = ""

    def record(self) -> dict[str, object]:
        return {
            "shape": self.kind,
            "lifted_sub_parts": list(self.lifted),
            "wrapper": self.wrapper or None,
            "wrapper_combination": self.combination_id or None,
            "wrapper_questions_to_global": self.questions_to_global,
            "wrapped_kept_reason": self.reason or None,
        }


def _parts(answer: TypedDecomposition) -> list[TypedCandidate]:
    attached = {c.mcu.mcu_id for c in attached_steps(answer)}
    return [c for c in answer.candidates if c.mcu.mcu_id not in attached]


def shape_of(answer: TypedDecomposition) -> Shape:
    """The lift (build thread's rule), all or nothing, on the answer's shape only; the
    application never chooses which sub-parts get a slot. Parts are the candidates
    less attached steps.

    - more than 8 parts in total, or no sub-part: as answered (nothing lifted);
    - 8 or fewer with a whole-idea combination: every sub-part is lifted and the
      whole-idea combination holds every part (LIFTED);
    - 8 or fewer, exactly one top-level part and no whole-idea combination (the idea
      wrapped in a part): the sub-parts are lifted and the wrapper becomes the whole-idea
      combination (WRAPPER), unless it cannot be converted: a single sub-part (a
      combination needs two members) or a combination link naming the wrapper
      (WRAPPED_KEPT, nothing lifted, counted)."""
    parts = _parts(answer)
    subs = tuple(c.mcu.mcu_id for c in parts if c.parent_id is not None)
    if not subs or len(parts) > TOP_LEVEL_LIMIT:
        return Shape("AS_ANSWERED")
    if any(k.whole_idea for k in answer.combinations):
        return Shape("LIFTED", lifted=subs)
    tops = [c for c in parts if c.parent_id is None]
    if len(tops) != 1:  # refused by the native checks before the fold
        return Shape("AS_ANSWERED")
    wid = tops[0].mcu.mcu_id
    if len(subs) < 2:
        return Shape("WRAPPED_KEPT", wrapper=wid, reason="ONE_SUB_PART")
    if any(
        wid in (r.subject, r.object)
        for k in answer.combinations
        for r in k.combination.relationships
    ):
        return Shape("WRAPPED_KEPT", wrapper=wid, reason="LINK_NAMES_WRAPPER")
    taken = {k.combination.combination_id for k in answer.combinations} | {
        c.mcu.mcu_id for c in answer.candidates
    }
    cid = f"comb_whole_{wid}"
    while cid in taken:
        cid += "_"
    # Lift review m3: the questions actually added to the reading's unknowns.
    moved = _new_unknowns(
        answer.global_unknowns,
        (
            q
            for c in answer.candidates
            if c.mcu.mcu_id == wid or wid in c.carried_by
            for q in c.unresolved_questions
        ),
    )
    questions = len(moved) - len(answer.global_unknowns)
    return Shape(
        "WRAPPER", lifted=subs, wrapper=wid, combination_id=cid, questions_to_global=questions
    )


def _reading(answer: TypedDecomposition) -> str:
    return "A" if answer.strategy == "INDEPENDENCE_FOCUSED" else "B"


def _new_unknowns(known: tuple[str, ...], questions: Iterable[str]) -> list[str]:
    out = list(known)
    for q in questions:
        if q not in out:
            out.append(q)
    return out


def _wrapper_features(w: TypedCandidate, reading: str) -> list[MCUFeature]:
    """The wrapper's facts as whole-idea features, and each of its links between its own
    features as a feature in its own words (build thread change 1: a link a source had
    to show stays something a source has to show). Named by reading (lift review MAT-1
    of the wrapper round, as steps are), so two readings' wrappers never collide when
    reconciliation merges equal whole-idea combinations; links have their own
    namespace, so no feature id of the wrapper can collide with one."""
    wid = w.mcu.mcu_id
    concepts = {f.feature_id: f.concept for f in w.mcu.features}
    return [
        *_carried_facts(w, f"wrap:{reading}:{wid}"),
        *(
            MCUFeature(
                feature_id=f"wrap:{reading}:link:{wid}:{n}",
                concept=f"{concepts[r.subject]} {r.relation} {concepts[r.object]}",
            )
            for n, r in enumerate(w.mcu.relationships, 1)
        ),
    ]


def reshape(answer: TypedDecomposition) -> tuple[TypedDecomposition, Shape]:
    """The answer the fold reads, after the lift (deterministic, replayable)."""
    shape = shape_of(answer)
    if shape.kind in ("AS_ANSWERED", "WRAPPED_KEPT"):
        return answer, shape
    lifted = set(shape.lifted)
    wid = shape.wrapper
    candidates: list[TypedCandidate] = []
    unknowns = list(answer.global_unknowns)
    wrapper: TypedCandidate | None = None
    by_id = {c.mcu.mcu_id: c for c in answer.candidates}
    for c in answer.candidates:
        cid = c.mcu.mcu_id
        if cid == wid:
            wrapper = c
            unknowns = _new_unknowns(tuple(unknowns), c.unresolved_questions)
            continue
        if cid in lifted:
            # Lift review m2: a lifted sub-part keeps its answered parent's questions,
            # which reached its content before the lift (strict side).
            inherited = by_id[c.parent_id].unresolved_questions if c.parent_id else ()
            questions = list(c.unresolved_questions)
            questions += [q for q in inherited if q not in questions and shape.kind == "LIFTED"]
            c = c.model_copy(update={"parent_id": None, "unresolved_questions": tuple(questions)})
        if wid and wid in c.carried_by:
            # A step the wrapper carries is carried by the whole idea: by its parts;
            # its questions were the whole idea's and go where the wrapper's go.
            carriers = [i for i in c.carried_by if i != wid] + list(shape.lifted)
            unknowns = _new_unknowns(tuple(unknowns), c.unresolved_questions)
            c = c.model_copy(
                update={"carried_by": tuple(dict.fromkeys(carriers)), "unresolved_questions": ()}
            )
        candidates.append(c)
    parts = tuple(
        c.mcu.mcu_id
        for c in candidates
        if c.mcu.mcu_id
        not in {
            s.mcu.mcu_id
            for s in candidates
            if s.kind == "METHOD_STEP" and s.parent_id is None and s.carried_by
        }
    )
    combinations: list[TypedCombination] = []
    for k in answer.combinations:
        members = k.combination.member_ids
        if k.whole_idea:
            members = parts
        elif wid and wid in members:
            members = tuple(
                dict.fromkeys(m for x in members for m in (shape.lifted if x == wid else (x,)))
            )
        combinations.append(
            k.model_copy(
                update={"combination": k.combination.model_copy(update={"member_ids": members})}
            )
        )
    if wrapper is not None:
        combinations.append(
            TypedCombination(
                combination=MCUCombination(
                    combination_id=shape.combination_id,
                    label=wrapper.mcu.label,
                    statement=wrapper.mcu.statement,
                    member_ids=parts,
                    provenance=wrapper.mcu.provenance,
                    features=tuple(_wrapper_features(wrapper, _reading(answer))),
                ),
                source_support=_with_support(wrapper.source_support, wrapper.behaviours),
                whole_idea=True,
            )
        )
    return (
        answer.model_copy(
            update={
                "candidates": tuple(candidates),
                "combinations": tuple(combinations),
                "global_unknowns": tuple(unknowns),
            }
        ),
        shape,
    )


def _homes(answer: TypedDecomposition) -> dict[str, tuple[str, ...]]:
    """Where each candidate stands after the fold, reading the answer it is given: a
    top-level part at itself, a sub-part at its parent, an attached step at the
    top-level parts of its carriers."""
    by_id = {c.mcu.mcu_id: c for c in answer.candidates}
    homes: dict[str, tuple[str, ...]] = {}
    attached = {c.mcu.mcu_id for c in attached_steps(answer)}

    def top(cid: str) -> str:
        parent = by_id[cid].parent_id
        return cid if parent is None else parent

    for c in answer.candidates:
        cid = c.mcu.mcu_id
        if cid in attached:
            homes[cid] = tuple(dict.fromkeys(top(i) for i in c.carried_by))
        else:
            homes[cid] = (top(cid),)
    return homes


def validate_typed(answer: TypedDecomposition, original: str) -> None:
    """ADR-140 native checks, at 0 calls. Raises ValueError with a TYPED_MESSAGES text.
    None asks for a part to move (option A); a step's tie is the model's own."""
    by_id = {c.mcu.mcu_id: c for c in answer.candidates}
    for c in answer.candidates:
        if any(b not in original for b in c.behaviours):
            raise ValueError(QUOTE_NOT_IN_INPUT)
    for k in answer.combinations:
        if any(step.quote not in original for step in k.operation):
            raise ValueError(QUOTE_NOT_IN_INPUT)
    for c in answer.candidates:
        if c.carried_by and (c.kind != "METHOD_STEP" or c.parent_id is not None):
            raise ValueError(CARRIER_MISPLACED)
        if any(i not in by_id or by_id[i].kind not in CARRIERS for i in c.carried_by):
            raise ValueError(CARRIER_UNKNOWN)
    attached = {c.mcu.mcu_id for c in attached_steps(answer)}
    for c in answer.candidates:
        if c.parent_id is not None and (
            c.parent_id not in by_id
            or by_id[c.parent_id].parent_id is not None
            or c.parent_id in attached
        ):
            raise ValueError(BAD_PARENT)
    top_ids = {c.mcu.mcu_id for c in answer.candidates if c.parent_id is None} - attached
    if len(top_ids) > TOP_LEVEL_LIMIT:
        raise ValueError(TOO_MANY_TOP_LEVEL)
    homes = _homes(answer)  # the whole-idea members as answered
    wholes = [k for k in answer.combinations if k.whole_idea]
    if (len(top_ids) >= 2 and len(wholes) != 1) or len(wholes) > 1:
        raise ValueError(WHOLE_IDEA_COUNT)
    for whole in wholes:
        held = {h for m in whole.combination.member_ids for h in homes.get(m, (m,))}
        if held != top_ids:
            raise ValueError(WHOLE_IDEA_MEMBERS)
    for k in answer.combinations:
        if k.operation and not k.whole_idea:
            raise ValueError(OPERATION_ELSEWHERE)
        if any(i not in by_id for step in k.operation for i in step.involves):
            raise ValueError(OPERATION_UNKNOWN_ID)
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


def _with_support(support: tuple[str, ...], extra: tuple[str, ...]) -> tuple[str, ...]:
    return support + tuple(t for t in dict.fromkeys(extra) if t not in support)


def _carried_facts(c: TypedCandidate, prefix: str) -> list[MCUFeature]:
    """Everything a folded candidate states, as features under ``prefix``: its
    statement, features, behaviours and stated fields."""
    return [
        MCUFeature(feature_id=prefix, concept=c.mcu.statement),
        *(
            MCUFeature(feature_id=f"{prefix}:{f.feature_id}", concept=f.concept)
            for f in c.mcu.features
        ),
        *(
            MCUFeature(feature_id=f"{prefix}:behaviour:{n}", concept=b)
            for n, b in enumerate(c.behaviours, 1)
        ),
        *(
            MCUFeature(feature_id=f"{prefix}:field:{name}", concept=value)
            for name in _FIELDS
            if (value := getattr(c.mcu, name))
        ),
    ]


@dataclass(frozen=True)
class FoldNote:
    """One step the fold attached, or one link it kept only in this record (ids and
    counts only, never idea text)."""

    item_id: str
    carried_by: tuple[str, ...]
    went_to: str
    features: int
    links_in_record: tuple[tuple[str, str], ...]  # (subject id, object id), kept here only

    def record(self) -> dict[str, object]:
        return {
            "item_id": self.item_id,
            "carried_by": list(self.carried_by),
            "went_to": self.went_to,
            "features": self.features,
            "links_in_record": [list(x) for x in self.links_in_record],
        }


def fold(answer: TypedDecomposition) -> tuple[MCUDecomposition, list[TypedRow]]:
    folded, rows, _ = fold_with_notes(answer)
    return folded, rows


@dataclass
class _Part:
    candidate: TypedCandidate
    features: list[MCUFeature]
    relationships: list[MCURelationship]
    questions: list[str]
    support: tuple[str, ...]

    def add(self, features: list[MCUFeature], support: tuple[str, ...]) -> None:
        self.features += features
        self.support = _with_support(self.support, support)


@dataclass
class _Group:
    first: TypedCombination
    members: tuple[str, ...]
    links: list[MCURelationship] = field(default_factory=lambda: [])
    support: tuple[str, ...] = ()
    quotes: list[str] = field(default_factory=lambda: [])
    whole: bool = False
    ids: list[str] = field(default_factory=lambda: [])
    carried: list[MCUFeature] = field(default_factory=lambda: [])


def fold_with_notes(
    answer: TypedDecomposition,
) -> tuple[MCUDecomposition, list[TypedRow], list[FoldNote]]:
    """The checked typed answer as the v4 contract, deterministically (replayable from a
    saved v5 answer at 0 calls).

    - A behaviour becomes a feature ``behaviour:N`` of its part, its sentence joins the
      part's support: a source has to show it.
    - A sub-part folds into its parent: quotes, statement, features, behaviours, stated
      fields, links (ids renamed) and open questions, as ``sub:<id>...`` features.
    - An attached step (a top-level METHOD_STEP the model tied to listed components)
      goes, with its quotes, statement, features, behaviours and fields as
      ``step:<reading>:<id>...`` features, to the whole-idea combination (with a single
      top-level part, to that part); its open questions go to its first carrier's part.
      Its own links between its features are kept in the fold record.
    - Operation sentences become the whole-idea combination's ``step:<reading>:N``.
    - Combinations read a sub-part as its parent and an attached step as its carriers'
      parts; a link that ends inside one part is kept in the fold record; combinations
      that become the same members are one; one left inside a single part gives that
      part its quotes as ``assembly:<id>:N`` features.
    """
    reading = _reading(answer)
    lifted_from = {c.mcu.mcu_id: c.parent_id or "" for c in answer.candidates}
    answer, shape = reshape(answer)
    lifted = set(shape.lifted)
    homes = _homes(answer)
    steps = attached_steps(answer)
    attached = {c.mcu.mcu_id for c in steps}
    subs: dict[str, list[TypedCandidate]] = {}
    for c in answer.candidates:
        if c.parent_id is not None:
            subs.setdefault(c.parent_id, []).append(c)
    rows: list[TypedRow] = []
    notes: list[FoldNote] = []
    parts: dict[str, _Part] = {}
    for c in answer.candidates:
        if c.parent_id is not None or c.mcu.mcu_id in attached:
            continue
        part = _Part(
            c,
            [*c.mcu.features],
            [*c.mcu.relationships],
            [*c.unresolved_questions],
            _with_support(c.source_support, c.behaviours),
        )
        part.features += [
            MCUFeature(feature_id=f"behaviour:{n}", concept=b)
            for n, b in enumerate(c.behaviours, 1)
        ]
        for sub in subs.get(c.mcu.mcu_id, []):
            sid = sub.mcu.mcu_id
            part.add(_carried_facts(sub, f"sub:{sid}"), (*sub.source_support, *sub.behaviours))
            part.relationships += [
                r.model_copy(
                    update={"subject": f"sub:{sid}:{r.subject}", "object": f"sub:{sid}:{r.object}"}
                )
                for r in sub.mcu.relationships
            ]
            part.questions += [q for q in sub.unresolved_questions if q not in part.questions]
            rows.append(TypedRow(sid, sub.kind, 2, c.mcu.mcu_id, len(sub.behaviours), 0))
        # A lifted sub-part names the parent it was answered under (depth 1).
        parent = lifted_from[c.mcu.mcu_id] if c.mcu.mcu_id in lifted else ""
        rows.append(TypedRow(c.mcu.mcu_id, c.kind, 1, parent, len(c.behaviours), 0))
        parts[c.mcu.mcu_id] = part
    if shape.kind == "WRAPPER":
        rows.append(TypedRow(shape.wrapper, "WRAPPER", 1, shape.combination_id, 0, 0))

    def held(k: TypedCombination) -> tuple[str, ...]:
        members = k.combination.member_ids
        return tuple(dict.fromkeys(h for m in members for h in homes.get(m, (m,))))

    wholes = [k for k in answer.combinations if k.whole_idea]
    # MAT-1: where the whole idea lands: its combination, or the one part it folds into.
    whole_dest = ""
    if wholes:
        whole_members = held(wholes[0])
        whole_dest = (
            whole_members[0] if len(whole_members) == 1 else wholes[0].combination.combination_id
        )
    step_features: list[MCUFeature] = []
    step_support: tuple[str, ...] = ()
    for c in steps:
        sid = c.mcu.mcu_id
        facts = _carried_facts(c, f"step:{reading}:{sid}")
        quotes = (*c.source_support, *c.behaviours)
        first = parts[homes[sid][0]]
        first.questions += [q for q in c.unresolved_questions if q not in first.questions]
        if whole_dest and whole_dest not in parts:
            step_features += facts
            step_support = _with_support(step_support, quotes)
            went_to = whole_dest
        elif whole_dest:  # the whole idea folds into one part: the step is that part's
            parts[whole_dest].add(facts, quotes)
            went_to = whole_dest
        else:  # one top-level part: the step is that part's
            first.add(facts, quotes)
            went_to = homes[sid][0]
        own = tuple((r.subject, r.object) for r in c.mcu.relationships)
        notes.append(FoldNote(sid, tuple(c.carried_by), went_to, len(facts), own))
        rows.append(TypedRow(sid, "ATTACHED_STEP", 2, went_to, len(c.behaviours), 1))

    groups: dict[frozenset[str], _Group] = {}
    for k in answer.combinations:
        cid = k.combination.combination_id
        members: tuple[str, ...] = held(k)
        if len(members) == 1:
            only = members[0]
            if k.whole_idea:  # MAT-1: its operation sentences stay, on that part
                parts[only].add(
                    [
                        MCUFeature(feature_id=f"step:{reading}:{n}", concept=s.quote)
                        for n, s in enumerate(k.operation, 1)
                    ],
                    tuple(s.quote for s in k.operation),
                )
            parts[only].add(
                [
                    MCUFeature(feature_id=f"assembly:{cid}:{n}", concept=t)
                    for n, t in enumerate(k.source_support, 1)
                ],
                k.source_support,
            )
            rows.append(TypedRow(cid, "COMBINATION", 2, only, 0, 0))
            inside = tuple((r.subject, r.object) for r in k.combination.relationships)
            if inside:
                notes.append(FoldNote(cid, (), only, 0, inside))
            continue
        group = groups.setdefault(frozenset(members), _Group(k, members))
        inside_links: list[tuple[str, str]] = []
        for r in k.combination.relationships:
            a = homes.get(r.subject, (r.subject,))[0]
            b = homes.get(r.object, (r.object,))[0]
            if a == b:
                inside_links.append((r.subject, r.object))
            else:
                group.links.append(r.model_copy(update={"subject": a, "object": b}))
        if inside_links:
            notes.append(
                FoldNote(cid, (), group.first.combination.combination_id, 0, tuple(inside_links))
            )
        group.support = _with_support(group.support, k.source_support)
        group.quotes += [s.quote for s in k.operation]
        group.carried += [f for f in k.combination.features if f not in group.carried]
        group.whole = group.whole or k.whole_idea
        group.ids.append(cid)
    combinations: list[CombinationCandidate] = []
    for group in groups.values():
        fid = group.first.combination.combination_id
        quotes = tuple(dict.fromkeys(group.quotes))
        features = [*group.carried]  # the wrapper's facts (WRAPPER only; no answer gives any)
        features += [
            # Review round 1 M2: named by reading, so two readings' steps never collide
            # when reconciliation merges equal whole-idea combinations.
            MCUFeature(feature_id=f"step:{reading}:{n}", concept=q)
            for n, q in enumerate(quotes, 1)
        ]
        support = _with_support(group.support, quotes)
        if group.whole:
            features += step_features
            support = _with_support(support, step_support)
        seen: set[tuple[str, str, str]] = set()
        links: list[MCURelationship] = []
        for r in group.links:
            if (r.subject, r.relation, r.object) not in seen:
                seen.add((r.subject, r.relation, r.object))
                links.append(r)
        combination = group.first.combination.model_copy(
            update={
                "member_ids": group.members,
                "relationships": tuple(links),
                "features": tuple(features),
            }
        )
        combinations.append(CombinationCandidate(combination=combination, source_support=support))
        for cid in group.ids:
            rows.append(
                TypedRow(
                    cid,
                    "WHOLE_IDEA" if group.whole else "COMBINATION",
                    1 if cid == fid else 2,
                    "" if cid == fid else fid,
                    0,
                    len(features) if cid == fid else 0,
                )
            )
    # Review round 2 m1: a note or row naming a combination merged into another names
    # the one that stands in the folded reading.
    survivor = {cid: g.first.combination.combination_id for g in groups.values() for cid in g.ids}
    notes = [replace(n, went_to=survivor.get(n.went_to, n.went_to)) for n in notes]
    rows = [
        replace(r, parent=survivor.get(r.parent, r.parent))
        if r.kind in ("ATTACHED_STEP", "WRAPPER")
        else r
        for r in rows
    ]
    candidates = tuple(
        MCUCandidate(
            mcu=part.candidate.mcu.model_copy(
                update={
                    "features": tuple(part.features),
                    "relationships": tuple(part.relationships),
                }
            ),
            source_support=part.support,
            rationale=part.candidate.rationale,
            unresolved_questions=tuple(part.questions),
        )
        for part in parts.values()
    )
    folded = MCUDecomposition(
        strategy=answer.strategy,
        prompt_version=answer.prompt_version,
        candidates=candidates,
        global_unknowns=answer.global_unknowns,
        combinations=tuple(combinations),
    )
    return folded, rows, notes


def typed_record(
    answer: TypedDecomposition, rows: list[TypedRow], notes: list[FoldNote] | None = None
) -> dict[str, object]:
    """ADR-140: one reading's record (kinds, depth, counts; ids only, no idea text).
    Every attached step and every link kept only here is listed (condition 2)."""
    if notes is None:
        notes = fold_with_notes(answer)[2]
    return {
        "rule": TYPED_RULE,
        "prompt_version": answer.prompt_version,
        "idea_kind": answer.idea_kind,
        "top_level_parts": sum(
            1
            for row in rows
            if row.depth == 1
            and row.kind != "WRAPPER"
            and row.item_id in {c.mcu.mcu_id for c in answer.candidates}
        ),
        "sub_parts": sum(1 for c in answer.candidates if c.parent_id is not None),
        "rows": [row.record() for row in rows],
        "fold_notes": [note.record() for note in notes],
        **shape_of(answer).record(),
    }


def idea_kind_note(records: dict[str, dict[str, object]]) -> dict[str, object]:
    """ADR-140: the two readings' idea kinds and whether they differ (counted, never
    used to choose a reading)."""
    kinds = {task: str(record.get("idea_kind", "")) for task, record in records.items()}
    return {"idea_kinds": kinds, "idea_kind_differs": len(set(kinds.values())) > 1}
