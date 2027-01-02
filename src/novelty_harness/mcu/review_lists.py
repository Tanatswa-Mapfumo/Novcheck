"""ADR-148 (Proposed, research rule review-failed-parts-v1): each structural test lists
the parts it finds, and ``passed`` is derived from that list.

In the structure review each of the six tests answers ``passed`` true, false or null
and names ``mcu_ids``. A test that is not passed blocks the parts it names, or EVERY
target when it names none; and a test can answer false while its own explanation says
nothing fails. With the rule the review is asked for a different answer shape: every
test gives one list, named for what it lists (REMOVAL: the parts that could be removed
without losing a claimed contribution; the other five likewise), and says whether it
could judge at all. The native view derives the old shape from it:

- could not judge: ``passed`` null and the listed parts (none blocks every target, as
  today);
- judged with an empty list: ``passed`` true;
- judged with parts listed: ``passed`` false, naming exactly those parts.

So a failed test always names its parts, and a "no" that lists nothing cannot occur.
The native view (``StructuralReviewListedV1``) is a ``StructuralReviewV2`` carrying the
derived tests and the model's own lists; everything after the review reads it exactly as
it reads a review today. Without the rule nothing changes (byte-identical).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any, Literal, cast

from pydantic import ConfigDict, model_validator

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.idea import NonBlankText
from novelty_harness.domain.ids import MCUId
from novelty_harness.mcu.critic import StructuralTestResult
from novelty_harness.mcu.reference_critic import (
    _SEVERITIES,  # pyright: ignore[reportPrivateUsage]
    _TEST_NAMES,  # pyright: ignore[reportPrivateUsage]
    ContextScopeJudgmentV1,
    StructuralReviewV2,
    StructuralVerdict,
)
from novelty_harness.mcu.reference_models import ReferenceContract
from novelty_harness.mcu.reference_prompts import REFERENCE_REVIEW_INSTRUCTION
from novelty_harness.mcu.reference_reask import REVIEW_NOTES, VERDICT_CHANGED
from novelty_harness.runtime.semantic.reask import FactsUnreadable, json_rows, json_text

REVIEW_FAILED_PARTS = "review-failed-parts-v1"
REVIEW_LISTS_VERSION = "mcu-structural-review-lists-v1"

# Each test's list, named for what it lists (the master spec's six questions).
LIST_FIELDS: dict[str, str] = {
    "REMOVAL": "removable_without_loss_mcu_ids",
    "INDEPENDENCE": "not_comparable_alone_mcu_ids",
    "RELATIONSHIP_PRESERVATION": "mechanism_broken_mcu_ids",
    "MERGE": "bundles_independent_units_mcu_ids",
    "PARAPHRASE_STABILITY": "differs_between_views_mcu_ids",
    "SPECIFICITY": "context_detail_only_mcu_ids",
}
LIST_MEANINGS: dict[str, str] = {
    "REMOVAL": "the output MCUs that could be removed without losing any meaningful "
    "claimed contribution",
    "INDEPENDENCE": "the output MCUs that cannot reasonably be compared with prior work "
    "by themselves",
    "RELATIONSHIP_PRESERVATION": "the output MCUs whose split destroys the mechanism that "
    "creates the claimed contribution (an essential link the input states is lost)",
    "MERGE": "the output MCUs that bundle independent units, so that no single source "
    "would need to contain all of them",
    "PARAPHRASE_STABILITY": "the output MCUs that are not materially equivalent between "
    "the two independently derived readings",
    "SPECIFICITY": "the output MCUs whose apparent novelty rests only on arbitrary "
    "contextual detail",
}


class ListedTestV1(ContractModel):
    """One test's answer: whether it could judge, and the parts it lists."""

    model_config = ConfigDict(frozen=True)
    test_name: Literal[
        "REMOVAL",
        "INDEPENDENCE",
        "RELATIONSHIP_PRESERVATION",
        "MERGE",
        "PARAPHRASE_STABILITY",
        "SPECIFICITY",
    ]
    judged: bool
    removable_without_loss_mcu_ids: tuple[MCUId, ...] | None = None
    not_comparable_alone_mcu_ids: tuple[MCUId, ...] | None = None
    mechanism_broken_mcu_ids: tuple[MCUId, ...] | None = None
    bundles_independent_units_mcu_ids: tuple[MCUId, ...] | None = None
    differs_between_views_mcu_ids: tuple[MCUId, ...] | None = None
    context_detail_only_mcu_ids: tuple[MCUId, ...] | None = None
    severity: Literal["INFO", "WARNING", "MATERIAL"]
    explanation: NonBlankText
    source_support: tuple[NonBlankText, ...] = ()

    @model_validator(mode="after")
    def _one_list(self) -> ListedTestV1:
        own = LIST_FIELDS[self.test_name]
        given = {name for name in LIST_FIELDS.values() if getattr(self, name) is not None}
        if given != {own}:
            raise ValueError(f"{self.test_name} gives exactly its own list, {own}")
        return self

    @property
    def listed(self) -> tuple[str, ...]:
        value: tuple[str, ...] | None = getattr(self, LIST_FIELDS[self.test_name])
        return value or ()

    def as_result(self) -> StructuralTestResult:
        """The derived test: passed from the list (null when it could not judge)."""
        return StructuralTestResult(
            test_name=self.test_name,
            mcu_ids=self.listed,
            passed=None if not self.judged else not self.listed,
            severity=self.severity,
            explanation=self.explanation,
            source_support=self.source_support,
        )


