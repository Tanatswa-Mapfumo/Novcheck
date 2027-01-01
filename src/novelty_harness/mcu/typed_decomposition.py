"""ADR-140 (Proposed, opt-in): a typed decomposition answer (decomposition-a/b-v5).

Each reading states the idea's kind and gives every candidate a kind. An operating
step the model itself ties to listed components (carried_by) is attached by the
application to the whole-idea combination, never by a re-ask (option A, after three
review rounds found every "move it" re-ask in conflict with ADR-114's retention);
behaviours (how a part acts toward other parts) are attached the same way, to the
whole-idea combination, as features a source must show (the Mac's review M3); parts
beyond the stated limit sit as sub-parts of a named parent, never dropped, and one
top-level part holding the others is never accepted (the Mac's review M1, M2). The
typed answer is checked here at 0 calls, then folded into the existing MCUDecomposition
contract, so every later step reads what it reads today.
Without the rule nothing here runs (decomposition-a/b-v4 stay byte-identical).
"""

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Literal

from pydantic import ConfigDict, Field

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.idea import NonBlankText
from novelty_harness.domain.ids import MCUId
from novelty_harness.domain.mcu import MCU, MCUFeature, MCURelationship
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
   own, except when the idea has only one other candidate: then the step stays a part
   and the two are stated with the whole-idea combination. A step no listed COMPONENT
   carries is a METHOD_STEP with carried_by empty and stays a part, whatever the idea's
   kind (a step of making a material, or of a method, stays a part). Only a METHOD_STEP
   has carried_by.
4. A host and what runs in it is one part (a timer running in a microcontroller is the
   timer, with the microcontroller as a feature). When the idea gives the host its own
   job, that job is a behaviour of the same part.
5. Combinations: exactly one combination has whole_idea true; its members are every
   top-level candidate. A single top-level candidate is only for an idea that really is
   one part with nothing under it and no step; then there is no whole-idea
   combination. An idea with two or more parts in all is stated as those parts plus
   the whole-idea combination, never as one part that holds the others. A combination
   may name any candidate: a sub-part is read as its parent and an attached step as the
   components that carry it. Add another combination only for a sub-assembly the idea
   itself calls new. "What is new", "how the parts work together" and "the
   architecture" are the whole-idea combination.
6. Limit: at most 8 top-level candidates (attached steps and sub-parts not counted).
   This is a limit, not a target: never merge or drop parts to meet it. When the idea
   has more, and only then, give the further parts a parent_id naming a top-level
   candidate they belong to; such a sub-part keeps its own quotes and is listed in the
   report with its depth. Sub-parts have no sub-parts.
Feature ids starting with "behaviour:", "sub:", "step:", "field:" or "assembly:" are
reserved. No answer is ever asked to move a part.
Native checks: every behaviour and operation sentence is an exact excerpt of the input;
a carried_by id must name a listed COMPONENT, and only a top-level METHOD_STEP has
carried_by; more than 8 top-level candidates, a parent_id that names no top-level part,
not exactly one whole-idea combination (two or more parts in all), a whole-idea
combination that does not hold every top-level candidate, or one top-level candidate
holding more than 8 parts in all is refused.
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
# The Mac's review M1, M2: one top-level part holding the others is never accepted.
ONE_PARENT_NO_WHOLE = "typed: one top-level part holds the others and no whole-idea combination"
ONE_PARENT_TOO_MANY = "typed: one top-level part holds more than 8 parts"
OPERATION_ELSEWHERE = "typed: operation steps outside the whole-idea combination"
OPERATION_UNKNOWN_ID = "typed: an operation step involves an unknown candidate"
RESERVED_FEATURE_ID = "typed: a feature id uses a reserved prefix"
FOLD_REFUSED = "typed: the folded reading does not hold together"
# Build thread rulings of 30 Dec 00:05: after a rejected v5 answer, the next one keeps
# every behaviour and operation sentence, every kind and every tie (unless the refusal
# named it), so a re-ask never eases a verdict or attaches a part.
TYPED_NOT_KEPT = "typed: something of an earlier answer was not kept"
TYPED_MESSAGES = (
    QUOTE_NOT_IN_INPUT,
    TOO_MANY_TOP_LEVEL,
    BAD_PARENT,
    CARRIER_UNKNOWN,
    CARRIER_MISPLACED,
    WHOLE_IDEA_COUNT,
    WHOLE_IDEA_MEMBERS,
    ONE_PARENT_NO_WHOLE,
    ONE_PARENT_TOO_MANY,
    OPERATION_ELSEWHERE,
    OPERATION_UNKNOWN_ID,
    RESERVED_FEATURE_ID,
    FOLD_REFUSED,
    TYPED_NOT_KEPT,
)
_RESERVED = ("behaviour:", "sub:", "step:", "field:", "assembly:")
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


