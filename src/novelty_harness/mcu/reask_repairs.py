"""ADR-146 (Proposed, opt-in): two 0-call repairs of a decomposition answer, before its
checks run. Each is its own answer-recovery rule, off by default; a run without them
is byte-identical.

- ``repair-uniform-span-v1``: a quote (a candidate's or a combination's source_support
  item, a typed behaviour or operation sentence) that is not an exact excerpt of the
  original input, but matches exactly one span of it once white space, quote marks,
  dashes and letter case are made uniform, is replaced by that exact span of the input.
  Nothing else: no other change of wording is forgiven, and two or more matching spans
  leave the quote as it is (the check then refuses it as before).
- ``repair-endpoint-concept-v1``: a relationship endpoint of a part that names no
  feature id of that part, but equals (letter case aside) the concept of exactly one of
  its features, is replaced by that feature's id. Ambiguous or unknown: left as it is.
- ``repair-combination-endpoint-v1`` (the build thread's ruling of 1 Jan, "3c"): a
  combination relationship endpoint that is no member id but is, exactly, a feature id
  declared by one part of the answer and that part is a member of the combination, is
  replaced by that member's id. A feature id declared by no part, by two or more parts,
  or by a part that is not a member is left as it is (the check refuses it as before),
  and no repair makes a link from a member to itself or repeats a relationship the
  combination already gives.

A repaired answer then passes every check as any other answer. Each repair is recorded
by kind and JSON path only (never text), so the report can list it. The repairs work on
the parsed answer and never choose what supports a part.
"""

from __future__ import annotations

from dataclasses import dataclass

from novelty_harness.domain.mcu import MCURelationship
from novelty_harness.mcu.typed_decomposition import (
    OperationStep,
    TypedCandidate,
    TypedCombination,
    TypedDecomposition,
)

UNIFORM_SPAN = "repair-uniform-span-v1"
ENDPOINT_CONCEPT = "repair-endpoint-concept-v1"
COMBINATION_ENDPOINT = "repair-combination-endpoint-v1"
REPAIR_RULES = (UNIFORM_SPAN, ENDPOINT_CONCEPT, COMBINATION_ENDPOINT)

_QUOTES = {
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": "'",
    "\u201b": "'",
    "`": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u201e": '"',
    "\u201f": '"',
}
_DASHES = dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-")


@dataclass(frozen=True)
class Repair:
    """One repaired item: the rule and the JSON path of the item (no text)."""

    rule: str
    path: str

    def as_json(self) -> dict[str, str]:
        return {"rule": self.rule, "path": self.path}


def _uniform(text: str) -> tuple[str, list[tuple[int, int]]]:
    """The uniform form of ``text`` and, for each of its characters, the span of
    ``text`` it stands for (a run of white space becomes one space)."""
    out: list[str] = []
    spans: list[tuple[int, int]] = []
    i = 0
    while i < len(text):
        char = text[i]
        if char.isspace():
            j = i
            while j < len(text) and text[j].isspace():
                j += 1
            out.append(" ")
            spans.append((i, j))
            i = j
            continue
        char = _QUOTES.get(char, _DASHES.get(char, char))
        lowered = char.lower()
        # Letter case only: a character whose lower case does not map back to it (the
        # Kelvin or Ohm sign, a compatibility form) or is longer is kept as it is.
        out.append(lowered if len(lowered) == 1 and lowered.upper() == char else char)
        spans.append((i, i + 1))
        i += 1
    return "".join(out), spans


def uniform_span(quote: str, original: str) -> str | None:
    """The one span of ``original`` that ``quote`` matches once white space, quote marks,
    dashes and letter case are made uniform; None when there is none or more than one,
    or when the quote is already an exact excerpt."""
    if quote in original:
        return None
    wanted, _ = _uniform(quote.strip())
    if not wanted.strip():
        return None
    text, spans = _uniform(original)
    found: list[int] = []
    start = text.find(wanted)
    while start != -1:
        found.append(start)
        if len(found) > 1:
            return None
        start = text.find(wanted, start + 1)
    if len(found) != 1:
        return None
    first, last = found[0], found[0] + len(wanted) - 1
    span = original[spans[first][0] : spans[last][1]]
    return span if span.strip() else None


def _fixed(
    values: tuple[str, ...], original: str, path: str, done: list[Repair]
) -> tuple[str, ...]:
    out: list[str] = []
    for j, value in enumerate(values):
        span = uniform_span(value, original)
        if span is not None:
            done.append(Repair(UNIFORM_SPAN, f"{path}[{j}]"))
        out.append(value if span is None else span)
    return tuple(out)