class StructuralReviewListsV1(ReferenceContract):
    """The review's answer under the rule (the model's own words and lists)."""

    prompt_version: Literal["mcu-structural-review-lists-v1"] = "mcu-structural-review-lists-v1"
    inventory_digest: NonBlankText
    plan_digest: NonBlankText
    construction_digest: NonBlankText
    test_lists: tuple[ListedTestV1, ...]
    context_binding_reviews: tuple[ContextScopeJudgmentV1, ...]
    unresolved_disagreements: tuple[NonBlankText, ...]


class StructuralReviewListedV1(StructuralReviewV2):
    """The native view: the review as every later step reads it, with the derived tests
    and the model's own lists kept beside them."""

    prompt_version: Literal["mcu-structural-review-lists-v1"] = (  # pyright: ignore[reportIncompatibleVariableOverride]
        "mcu-structural-review-lists-v1"
    )
    test_lists: tuple[ListedTestV1, ...]


def listed_view(answer: StructuralReviewListsV1) -> StructuralReviewListedV1:
    return StructuralReviewListedV1(
        inventory_digest=answer.inventory_digest,
        plan_digest=answer.plan_digest,
        construction_digest=answer.construction_digest,
        structural_tests=tuple(t.as_result() for t in answer.test_lists),
        context_binding_reviews=answer.context_binding_reviews,
        unresolved_disagreements=answer.unresolved_disagreements,
        test_lists=answer.test_lists,
    )


# The Mac's read A8-F2: a test whose list names exactly one id, and that id is no part of
# the construction, is pinned by this mark instead of its (empty) set of parts, so a
# re-ask may replace that one id by exactly one part, and by nothing else.
LONE_WRONG_ID = " listing one id that is no part"


def _listing(ids: Sequence[str], known: frozenset[str] | None) -> str:
    """What is pinned of a test's list: the set of its ids that are construction parts
    (every id when the parts are not known), or the lone-wrong-id mark."""
    if known is None:
        return " listing " + json.dumps(sorted(set(ids)))
    parts = sorted(set(ids) & known)
    if not parts and len(set(ids)) == 1:
        return LONE_WRONG_ID
    return " listing " + json.dumps(parts)


def listed_verdict_facts(
    data: Any, known: frozenset[str] | None = None
) -> list[StructuralVerdict] | None:
    """The derived verdicts of a lists answer, read from plain JSON (ADR-056 guard).

    As ``structural_verdict_facts``: ``None`` for a wrong top-level shape;
    ``FactsUnreadable`` when a verdict cannot be read (a row that is not an object, an
    unknown test name or severity, ``judged`` not a boolean, its own list missing or not
    a list, or one test judged two different ways). The Mac's read A8-F1: the severity
    carries what is pinned of the list (``_listing``), so across schema re-asks a test
    keeps the construction parts it names, as across grounding re-asks."""
    rows = json_rows(data, "test_lists")
    if rows is None:
        return None
    facts: list[StructuralVerdict] = []
    seen: dict[str, StructuralVerdict] = {}
    for row in rows:
        name = json_text(row, "test_name") or ""
        severity = json_text(row, "severity") or ""
        if name not in _TEST_NAMES or severity not in _SEVERITIES:
            raise FactsUnreadable()
        judged: Any = row.get("judged")
        listed: Any = row.get(LIST_FIELDS[name])
        if not isinstance(judged, bool) or not isinstance(listed, list):
            raise FactsUnreadable()
        ids = cast(list[Any], listed)
        if not all(isinstance(i, str) for i in ids):
            raise FactsUnreadable()
        fact: StructuralVerdict = (
            name,
            None if not judged else not ids,
            severity + _listing(cast(list[str], ids), known),
        )
        if seen.setdefault(name, fact) != fact:
            raise FactsUnreadable()
        facts.append(fact)
    return facts


def _same(pinned: tuple[bool | None, str], fact: tuple[bool | None, str]) -> bool:
    """Equal, or one side the lone-wrong-id mark and the other exactly one part."""
    if pinned == fact:
        return True
    (p_passed, p_mark), (f_passed, f_mark) = pinned, fact
    if p_passed != f_passed:
        return False
    for lone, other in ((p_mark, f_mark), (f_mark, p_mark)):
        if lone.endswith(LONE_WRONG_ID):
            base = lone[: -len(LONE_WRONG_ID)]
            tail = other.removeprefix(base + " listing ")
            if tail != other:
                try:
                    parts: Any = json.loads(tail)
                except ValueError:
                    return False
                return isinstance(parts, list) and len(cast(list[Any], parts)) == 1
    return False