def retention_view(answer: TypedDecomposition) -> MCUDecomposition:
    """ADR-114's retention reads a typed answer as v4 does (``plain``), except that a
    combination naming a part also holds that part's sub-parts and the attached steps
    it carries, as the fold reads them. So an answer that nests a part under one already
    in a combination still states that combination (the TOO_MANY_TOP_LEVEL way out)."""
    flat = plain(answer)
    attached = {c.mcu.mcu_id: c.carried_by for c in attached_steps(answer)}
    combinations: list[CombinationCandidate] = []
    for k in flat.combinations:
        members = list(k.combination.member_ids)
        for c in answer.candidates:
            cid = c.mcu.mcu_id
            if cid in members:
                continue
            if (c.parent_id is not None and c.parent_id in members) or (
                cid in attached and set(attached[cid]) & set(members)
            ):
                members.append(cid)
        combinations.append(
            k.model_copy(
                update={
                    "combination": k.combination.model_copy(update={"member_ids": tuple(members)})
                }
            )
        )
    return flat.model_copy(update={"combinations": tuple(combinations)})


def attached_steps(answer: TypedDecomposition) -> tuple[TypedCandidate, ...]:
    """The steps the fold attaches: exactly the top-level METHOD_STEP candidates the
    model tied to listed components (build thread condition 1), and only when the other
    candidates (sub-parts included) are two or more. With one, the step would land on that one
    component (review of the delta F2: a step goes to the whole idea, never onto a
    component), so the tied step stays a part, the safe side, and the whole-idea check
    then applies as to any two parts."""
    tied = tuple(
        c
        for c in answer.candidates
        if c.kind == "METHOD_STEP" and c.parent_id is None and c.carried_by
    )
    others = sum(1 for c in answer.candidates if c not in tied)
    return tied if others >= 2 else ()


@dataclass(frozen=True)
class Shape:
    """What the application did with the answer's hierarchy before the fold (ids and
    counts only). ``kind``: AS_ANSWERED or LIFTED. The wrapper conversion is gone (the
    Mac's review M1): one top-level part holding the others is refused, never converted."""

    kind: Literal["AS_ANSWERED", "LIFTED"]
    lifted: tuple[str, ...] = ()

    def record(self) -> dict[str, object]:
        return {"shape": self.kind, "lifted_sub_parts": list(self.lifted)}


def _parts(answer: TypedDecomposition) -> list[TypedCandidate]:
    attached = {c.mcu.mcu_id for c in attached_steps(answer)}
    return [c for c in answer.candidates if c.mcu.mcu_id not in attached]


def shape_of(answer: TypedDecomposition) -> Shape:
    """The lift (build thread's rule), all or nothing, on the answer's shape only; the
    application never chooses which sub-parts get a slot. Parts are the candidates
    less attached steps.

    - more than 8 parts in total, or no sub-part: as answered (nothing lifted; a parent
      with sub-parts is judged as a group);
    - 8 or fewer with a whole-idea combination: every sub-part is lifted and the
      whole-idea combination holds every part (LIFTED).
    A single top-level part holding sub-parts never reaches here (refused by the native
    checks, whatever the count)."""
    parts = _parts(answer)
    subs = tuple(c.mcu.mcu_id for c in parts if c.parent_id is not None)
    if subs and len(parts) <= TOP_LEVEL_LIMIT and any(k.whole_idea for k in answer.combinations):
        return Shape("LIFTED", lifted=subs)
    return Shape("AS_ANSWERED")


def _reading(answer: TypedDecomposition) -> str:
    return "A" if answer.strategy == "INDEPENDENCE_FOCUSED" else "B"