def _repair_spans(
    answer: TypedDecomposition, original: str, done: list[Repair]
) -> TypedDecomposition:
    candidates = tuple(
        c.model_copy(
            update={
                "source_support": _fixed(
                    c.source_support, original, f"candidates[{i}].source_support", done
                ),
                "behaviours": _fixed(c.behaviours, original, f"candidates[{i}].behaviours", done),
            }
        )
        for i, c in enumerate(answer.candidates)
    )
    combinations: list[TypedCombination] = []
    for k, combination in enumerate(answer.combinations):
        support = _fixed(
            combination.source_support, original, f"combinations[{k}].source_support", done
        )
        steps: list[OperationStep] = []
        for j, step in enumerate(combination.operation):
            span = uniform_span(step.quote, original)
            if span is not None:
                done.append(Repair(UNIFORM_SPAN, f"combinations[{k}].operation[{j}].quote"))
                step = step.model_copy(update={"quote": span})
            steps.append(step)
        combinations.append(
            combination.model_copy(update={"source_support": support, "operation": tuple(steps)})
        )
    return answer.model_copy(update={"candidates": candidates, "combinations": tuple(combinations)})


def _repair_endpoints(answer: TypedDecomposition, done: list[Repair]) -> TypedDecomposition:
    candidates: list[TypedCandidate] = []
    for i, candidate in enumerate(answer.candidates):
        mcu = candidate.mcu
        ids = {f.feature_id for f in mcu.features}
        folded_ids = {fid.casefold() for fid in ids}
        by_concept: dict[str, set[str]] = {}
        for feature in mcu.features:
            by_concept.setdefault(feature.concept.strip().casefold(), set()).add(feature.feature_id)
        relationships: list[MCURelationship] = []
        for j, relationship in enumerate(mcu.relationships):
            update: dict[str, str] = {}
            for end in ("subject", "object"):
                value: str = getattr(relationship, end)
                if value in ids or value.strip().casefold() in folded_ids:
                    continue  # an id (in whatever case) is never read as a concept
                matches = by_concept.get(value.strip().casefold(), set())
                if len(matches) == 1:
                    update[end] = next(iter(matches))
                    done.append(
                        Repair(ENDPOINT_CONCEPT, f"candidates[{i}].mcu.relationships[{j}].{end}")
                    )
            changed = relationship.model_copy(update=update) if update else relationship
            if update and changed.subject.strip().casefold() == changed.object.strip().casefold():
                # A link from a feature to itself is never made by a repair.
                del done[len(done) - len(update) :]
                changed = relationship
            relationships.append(changed)
        candidates.append(
            candidate.model_copy(
                update={"mcu": mcu.model_copy(update={"relationships": tuple(relationships)})}
            )
        )
    return answer.model_copy(update={"candidates": tuple(candidates)})


def _repair_combination_endpoints(
    answer: TypedDecomposition, done: list[Repair]
) -> TypedDecomposition:
    owners: dict[str, set[str]] = {}
    for candidate in answer.candidates:
        for feature in candidate.mcu.features:
            owners.setdefault(feature.feature_id, set()).add(candidate.mcu.mcu_id)
    combinations: list[TypedCombination] = []
    for k, typed in enumerate(answer.combinations):
        combination = typed.combination
        members = set(combination.member_ids)
        relationships: list[MCURelationship] = []
        for j, relationship in enumerate(combination.relationships):
            update: dict[str, str] = {}
            for end in ("subject", "object"):
                value: str = getattr(relationship, end)
                if value in members:
                    continue
                declared = owners.get(value, set())
                if len(declared) == 1 and declared <= members:
                    update[end] = next(iter(declared))
            changed = relationship.model_copy(update=update) if update else relationship
            if update and (
                changed.subject == changed.object
                or changed in combination.relationships
                or changed in relationships
            ):
                # A link from a member to itself, or one the combination already gives,
                # is never made by a repair.
                changed = relationship
                update = {}
            for end in update:
                done.append(
                    Repair(
                        COMBINATION_ENDPOINT,
                        f"combinations[{k}].combination.relationships[{j}].{end}",
                    )
                )
            relationships.append(changed)
        combinations.append(
            typed.model_copy(
                update={
                    "combination": combination.model_copy(
                        update={"relationships": tuple(relationships)}
                    )
                }
            )
        )
    return answer.model_copy(update={"combinations": tuple(combinations)})


def repair_answer(
    answer: TypedDecomposition, original: str, rules: frozenset[str]
) -> tuple[TypedDecomposition, tuple[Repair, ...]]:
    """The answer with the named repairs made, and what was done. The caller checks the
    result again against the schema (model_copy does not validate). With no repair rule
    named, or nothing to repair, the same answer comes back with no repair."""
    done: list[Repair] = []
    repaired = answer
    if UNIFORM_SPAN in rules:
        repaired = _repair_spans(repaired, original, done)
    if ENDPOINT_CONCEPT in rules:
        repaired = _repair_endpoints(repaired, done)
    if COMBINATION_ENDPOINT in rules:
        repaired = _repair_combination_endpoints(repaired, done)
    return (repaired, tuple(done)) if done else (answer, ())