def listed_verdicts_kept(
    first: Sequence[StructuralVerdict], retry: Sequence[StructuralVerdict]
) -> bool:
    """As ``structural_verdicts_kept``, with the lone-wrong-id mark (``_same``)."""
    again: dict[str, list[tuple[bool | None, str]]] = {}
    for name, passed, mark in retry:
        again.setdefault(name, []).append((passed, mark))
    return all(
        len(again.get(name, [])) == 1 and _same((passed, mark), again[name][0])
        for name, passed, mark in first
    )


def merge_listed_verdicts(
    pinned: dict[str, tuple[bool | None, str]], facts: Sequence[StructuralVerdict]
) -> bool:
    """As ``merge_structural_verdicts``, with the lone-wrong-id mark: a part that
    replaced the lone id is pinned from then on."""
    for name, passed, mark in facts:
        if name in pinned and not _same(pinned[name], (passed, mark)):
            return False
    for name, passed, mark in facts:
        if name not in pinned or not mark.endswith(LONE_WRONG_ID):
            pinned[name] = (passed, mark)
    return True


def _pinned(answer: StructuralReviewListsV1, known: frozenset[str]) -> list[StructuralVerdict]:
    """Each test's derived verdict, with its severity and what is pinned of its list:
    the set of its ids that are construction parts (review finding 2, and its
    confirmation: an id that is no part, what REVIEW_TEST_REFERENCE asks to correct, is
    not pinned), or the lone-wrong-id mark (the Mac's read A8-F2)."""
    return [
        (t.test_name, t.as_result().passed, t.severity + _listing(t.listed, known))
        for t in answer.test_lists
    ]


def preserve_listed_verdicts(
    first: StructuralReviewListsV1,
    retry: StructuralReviewListsV1,
    known: frozenset[str],
) -> None:
    """ADR-053 option (a) for the lists shape: a re-ask may add support or correct an id
    that is no part of the construction, never change a test's judged state, its
    severity or which construction parts it lists; a lone id that is no part may be
    replaced by exactly one part."""
    if not listed_verdicts_kept(_pinned(first, known), _pinned(retry, known)):
        raise ValueError(VERDICT_CHANGED)


# The fixed re-ask notes in the lists shape's own words (review finding 1): the same
# messages and categories as REVIEW_NOTES, never "passed" or "mcu_ids".
REVIEW_LISTS_NOTES: Mapping[str, tuple[str, str]] = {
    **REVIEW_NOTES,
    "invalid structural test MCU reference": (
        "REVIEW_TEST_REFERENCE",
        "Each test_lists entry's own list names distinct MCU IDs of the actual construction.",
    ),
    "meaning-level structural judgment requires input support": (
        "REVIEW_STRUCTURAL_SUPPORT",
        "Every test_lists entry whose judged is true must carry source_support excerpts "
        "copied character-for-character from the original_input context block. Keep every "
        "entry's judged value, its own list and its severity exactly as in the rejected "
        "proposal and change only source_support: remove or replace every excerpt that is "
        "not one unbroken span of original_input, and add one where an entry has none.",
    ),
}


_SHAPE_START = "Evidence rule (native validation rejects the whole review otherwise):"
_UNKNOWN_NULL = "Unknown is null, never pass."


def _lists_instruction() -> str:
    head = REFERENCE_REVIEW_INSTRUCTION[: REFERENCE_REVIEW_INSTRUCTION.index(_SHAPE_START)]
    # Review finding 3: the lists shape has no null and no passed.
    head = head.replace(_UNKNOWN_NULL, "Unknown is judged false, never an empty judged list.")
    lists = "\n".join(
        f"- {name}: {field}, {LIST_MEANINGS[name]}." for name, field in LIST_FIELDS.items()
    )
    return (
        head
        + """Answer shape (rule review-failed-parts-v1): instead of passed, every test gives
one list, named for what it lists, and says whether it could judge. judged is false only
when the test cannot be decided from the context (unknown); then its list names the
parts the undecided question concerns (not parts it finds), or is empty.
When judged is true, the list names exactly the actual
output MCU IDs the test finds, and an empty list means the test finds nothing. A test
is failed exactly when it is judged and its list is not empty; never list a part the
explanation does not find. Each test gives its own list and no other:
"""
        + lists
        + """
Evidence rule (native validation rejects the whole review otherwise): a judged test
requires at least one source_support excerpt, and every excerpt is copied
character-for-character from the original_input context block (a contiguous span of
it, no paraphrase, ellipsis or ID). An empty source_support is allowed only when judged
is false. Each of the six test_lists entries has this shape:
{"test_name": "<REMOVAL|INDEPENDENCE|RELATIONSHIP_PRESERVATION|MERGE|
PARAPHRASE_STABILITY|SPECIFICITY>", "judged": <true|false>,
"<that test's list name>": ["<actual output MCU ID>"],
"severity": "<INFO|WARNING|MATERIAL>", "explanation": "<reason>",
"source_support": ["<exact excerpt copied from original_input>"]}
Before returning, check every judged entry has a non-empty source_support of exact
original_input excerpts.
"""
    )


REFERENCE_REVIEW_LISTS_INSTRUCTION = _lists_instruction()