def reshape(answer: TypedDecomposition) -> tuple[TypedDecomposition, Shape]:
    """The answer the fold reads, after the lift (deterministic, replayable)."""
    shape = shape_of(answer)
    if shape.kind == "AS_ANSWERED":
        return answer, shape
    lifted = set(shape.lifted)
    by_id = {c.mcu.mcu_id: c for c in answer.candidates}
    candidates: list[TypedCandidate] = []
    for c in answer.candidates:
        if c.mcu.mcu_id in lifted and c.parent_id is not None:
            # Wrapper review m2: a lifted sub-part keeps its answered parent's questions,
            # which reached its content before the lift (strict side).
            questions = list(c.unresolved_questions)
            questions += [q for q in by_id[c.parent_id].unresolved_questions if q not in questions]
            c = c.model_copy(update={"parent_id": None, "unresolved_questions": tuple(questions)})
        candidates.append(c)
    attached = {c.mcu.mcu_id for c in attached_steps(answer)}
    parts = tuple(c.mcu.mcu_id for c in candidates if c.mcu.mcu_id not in attached)
    combinations = tuple(
        k.model_copy(update={"combination": k.combination.model_copy(update={"member_ids": parts})})
        if k.whole_idea
        else k
        for k in answer.combinations
    )
    return (
        answer.model_copy(update={"candidates": tuple(candidates), "combinations": combinations}),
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
    None asks for a part to move (option A); a step's tie is the model's own.
    ADR-146: the checks are typed_faults, read lazily, so this raises at exactly the
    point it always did and nothing after it runs."""
    for message, _ in typed_faults(answer, original):
        if message == FOLD_REFUSED:  # chained to the fold's own refusal, as before
            from novelty_harness.mcu.decomposition import validate_decomposition

            try:
                validate_decomposition(fold(answer)[0], original)
            except ValueError as error:
                raise ValueError(message) from error
        raise ValueError(message)


def typed_faults(answer: TypedDecomposition, original: str) -> Iterator[tuple[str, str]]:
    """ADR-146: every typed fault, in the checks' own order, as (message, where); where
    is built from positions and ids only. validate_typed stops at the first. Read to the
    end (re-ask rule reask-all-faults-v1), a check whose needs do not stand is left out:
    nothing after an unknown carrier (the homes need its ids), and the fold's own check
    only when no other typed fault was found."""
    found = False
    by_id = {c.mcu.mcu_id: c for c in answer.candidates}
    for i, c in enumerate(answer.candidates):
        for j, b in enumerate(c.behaviours):
            if b not in original:
                found = True
                yield QUOTE_NOT_IN_INPUT, f"candidates[{i}].behaviours[{j}]"
    for k, combination in enumerate(answer.combinations):
        for j, step in enumerate(combination.operation):
            if step.quote not in original:
                found = True
                yield QUOTE_NOT_IN_INPUT, f"combinations[{k}].operation[{j}].quote"
    unknown = False
    for i, c in enumerate(answer.candidates):
        if c.carried_by and (c.kind != "METHOD_STEP" or c.parent_id is not None):
            found = True
            yield CARRIER_MISPLACED, f"candidates[{i}].carried_by"
        if any(i2 not in by_id or by_id[i2].kind not in CARRIERS for i2 in c.carried_by):
            found = unknown = True
            yield CARRIER_UNKNOWN, f"candidates[{i}].carried_by"
    if unknown:
        return  # the checks below read where each carrier stands
    attached = {c.mcu.mcu_id for c in attached_steps(answer)}
    for i, c in enumerate(answer.candidates):
        if c.parent_id is not None and (
            c.parent_id not in by_id
            or by_id[c.parent_id].parent_id is not None
            or c.parent_id in attached
        ):
            found = True
            yield BAD_PARENT, f"candidates[{i}].parent_id"
    top_ids = {c.mcu.mcu_id for c in answer.candidates if c.parent_id is None} - attached
    if len(top_ids) > TOP_LEVEL_LIMIT:
        found = True
        yield TOO_MANY_TOP_LEVEL, f"{len(top_ids)} top-level candidates"
    homes = _homes(answer)  # the whole-idea members as answered
    wholes = [k for k in answer.combinations if k.whole_idea]
    sub_ids = [c.mcu.mcu_id for c in answer.candidates if c.parent_id is not None]
    if len(top_ids) == 1 and sub_ids:
        # The Mac's review M1, M2: one top-level part holding the others is never
        # accepted. Neither re-ask moves anything out of the answer.
        if 1 + len(sub_ids) > TOP_LEVEL_LIMIT:
            found = True
            yield ONE_PARENT_TOO_MANY, f"{1 + len(sub_ids)} parts under one top-level part"
        if not wholes:
            found = True
            yield ONE_PARENT_NO_WHOLE, "combinations"
    if (len(top_ids) >= 2 and len(wholes) != 1) or len(wholes) > 1:
        found = True
        yield WHOLE_IDEA_COUNT, f"{len(wholes)} whole-idea combinations"
    for k, whole in enumerate(answer.combinations):
        if not whole.whole_idea:
            continue
        held = {h for m in whole.combination.member_ids for h in homes.get(m, (m,))}
        if held != top_ids:
            found = True
            missing = sorted(top_ids - held)
            yield (
                WHOLE_IDEA_MEMBERS,
                f"combinations[{k}].combination.member_ids"
                + (f" (not held: {', '.join(missing)})" if missing else ""),
            )
    for k, combination in enumerate(answer.combinations):
        if combination.operation and not combination.whole_idea:
            found = True
            yield OPERATION_ELSEWHERE, f"combinations[{k}].operation"
        for j, step in enumerate(combination.operation):
            if any(i2 not in by_id for i2 in step.involves):
                found = True
                yield OPERATION_UNKNOWN_ID, f"combinations[{k}].operation[{j}].involves"
    for i, c in enumerate(answer.candidates):
        for j, f in enumerate(c.mcu.features):
            if f.feature_id.startswith(_RESERVED):
                found = True
                yield RESERVED_FEATURE_ID, f"candidates[{i}].mcu.features[{j}].feature_id"
    if found:
        return  # the fold reads an answer that passed every check above
    # Review round 1 M1: whatever the fold builds is checked here, inside the re-ask
    # loop, so an answer the runner accepts never fails later outside it.
    from novelty_harness.mcu.decomposition import validate_decomposition

    try:
        validate_decomposition(fold(answer)[0], original)
    except ValueError:
        yield FOLD_REFUSED, "the folded reading"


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


def _carried_facts(c: TypedCandidate, prefix: str, behaviours: bool = True) -> list[MCUFeature]:
    """Everything a folded candidate states, as features under ``prefix``: its
    statement, features, behaviours (unless they go elsewhere) and stated fields."""
    return [
        MCUFeature(feature_id=prefix, concept=c.mcu.statement),
        *(
            MCUFeature(feature_id=f"{prefix}:{f.feature_id}", concept=f.concept)
            for f in c.mcu.features
        ),
        *(
            MCUFeature(feature_id=f"{prefix}:behaviour:{n}", concept=b)
            for n, b in enumerate(c.behaviours if behaviours else (), 1)
        ),
        *(
            MCUFeature(feature_id=f"{prefix}:field:{name}", concept=value)
            for name in _FIELDS
            if (value := getattr(c.mcu, name))
        ),
    ]


def _concepts(mcu: MCU) -> tuple[str, ...]:
    """What a link's end has to show, as the v4 check reads a combination link."""
    return tuple(f.concept for f in mcu.features) or (mcu.statement,)


def _link_features(
    links: Iterable[tuple[MCURelationship, tuple[str, ...], tuple[str, ...]]],
    support: tuple[str, ...],
    prefix: str,
) -> list[MCUFeature]:
    """The Mac's review m2: a link the fold cannot keep as a link becomes a feature where
    it now lives, in the words of the excerpt that grounds it (the v4 check found one
    when the answer was accepted), so a source still has to show it. A feature on a part
    must pass grounding, which only a quote does."""
    from novelty_harness.mcu.decomposition import supporting_excerpt

    out: list[MCUFeature] = []
    for n, (r, subjects, objects) in enumerate(links, 1):
        excerpt = supporting_excerpt(r.relation, subjects, objects, support)
        concept = excerpt or f"{subjects[0]} {r.relation} {objects[0]}"
        out.append(MCUFeature(feature_id=f"{prefix}:{n}", concept=concept))
    return out


@dataclass(frozen=True)
class FoldNote:
    """One step the fold attached, or one combination's links that end inside one part
    (ids and counts only, never idea text). Every such link is carried as a feature
    where it now lives (the Mac's review m2); this record names them."""

    item_id: str
    carried_by: tuple[str, ...]
    went_to: str
    features: int
    links_carried: tuple[tuple[str, str], ...]  # (subject id, object id), now features
    # Build thread condition (c): a fold feature whose words a feature already on the
    # same carrier has is that one feature; item_id is the folded id, same_as the kept.
    same_as: str = ""

    def record(self) -> dict[str, object]:
        return {
            "item_id": self.item_id,
            "carried_by": list(self.carried_by),
            "went_to": self.went_to,
            "features": self.features,
            "links_carried": [list(x) for x in self.links_carried],
            "same_as": self.same_as or None,
        }


def _words(text: str) -> str:
    return " ".join(text.casefold().split())


def _one_feature_per_words(
    carrier: str,
    features: list[MCUFeature],
    relationships: list[MCURelationship],
    notes: list[FoldNote],
    kept_as_answered: frozenset[str] = frozenset(),
) -> tuple[list[MCUFeature], list[MCURelationship]]:
    """Build thread condition (c): the same words on the same carrier are ONE feature,
    so the comparison is never asked the same thing twice. Only a feature the fold
    added (a reserved prefix) is merged into the first one with its words; the model's
    own features stay as answered, a sub-part's own features (``sub:<id>:<feature>``) too,
    and so does any feature a link ends at. Every merge is a fold note."""
    first: dict[str, str] = {}
    alias: dict[str, str] = {}
    kept: list[MCUFeature] = []
    for f in features:
        key = _words(f.concept)
        if (
            key in first
            and f.feature_id.startswith(_RESERVED)
            and f.feature_id not in kept_as_answered
            # Review of the delta F4: a link's end is never merged away.
            and not any(f.feature_id in (r.subject, r.object) for r in relationships)
        ):
            alias[f.feature_id] = first[key]
            notes.append(FoldNote(f.feature_id, (), carrier, 0, (), first[key]))
            continue
        first.setdefault(key, f.feature_id)
        kept.append(f)
    links: list[MCURelationship] = []
    for r in relationships:
        r = r.model_copy(
            update={
                "subject": alias.get(r.subject, r.subject),
                "object": alias.get(r.object, r.object),
            }
        )
        if r not in links:
            links.append(r)
    return kept, links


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

    def add(self, features: list[MCUFeature], support: tuple[str, ...]) -> None:
        self.carried += [f for f in features if f not in self.carried]
        self.support = _with_support(self.support, support)


def fold_with_notes(
    answer: TypedDecomposition,
) -> tuple[MCUDecomposition, list[TypedRow], list[FoldNote]]:
    """The checked typed answer as the v4 contract, deterministically (replayable from a
    saved v5 answer at 0 calls).

    - A behaviour (how a part acts toward other parts) goes to the whole-idea
      combination as ``behaviour:<reading>:<part id>:N``, its sentence joining that
      combination's support, exactly as steps do (the Mac's review M3); the part keeps
      its own statement and features. With a single part and no whole-idea combination
      it stays on that part.
    - A sub-part folds into its parent: quotes, statement, features, stated fields, links
      (ids renamed) and open questions, as ``sub:<id>...`` features; its behaviours go
      as a part's do.
    - An attached step (a top-level METHOD_STEP the model tied to listed components)
      goes, with its quotes, statement, features, behaviours and fields as
      ``step:<reading>:<id>...`` features and its own links as
      ``step:<reading>:link:<id>:N``, to the whole-idea combination (with a single
      top-level part, to that part); its open questions go to its first carrier's part.
    - Operation sentences become the whole-idea combination's ``step:<reading>:N``.
    - Combinations read a sub-part as its parent and an attached step as its carriers'
      parts; a link that ends inside one part becomes ``assembly:<reading>:link:<id>:N`` where the
      combination now lives; combinations that become the same members are one, each
      merged one's statement kept as ``assembly:<reading>:<id>:statement``; one left
      inside a single part gives that part its quotes as ``assembly:<reading>:<id>:N``
      and its statement. Every id is named by reading (review of the delta F1), so two
      readings' features never collide when reconciliation merges their combinations.
    """
    reading = _reading(answer)
    lifted_from = {c.mcu.mcu_id: c.parent_id or "" for c in answer.candidates}
    answer, shape = reshape(answer)
    lifted = set(shape.lifted)
    homes = _homes(answer)
    by_id = {c.mcu.mcu_id: c for c in answer.candidates}
    steps = attached_steps(answer)
    attached = {c.mcu.mcu_id for c in steps}
    subs: dict[str, list[TypedCandidate]] = {}
    for c in answer.candidates:
        if c.parent_id is not None:
            subs.setdefault(c.parent_id, []).append(c)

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
    rows: list[TypedRow] = []
    notes: list[FoldNote] = []
    parts: dict[str, _Part] = {}
    behaviours: list[tuple[str, str, TypedCandidate]] = []  # (part id, item id, candidate)
    for c in answer.candidates:
        if c.parent_id is not None or c.mcu.mcu_id in attached:
            continue
        part = _Part(
            c,
            [*c.mcu.features],
            [*c.mcu.relationships],
            [*c.unresolved_questions],
            c.source_support,
        )
        behaviours.append((c.mcu.mcu_id, c.mcu.mcu_id, c))
        for sub in subs.get(c.mcu.mcu_id, []):
            sid = sub.mcu.mcu_id
            part.add(_carried_facts(sub, f"sub:{sid}", behaviours=False), sub.source_support)
            behaviours.append((c.mcu.mcu_id, sid, sub))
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

    to_whole: list[MCUFeature] = []  # behaviours and steps for the whole-idea combination
    to_whole_support: tuple[str, ...] = ()
    for home, item, c in behaviours:
        facts = [
            MCUFeature(feature_id=f"behaviour:{reading}:{item}:{n}", concept=b)
            for n, b in enumerate(c.behaviours, 1)
        ]
        if whole_dest and whole_dest not in parts:
            to_whole += facts
            to_whole_support = _with_support(to_whole_support, c.behaviours)
        else:  # the whole idea is one part (or there is a single part): it stays there
            parts[whole_dest or home].add(facts, c.behaviours)
    for c in steps:
        sid = c.mcu.mcu_id
        concepts = {f.feature_id: (f.concept,) for f in c.mcu.features}
        facts = _carried_facts(c, f"step:{reading}:{sid}")
        facts += _link_features(
            ((r, concepts[r.subject], concepts[r.object]) for r in c.mcu.relationships),
            c.source_support,
            f"step:{reading}:link:{sid}",  # never built from a model's feature id
        )
        quotes = (*c.source_support, *c.behaviours)
        first = parts[homes[sid][0]]
        first.questions += [q for q in c.unresolved_questions if q not in first.questions]
        if whole_dest and whole_dest not in parts:
            to_whole += facts
            to_whole_support = _with_support(to_whole_support, quotes)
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

    def inside(k: TypedCombination) -> list[MCURelationship]:
        return [
            r
            for r in k.combination.relationships
            if homes.get(r.subject, (r.subject,))[0] == homes.get(r.object, (r.object,))[0]
        ]

    def inside_features(k: TypedCombination, links: list[MCURelationship]) -> list[MCUFeature]:
        return _link_features(
            ((r, _concepts(by_id[r.subject].mcu), _concepts(by_id[r.object].mcu)) for r in links),
            k.source_support,
            f"assembly:{reading}:link:{k.combination.combination_id}",
        )

    groups: dict[frozenset[str], _Group] = {}
    for k in answer.combinations:
        cid = k.combination.combination_id
        members: tuple[str, ...] = held(k)
        links_inside = inside(k)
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
                    MCUFeature(
                        feature_id=f"assembly:{reading}:{cid}:statement",
                        concept=k.combination.statement,
                    ),
                    *(
                        MCUFeature(feature_id=f"assembly:{reading}:{cid}:{n}", concept=t)
                        for n, t in enumerate(k.source_support, 1)
                    ),
                    *inside_features(k, links_inside),
                ],
                k.source_support,
            )
            rows.append(
                TypedRow(cid, "WHOLE_IDEA" if k.whole_idea else "COMBINATION", 2, only, 0, 0)
            )
            if links_inside:
                own = tuple((r.subject, r.object) for r in links_inside)
                notes.append(FoldNote(cid, (), only, len(links_inside), own))
            continue
        group = groups.setdefault(frozenset(members), _Group(k, members))
        for r in k.combination.relationships:
            if r not in links_inside:
                a = homes.get(r.subject, (r.subject,))[0]
                b = homes.get(r.object, (r.object,))[0]
                group.links.append(r.model_copy(update={"subject": a, "object": b}))
        group.add([*k.combination.features], k.source_support)
        if group.ids:  # merged into the first: its statement stays something to show
            group.add(
                [
                    MCUFeature(
                        feature_id=f"assembly:{reading}:{cid}:statement",
                        concept=k.combination.statement,
                    )
                ],
                (),
            )
        group.add(inside_features(k, links_inside), ())
        if links_inside:
            own = tuple((r.subject, r.object) for r in links_inside)
            notes.append(FoldNote(cid, (), group.first.combination.combination_id, len(own), own))
        group.quotes += [s.quote for s in k.operation]
        group.whole = group.whole or k.whole_idea
        group.ids.append(cid)
    combinations: list[CombinationCandidate] = []
    for group in groups.values():
        fid = group.first.combination.combination_id
        quotes = tuple(dict.fromkeys(group.quotes))
        features = [*group.carried]
        features += [
            # Review round 1 M2: named by reading, so two readings' steps never collide
            # when reconciliation merges equal whole-idea combinations.
            MCUFeature(feature_id=f"step:{reading}:{n}", concept=q)
            for n, q in enumerate(quotes, 1)
        ]
        support = _with_support(group.support, quotes)
        if group.whole:
            features += to_whole
            support = _with_support(support, to_whole_support)
        seen: set[tuple[str, str, str]] = set()
        links: list[MCURelationship] = []
        for r in group.links:
            if (r.subject, r.relation, r.object) not in seen:
                seen.add((r.subject, r.relation, r.object))
                links.append(r)
        # Counted before the same-words merge (confirmation minor): an operation sentence
        # that merges into a statement is still a step, for the record and mark 3b.
        behaviour_count = sum(1 for f in features if f.feature_id.startswith("behaviour:"))
        step_count = sum(1 for f in features if f.feature_id.startswith("step:"))
        features, _ = _one_feature_per_words(fid, features, [], notes)
        combination = group.first.combination.model_copy(
            update={
                "member_ids": group.members,
                "relationships": tuple(links),
                "features": tuple(features),
            }
        )
        combinations.append(CombinationCandidate(combination=combination, source_support=support))
        # On the row that stands: how many of its features are behaviours and how many
        # are steps' (operation sentences and attached steps' facts).
        for cid in group.ids:
            rows.append(
                TypedRow(
                    cid,
                    "WHOLE_IDEA" if group.whole else "COMBINATION",
                    1 if cid == fid else 2,
                    "" if cid == fid else fid,
                    behaviour_count if cid == fid else 0,
                    step_count if cid == fid else 0,
                )
            )
    # Review round 2 m1: a note or row naming a combination merged into another names
    # the one that stands in the folded reading.
    survivor = {cid: g.first.combination.combination_id for g in groups.values() for cid in g.ids}
    notes = [replace(n, went_to=survivor.get(n.went_to, n.went_to)) for n in notes]
    rows = [
        replace(r, parent=survivor.get(r.parent, r.parent)) if r.kind == "ATTACHED_STEP" else r
        for r in rows
    ]
    for pid, part in parts.items():
        answered = frozenset(
            f"sub:{sub.mcu.mcu_id}:{f.feature_id}"
            for sub in subs.get(pid, [])
            for f in sub.mcu.features
        )
        part.features, part.relationships = _one_feature_per_words(
            pid, part.features, part.relationships, notes, answered
        )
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
            if row.depth == 1 and row.item_id in {c.mcu.mcu_id for c in answer.candidates}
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


@dataclass(frozen=True)
class HeldAnswer:
    """ADR-140: a rejected v5 answer as held for the answers after it, with EVERY check's
    findings on it, whatever refused it first (build thread ruling of 30 Dec, taking
    stock): a candidate's permissions come from the findings on its own baseline (the
    first rejected answer holding its id) and from nothing later.

    - scope_named: candidates part scope names (framing or summary): they may go.
    - ungrounded: candidates whose own statement or quotes fail grounding: they may go.
    - nesting: the answer has more than 8 top-level parts, or one top-level part
      holding more than 8 in all: any of its candidates may gain or change a parent.
    - bad_parent: candidates whose parent is not a top-level part: their parent may
      change."""

    answer: TypedDecomposition
    message: str
    scope_named: frozenset[str] = frozenset()
    ungrounded: frozenset[str] = frozenset()
    nesting: bool = False
    bad_parent: frozenset[str] = frozenset()


def ungrounded_ids(answer: TypedDecomposition, original: str) -> frozenset[str]:
    """The candidates a grounding refusal names by their own statement or quotes: a
    quote that is not an exact excerpt of the input, or a statement inside none of the
    candidate's quotes (v4's ``validate_candidate``, its first two tests). A feature,
    relationship or graph fault names no candidate (the fix is to the feature)."""
    failing: set[str] = set()
    for c in answer.candidates:
        if any(q not in original for q in c.source_support) or not any(
            c.mcu.statement in q for q in c.source_support
        ):
            failing.add(c.mcu.mcu_id)
    return frozenset(failing)


def parent_findings(answer: TypedDecomposition) -> tuple[bool, frozenset[str]]:
    """The nesting finding (TOO_MANY_TOP_LEVEL or ONE_PARENT_TOO_MANY would hold) and the
    candidates BAD_PARENT would name, as ``validate_typed`` computes them, on any answer
    that parses. Where the attached steps cannot be read, steps count as top-level
    parts (never a smaller count than the answer shows)."""
    by_id = {c.mcu.mcu_id: c for c in answer.candidates}
    try:
        attached = {c.mcu.mcu_id for c in attached_steps(answer)}
    except (KeyError, ValueError):
        attached = set[str]()
    bad = frozenset(
        c.mcu.mcu_id
        for c in answer.candidates
        if c.parent_id is not None
        and (
            c.parent_id not in by_id
            or by_id[c.parent_id].parent_id is not None
            or c.parent_id in attached
        )
    )
    top_ids = {c.mcu.mcu_id for c in answer.candidates if c.parent_id is None} - attached
    sub_ids = [c.mcu.mcu_id for c in answer.candidates if c.parent_id is not None]
    nesting = len(top_ids) > TOP_LEVEL_LIMIT or (
        len(top_ids) == 1 and bool(sub_ids) and 1 + len(sub_ids) > TOP_LEVEL_LIMIT
    )
    return nesting, bad


# ADR-146 (opt-in rule keep-longer-quote-v1, the build thread's ruling of 1 Jan): a
# baseline quote counts as kept when the SAME candidate now quotes an exact input span
# that contains it and stays inside the input sentence or sentences the baseline quote
# lies in. Sentences end where part scope's split ends them (white space after ".",
# "!" or "?"; also after an ellipsis sign, and after closing quote marks or brackets
# that follow the mark), and at
# any line or paragraph break (stricter). A quote that starts or ends in the white space
# between sentences is never kept this way. Such a quote is reported as LONGER.
KEPT_AS_LONGER = "LONGER"
NOT_LOST = frozenset({"EXEMPT", KEPT_AS_LONGER})
_MARK = "[.!?\u2026]"
_CLOSERS = "[\"'\u2019\u201d)\\]]"
_SENTENCE_END = re.compile(
    rf"(?:(?<={_MARK})|(?<={_MARK}{_CLOSERS})|(?<={_MARK}{_CLOSERS}{_CLOSERS}))\s+"
    "|[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]+"
)


def _sentence_spans(original: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start = 0
    for end in _SENTENCE_END.finditer(original):
        spans.append((start, end.start()))
        start = end.end()
    spans.append((start, len(original)))
    return spans


def _occurrences(needle: str, text: str) -> Iterator[int]:
    at = text.find(needle)
    while at != -1:
        yield at
        at = text.find(needle, at + 1)


def longer_within_sentences(quote: str, longer: str, original: str) -> bool:
    """True when ``longer`` is an exact span of ``original`` holding ``quote`` and, for
    some place of ``longer`` in the input and of ``quote`` inside it, ``longer`` does not
    reach past the sentence where ``quote`` starts or the sentence where it ends."""
    if not quote or quote == longer or quote not in longer:
        return False
    spans = _sentence_spans(original)

    def sentence_of(at: int) -> tuple[int, int] | None:
        for first, last in spans:
            if first <= at < last:
                return first, last
        return None  # inside a sentence break: no sentence holds it

    for at in _occurrences(longer, original):
        for inner in _occurrences(quote, longer):
            first = sentence_of(at + inner)
            last = sentence_of(at + inner + len(quote) - 1)
            if first is None or last is None:
                continue
            if first[0] <= at and at + len(longer) <= last[1]:
                return True
    return False


def typed_kept_faults(
    rejected: Sequence[HeldAnswer],
    answer: TypedDecomposition,
    original: str,
    *,
    longer_quote: bool = False,
) -> tuple[tuple[str, str], ...]:
    """What a later answer lost of the rejected v5 answers before it, beyond ADR-114's
    candidate retention: the Mac's five points and the build thread's rulings of 30 Dec
    (kind of fault, an id of a rejected answer; never idea text). Identity is the id.

    - ID: a candidate of the first rejected answer (the baseline, as for ADR-114) that
      no refusal named is not in this answer under its own id. A candidate first given
      in a later rejected answer is not required (it was not in the baseline; its
      sentences, quotes and questions are held all the same), so a rejected rename is
      no dead end.
    - SENTENCE: a behaviour or operation sentence of a rejected answer that is an exact
      excerpt of the input no longer stands as a behaviour of some candidate or as an
      operation sentence (held for named candidates too). One that is not an excerpt
      (what QUOTE_NOT_IN_INPUT names) may change or go: EXEMPT, recorded.
    - QUESTION: an open question or global unknown is no question or unknown now (held
      for named candidates too: the strict side).
    - QUOTE: a candidate's source quote that is an excerpt of the input is no candidate's
      quote now (one that is not an excerpt may go: EXEMPT). Not held for a candidate a
      part-scope refusal named: a framing sentence supports no real part.
    - KIND: a candidate became a METHOD_STEP; TIE: it gained carried_by; PARENT: it
      gained a parent_id, unless a refusal so far asked for nesting (TOO_MANY_TOP_LEVEL,
      ONE_PARENT_TOO_MANY). Checked id to id against the first rejected answer that held
      the id; not for a candidate a part-scope refusal named."""
    faults: list[tuple[str, str]] = []
    stands = {b for c in answer.candidates for b in c.behaviours}
    stands |= {s.quote for k in answer.combinations for s in k.operation}
    quotes = {q for c in answer.candidates for q in c.source_support}
    questions = {q for c in answer.candidates for q in c.unresolved_questions}
    questions |= set(answer.global_unknowns)
    by_id = {c.mcu.mcu_id: c for c in answer.candidates}
    # The baseline of an id: the first rejected answer holding it, and how that answer's
    # refusal named it. A naming in a later answer excuses nothing the baseline held.
    baseline: dict[str, tuple[TypedCandidate, HeldAnswer]] = {}
    for held in rejected:
        for c in held.answer.candidates:
            cid = c.mcu.mcu_id
            in_scope = cid in held.scope_named
            baseline.setdefault(cid, (c, held))
            for b in c.behaviours:
                if b not in original:
                    faults.append(("EXEMPT", cid))
                elif b not in stands:
                    faults.append(("SENTENCE", cid))
            if any(q not in questions for q in c.unresolved_questions):
                faults.append(("QUESTION", cid))
            if in_scope:
                continue  # its quotes in THIS answer are framing or summary words
            for q in c.source_support:
                if q not in original:
                    faults.append(("EXEMPT", cid))
                elif q not in quotes:
                    now_quotes = by_id[cid].source_support if cid in by_id else ()
                    if longer_quote and any(
                        longer_within_sentences(q, longer, original)
                        for longer in now_quotes
                        if longer in original
                    ):
                        faults.append((KEPT_AS_LONGER, cid))
                    else:
                        faults.append(("QUOTE", cid))
        for k in held.answer.combinations:
            for step in k.operation:
                if step.quote not in original:
                    faults.append(("EXEMPT", k.combination.combination_id))
                elif step.quote not in stands:
                    faults.append(("SENTENCE", k.combination.combination_id))
        if any(q not in questions for q in held.answer.global_unknowns):
            faults.append(("QUESTION", "global_unknowns"))
    required = {c.mcu.mcu_id for c in rejected[0].answer.candidates} if rejected else set[str]()
    for cid, (c, held) in baseline.items():
        if cid in held.scope_named:
            continue  # named in its own baseline by part scope: it may go or change
        now = by_id.get(cid)
        if now is None:
            if cid in required and cid not in held.ungrounded:
                faults.append(("ID", cid))
            continue
        if now.kind == "METHOD_STEP" and c.kind != "METHOD_STEP":
            faults.append(("KIND", cid))
        if now.carried_by and not c.carried_by:
            faults.append(("TIE", cid))
        if (
            now.parent_id is not None
            and now.parent_id != c.parent_id
            and not held.nesting
            and cid not in held.bad_parent
        ):
            faults.append(("PARENT", cid))
    return tuple(dict.fromkeys(faults))
