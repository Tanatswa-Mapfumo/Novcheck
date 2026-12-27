"""ADR-083: the attempt-2 note of a rebuttal or judge step names attempt 1's rule.

Before this, a rebuttal or judge retry appended only the fixed
``RECOVERY_INSTRUCTION``, so the model was not told which rule it broke. Under the
``named-rule-v1`` selector (reference profile only) attempt 2 also carries the exact
rejected rule, as the batch named re-ask does (ADR-072), and says what the retry
guard keeps. Only an exact ``PHASE7_MESSAGES`` constant, or one of two fixed
phrases, is ever named: model or runtime text never enters an instruction.

Prosecution and defence single-target calls keep their generic bytes; absent the
selector every task keeps its exact attempt-2 bytes.
"""

import copy
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal, cast

from pydantic import BaseModel, JsonValue, ValidationError

from novelty_harness.adjudication.batch_prompts import (
    ALLOWED_RULES,
    SCHEMA_RULE,
    UNNAMED_RULE,
    shared_value_error,
)
from novelty_harness.adjudication.models import (
    CITATION_FIELDS,
    GROUP_FIELDS,
    StepFieldPatchV1,
    StepListPatchV1,
    StepRecoveryItemsRejected,
    StepRecoveryItemV1,
)
from novelty_harness.adjudication.prompts import RECOVERY_INSTRUCTION, UNTRUSTED_CONTEXT_SUFFIX
from novelty_harness.adjudication.rejection_messages import PHASE7_MESSAGES
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.reask import native_value_error
from novelty_harness.runtime.tracing.hashing import canonical_json

if TYPE_CHECKING:
    from novelty_harness.adjudication.packet import AdjudicationCasePacket
    from novelty_harness.evidence.graph.assessment_view import CommittedComparisonView

STEP_RECOVERY_KEY = "phase7_step_recovery_note"
StepRecoveryNote = Literal[
    "generic-v1", "named-rule-v1", "named-items-v1", "patch-items-v1", "patch-fields-v1"
]

# The facts each task's retry guard compares (reask_guard.rebuttal_guard and
# judge_guard). A keep line never invites a change the guard refuses.
REBUTTAL_KEEP = (
    " Keep the role, the target, and each input need's target and gate and each "
    "research gap's target, gap_type and requesting_stage. Repair only what the rule "
    "names, for example a dispute, argument, comparison or passage ID list."
)
JUDGE_KEEP = (
    " Keep each supplied argument in the same accepted, rejected or uncertain group "
    "(an argument listed in two groups may move only to uncertain), the same "
    "proposed_gate_c and proposed_gate_d, the same phase6_basis_ids that the packet "
    "holds, the counterfactual's presence, removed_element, "
    "substantial_equivalence_after_removal and, when the packet holds it, "
    "nearest_comparison_id, and each input need's target and gate and each research "
    "gap's target, gap_type and requesting_stage. Repair only what the rule names."
)
NAMED_TASKS: Mapping[str, str] = {"phase7_rebuttal": REBUTTAL_KEEP, "phase7_judge": JUDGE_KEEP}
# The store's semantic kinds of the named tasks.
NAMED_KINDS: Mapping[str, str] = {"REBUTTAL": REBUTTAL_KEEP, "JUDGE_RUN": JUDGE_KEEP}


# Previous answer (Proposed, later file): a whole-answer named retry asks the model to
# keep values of "your previous answer" but did not show it; with this selector the
# retry carries a previous_answer block (attempt 1's answer as canonical JSON) and the
# note below. Absent: today's bytes. Patch retries are unchanged (the app keeps values).
PREVIOUS_ANSWER_KEY = "phase7_step_previous_answer"
PREVIOUS_ANSWER_SELECTOR = "show-v1"
PREVIOUS_ANSWER_LABEL = "previous_answer"
PREVIOUS_ANSWER_NOTE = (
    " Your previous answer is in the previous_answer block. Copy every value named "
    "above from it unchanged, and change only what the rejected rule needs."
)


def previous_answer_selected(metadata: Mapping[str, JsonValue]) -> bool:
    """Whether a whole-answer named retry shows attempt 1's answer; any value other
    than ``show-v1`` is refused."""
    selected = metadata.get(PREVIOUS_ANSWER_KEY)
    if selected is None:
        return False
    if selected == PREVIOUS_ANSWER_SELECTOR:
        return True
    raise StepRecoveryItemsRejected("unsupported previous-answer selector")


def step_recovery_note(metadata: Mapping[str, JsonValue]) -> StepRecoveryNote:
    """The rebuttal/judge attempt-2 selector; absent means the legacy generic bytes."""
    selected = metadata.get(STEP_RECOVERY_KEY, "generic-v1")
    if selected == "generic-v1":
        return "generic-v1"
    if selected == "named-rule-v1":
        return "named-rule-v1"
    if selected == "named-items-v1":  # ADR-084: named-rule-v1 plus the refused entries
        return "named-items-v1"
    if selected == "patch-items-v1":  # ADR-089: named-items-v1, but a list rule's retry
        return "patch-items-v1"  # asks only for the corrected lists
    if selected == "patch-fields-v1":  # ADR-098: patch-items-v1, and a schema fault in
        return "patch-fields-v1"  # top-level enum fields asks only for those fields
    raise ValueError("unsupported Phase 7 step recovery note")


def step_rejected_rule(error: BaseException, *, schema: bool) -> str:
    """Attempt 1's rule: an exact constant, else one of the two fixed phrases.

    A schema rejection is read from the pydantic error that caused it; a packet
    check rejection is named only when it is exactly a plain ``ValueError`` whose
    text is a ``PHASE7_MESSAGES`` constant.
    """
    cause = error.__cause__ if schema else None
    if isinstance(cause, ValidationError):
        inner = native_value_error(cause)
        if type(inner) is ValueError and str(inner) in PHASE7_MESSAGES:
            return str(inner)
        shared = shared_value_error(cause)
        return shared if shared is not None else SCHEMA_RULE
    if schema:
        return SCHEMA_RULE
    if type(error) is ValueError and str(error) in PHASE7_MESSAGES:
        return str(error)
    return UNNAMED_RULE


# ADR-091 (review fixes 19 Dec): a rebuttal's argument IDs also appear in its research
# gaps' links, and the gap-links rule refuses a retry that corrects only argument_ids.
# The rebuttal note for the link rule therefore names both places. Fixed text only.
# Only a rebuttal configuration of method p7-rebuttal-v6 or later carries it: answers recorded
# under earlier methods keep the note they were sent, so their stored hashes verify.
REBUTTAL_LINKS_NOTE_VERSIONS = frozenset({"p7-rebuttal-v6", "p7-rebuttal-v7"})
REBUTTAL_LINKS_RULE = "Rebuttal links differ from validated dispute arguments"
REBUTTAL_LINKS_NOTE = (
    " Correct each wrong argument ID in both places it appears: argument_ids and every "
    "research_gaps[].linked_argument_ids. Use only argument IDs that "
    "selected_dispute_arguments lists for a dispute named in dispute_ids."
)


def named_step_note(keep: str, rule: str, *, prompt_version: str | None = None) -> str:
    """The text appended after ``RECOVERY_INSTRUCTION`` on a named attempt 2."""
    if rule not in ALLOWED_RULES:
        raise ValueError("step named recovery rule is not an allowed constant")
    where = (
        REBUTTAL_LINKS_NOTE
        if keep == REBUTTAL_KEEP
        and rule == REBUTTAL_LINKS_RULE
        and prompt_version in REBUTTAL_LINKS_NOTE_VERSIONS
        else ""
    )
    return (
        "\nRejected rule: "
        + rule
        + ". A retry may not add, remove or change any finding."
        + keep
        + where
    )


def rule_of_items(items: Sequence[StepRecoveryItemV1]) -> str:
    """The one list rule stored items answer; items of two rules are refused."""
    rules: set[str] = set()
    for item in items:
        if item.reason == "NOT_ALLOWED":
            rules.add(next(r for r, f in CITATION_RULES.items() if f == item.field))
        elif item.reason == "NOT_HELD":
            rules.add(BASIS_RULE)
        elif item.field in GROUP_FIELDS:
            rules.add(ARGUMENT_RULE)
        elif item.field in CITATION_FIELDS:
            rules.add(UNIQUE_CITATIONS_RULE)
        else:
            rules.add(UNIQUE_LINKS_RULE)
    if len(rules) != 1:
        raise StepRecoveryItemsRejected("Step recovery items answer more than one rule")
    if sum(item.reason == "NOT_ALLOWED" for item in items) > 1:
        raise StepRecoveryItemsRejected("Step recovery items name one refused citation list")
    return rules.pop()


def _previous_answer_notes(metadata: Mapping[str, JsonValue]) -> tuple[str, ...]:
    """The previous-answer note a named whole retry may carry: none unless selected;
    when selected, the note, or none when attempt 1 had no readable answer to show."""
    return (PREVIOUS_ANSWER_NOTE, "") if previous_answer_selected(metadata) else ("",)


def approved_invocation_texts(
    instruction: str,
    semantic_kind: str,
    metadata: Mapping[str, JsonValue],
    items: Sequence[StepRecoveryItemV1] | None = None,
    *,
    prompt_version: str | None = None,
    fields: Sequence[str] | None = None,
) -> frozenset[str]:
    """Every system text a stored execution of this configuration may carry: the
    first instruction and the generic recovery; for a named rebuttal or judge
    configuration the first instruction and one named recovery per allowed rule
    instead (the generic recovery is then refused). Stored ``items`` (ADR-084, only
    under named-items-v1) admit instead exactly one named recovery: the one list rule
    the items answer, followed by the items' fixed text. Stored ``fields`` (ADR-098,
    only under patch-fields-v1) admit exactly the field patch request's text."""
    first = instruction + UNTRUSTED_CONTEXT_SUFFIX
    note = step_recovery_note(metadata)  # an unknown value is refused for every kind
    keep = NAMED_KINDS.get(semantic_kind)
    if fields is not None:
        if keep is None or note != FIELDS_NOTE or items is not None:
            raise StepRecoveryItemsRejected(
                "Step recovery fields need a patch-fields configuration"
            )
        return frozenset(
            {field_patch_instruction(instruction, semantic_kind, fields) + UNTRUSTED_CONTEXT_SUFFIX}
        )
    if items is not None:
        if keep is None or note not in (ITEMS_NOTE, *PATCH_NOTES):
            raise StepRecoveryItemsRejected("Step recovery items need a named-items configuration")
        rule = rule_of_items(items)
        if rule not in ITEM_RULES[semantic_kind]:
            raise StepRecoveryItemsRejected("Step recovery items answer another task's rule")
        if note in PATCH_NOTES:  # ADR-089: the patch request's text only
            return frozenset(
                {patch_instruction(instruction, rule, items) + UNTRUSTED_CONTEXT_SUFFIX}
            )
        suffix = items_note(items) + UNTRUSTED_CONTEXT_SUFFIX
        return frozenset(
            "".join(
                (
                    instruction,
                    RECOVERY_INSTRUCTION,
                    named_step_note(keep, rule, prompt_version=prompt_version),
                    shown,
                    suffix,
                )
            )
            for shown in _previous_answer_notes(metadata)
        )
    trail = UNTRUSTED_CONTEXT_SUFFIX
    if keep is None or note == "generic-v1":
        return frozenset({first, instruction + RECOVERY_INSTRUCTION + trail})
    return frozenset(
        {first}
        | {
            "".join(
                (
                    instruction,
                    RECOVERY_INSTRUCTION,
                    named_step_note(keep, rule, prompt_version=prompt_version),
                    shown,
                    UNTRUSTED_CONTEXT_SUFFIX,
                )
            )
            for rule in ALLOWED_RULES
            for shown in _previous_answer_notes(metadata)
        }
    )


# --- ADR-084: named entries for ID-list rules (selector value named-items-v1) ---

ITEMS_NOTE = "named-items-v1"
CITATION_RULES: Mapping[str, str] = {
    "Role comparison ID is absent from the packet target": "comparison_ids",
    "Role source ID is absent from its packet comparison": "source_ids",
    "Role source version ID is absent from its packet comparison": "source_version_ids",
    "Role passage ID is absent from its packet comparison": "passage_ids",
    "Role graph relation ID is absent from authorized packet relations": "graph_relation_ids",
}
UNIQUE_CITATIONS_RULE = "Role citation IDs must be unique"
UNIQUE_LINKS_RULE = "Rebuttal links must be unique"
BASIS_RULE = "Judge proposal cites Phase 6 ID absent from target packet"
ARGUMENT_RULE = "Judge proposal cites an absent or contradictory argument"
ITEM_RULES: Mapping[str, frozenset[str]] = {
    "REBUTTAL": frozenset({*CITATION_RULES, UNIQUE_CITATIONS_RULE, UNIQUE_LINKS_RULE}),
    "JUDGE_RUN": frozenset({BASIS_RULE, ARGUMENT_RULE}),
}
# The order roles._validate_citations checks the lists for repeats.
_CITATION_ORDER = (
    "comparison_ids",
    "graph_relation_ids",
    "source_ids",
    "source_version_ids",
    "passage_ids",
)
_GROUPS = ("accepted_challenge_ids", "rejected_challenge_ids", "uncertain_challenge_ids")
_NOUNS = {
    "comparison_ids": "comparison IDs",
    "source_ids": "source IDs",
    "source_version_ids": "source version IDs",
    "passage_ids": "passage IDs",
    "graph_relation_ids": "graph relation IDs",
}


def _ids(ids: Sequence[str]) -> str:
    return ", ".join(ids) if ids else "none"


def items_note(items: Sequence[StepRecoveryItemV1]) -> str:
    """ADR-084 fixed text: each refused entry set by field and position, the packet IDs
    among them, and, where the guard lets the list change freely, the allowed set."""
    lines = ["\nRejected entries (fix exactly these lists):"]
    for item in items:
        positions = ", ".join(str(p) for p in item.positions)
        line = f"- {item.field} entries at positions {positions}"
        named = f" (packet IDs among them: {_ids(item.named_ids)})" if item.named_ids else ""
        if item.reason == "NOT_ALLOWED":
            allowed = _ids(item.allowed_ids or ())
            if item.field == "comparison_ids":
                line += f" are not this target's comparisons{named}; this target allows only "
                line += f"these comparison IDs: {allowed}."
            else:
                line += f" are not allowed by the cited comparisons{named}; comparisons "
                line += f"{_ids(item.comparison_ids)} allow only these {_NOUNS[item.field]}: "
                line += f"{allowed}."
        elif item.reason == "REPEATED":
            line += " repeat an earlier entry; remove the repeats."
        elif item.reason == "NOT_HELD":
            line += f" are not Phase 6 IDs of this target's packet{named}; remove exactly "
            line += "these entries."
        elif item.reason == "NOT_SUPPLIED":
            line += " are not supplied argument IDs; remove exactly these entries."
        else:
            line += " name an argument that is also listed in another group; list that "
            line += "argument only in uncertain_challenge_ids."
        lines.append(line)
    closing = "Change only the lists named above"
    if any(item.reason == "IN_TWO_GROUPS" for item in items):
        closing += " and uncertain_challenge_ids"
    if any(item.field == "comparison_ids" and item.reason == "NOT_ALLOWED" for item in items):
        closing += (
            ", and any source, source version, passage or graph relation list that must "
            "change to match the allowed comparisons"
        )
    lines.append(closing + ". Return every other field exactly as before.")
    return "\n".join(lines)


def _target_comparisons(
    packet: "AdjudicationCasePacket", target_id: str, *, judge: bool
) -> "dict[str, CommittedComparisonView]":
    return {
        str(item.comparison.classification.classification_id): item
        for item in packet.comparisons
        if (
            item.comparison.classification.mcu_id
            if judge
            else item.comparison.comparison.chain.edge.mcu_id
        )
        == target_id
    }


def allowed_citations(
    packet: "AdjudicationCasePacket", target_id: str, field: str, comparison_ids: Sequence[str]
) -> tuple[str, ...]:
    """The IDs a rebuttal citation field allows (mirror of roles._validate_citations;
    a test checks every field against it)."""
    comparisons = _target_comparisons(packet, target_id, judge=False)
    if field == "comparison_ids":
        return tuple(sorted(comparisons))
    selected = [comparisons[c] for c in comparison_ids if c in comparisons]
    if field == "source_ids":
        found = {str(i.comparison.comparison.chain.source.source_id) for i in selected}
    elif field == "source_version_ids":
        found = {
            str(i.comparison.comparison.chain.version.version_id)
            for i in selected
            if i.comparison.comparison.chain.version is not None
        }
    elif field == "passage_ids":
        found = {str(p.passage.passage_id) for i in selected for p in i.cited_passages}
    else:
        found = {
            str(r.edge.edge_id)
            for r in packet.authorized_relations
            if str(r.classification_id) in comparison_ids
            and any(
                r.verified_edge_id == i.comparison.comparison.chain.edge.edge_id for i in selected
            )
        }
    return tuple(sorted(found))


def packet_ids(packet: "AdjudicationCasePacket") -> frozenset[str]:
    """Every app-generated ID the packet carries that a list entry may name."""
    found: set[str] = set()
    for item in packet.comparisons:
        chain = item.comparison.comparison.chain
        found.add(str(item.comparison.classification.classification_id))
        found.add(str(chain.source.source_id))
        if chain.version is not None:
            found.add(str(chain.version.version_id))
        found.update(str(p.passage.passage_id) for p in item.cited_passages)
    found.update(str(r.edge.edge_id) for r in packet.authorized_relations)
    return frozenset(found)


def _texts(data: Mapping[str, Any], field: str) -> list[str]:
    value: object = data.get(field, [])
    if not isinstance(value, list):
        raise _Unreadable()
    entries = cast(list[object], value)
    if not all(isinstance(entry, str) for entry in entries):
        raise _Unreadable()
    return cast(list[str], entries)


class _Unreadable(Exception):
    pass


def _repeats(values: Sequence[str]) -> tuple[int, ...]:
    seen: set[str] = set()
    found: list[int] = []
    for position, value in enumerate(values):
        if value in seen:
            found.append(position)
        seen.add(value)
    return tuple(found)


def rebuttal_items(
    rule: str, data: Any, packet: "AdjudicationCasePacket", target_id: str
) -> tuple[StepRecoveryItemV1, ...] | None:
    """The entries a rebuttal's attempt 1 broke under ``rule``; None when the rule is
    not a list rule or the answer cannot be read plainly (the ADR-083 note then
    stands alone)."""
    if not isinstance(data, Mapping):
        return None
    record = cast(Mapping[str, Any], data)
    if record.get("target_id") != target_id:
        return None  # citations are checked against the answer's own target
    held = packet_ids(packet)
    items: list[StepRecoveryItemV1] = []
    try:
        if rule in (UNIQUE_CITATIONS_RULE, UNIQUE_LINKS_RULE):
            fields = (
                _CITATION_ORDER
                if rule == UNIQUE_CITATIONS_RULE
                else ("dispute_ids", "argument_ids")
            )
            for field in fields:
                repeats = _repeats(_texts(record, field))
                if repeats:
                    items.append(
                        StepRecoveryItemV1(
                            field=cast(Any, field), reason="REPEATED", positions=repeats
                        )
                    )
        elif rule in CITATION_RULES:
            field = CITATION_RULES[rule]
            comparisons = (
                ()
                if field == "comparison_ids"
                else tuple(sorted(set(_texts(record, "comparison_ids"))))
            )
            if not set(comparisons) <= set(_target_comparisons(packet, target_id, judge=False)):
                return None  # only packet comparison IDs are ever printed
            allowed = allowed_citations(packet, target_id, field, comparisons)
            values = _texts(record, field)
            refused = tuple(p for p, v in enumerate(values) if v not in allowed)
            if refused:
                items.append(
                    StepRecoveryItemV1(
                        field=cast(Any, field),
                        reason="NOT_ALLOWED",
                        positions=refused,
                        named_ids=tuple(sorted({values[p] for p in refused} & held)),
                        comparison_ids=comparisons,
                        allowed_ids=allowed,
                    )
                )
        else:
            return None
    except (_Unreadable, ValueError):
        return None
    return tuple(items) or None


def judge_items(
    rule: str,
    data: Any,
    packet: "AdjudicationCasePacket",
    target_id: str,
    supplied: frozenset[str],
) -> tuple[StepRecoveryItemV1, ...] | None:
    """The entries a judge's attempt 1 broke under ``rule`` (argument IDs are named by
    position only: they are model-written text)."""
    if not isinstance(data, Mapping):
        return None
    record = cast(Mapping[str, Any], data)
    items: list[StepRecoveryItemV1] = []
    try:
        if rule == BASIS_RULE:
            basis = judge_basis(packet, target_id)
            values = _texts(record, "phase6_basis_ids")
            refused = tuple(p for p, v in enumerate(values) if v not in basis)
            if refused:
                items.append(
                    StepRecoveryItemV1(
                        field="phase6_basis_ids",
                        reason="NOT_HELD",
                        positions=refused,
                        named_ids=tuple(sorted({values[p] for p in refused} & packet_ids(packet))),
                    )
                )
        elif rule == ARGUMENT_RULE:
            groups = {group: _texts(record, group) for group in _GROUPS}
            listed: dict[str, set[str]] = {}
            for group, values in groups.items():
                for value in values:
                    if value in supplied:
                        listed.setdefault(value, set()).add(group)
            for group, values in groups.items():
                repeats = set(_repeats(values))
                absent = tuple(p for p, v in enumerate(values) if v not in supplied)
                twice = tuple(
                    p
                    for p, v in enumerate(values)
                    if v in supplied
                    and len(listed[v]) > 1
                    and group != "uncertain_challenge_ids"
                    and p not in repeats
                )
                kept_repeats = tuple(sorted(p for p in repeats if values[p] in supplied))
                for reason, positions in (
                    ("NOT_SUPPLIED", absent),
                    ("REPEATED", kept_repeats),
                    ("IN_TWO_GROUPS", twice),
                ):
                    if positions:
                        items.append(
                            StepRecoveryItemV1(
                                field=cast(Any, group),
                                reason=cast(Any, reason),
                                positions=positions,
                            )
                        )
        else:
            return None
    except (_Unreadable, ValueError):
        return None
    return tuple(items) or None


def judge_basis(packet: "AdjudicationCasePacket", target_id: str) -> frozenset[str]:
    """The Phase 6 IDs a judge finding may cite (``reask_guard.judge_basis_ids``, the
    one definition ``validate_judge_finding`` reads)."""
    from novelty_harness.adjudication.reask_guard import judge_basis_ids

    return judge_basis_ids(packet, target_id)


def check_step_items(
    kind: str,
    items: Sequence[StepRecoveryItemV1],
    packet: "AdjudicationCasePacket",
    target_id: str,
) -> None:
    """Store check of persisted items against the packet: the fields fit the kind,
    every named ID is a packet ID that the field refuses, and every allowed set is
    exactly what the validator computes."""
    if not items:
        raise StepRecoveryItemsRejected("Stored step recovery items are empty")
    fields: frozenset[str] = frozenset()
    if kind == "REBUTTAL":
        fields = CITATION_FIELDS | {"dispute_ids", "argument_ids"}
    elif kind == "JUDGE_RUN":
        fields = GROUP_FIELDS | {"phase6_basis_ids"}
    keys = [(item.field, item.reason) for item in items]
    if len(set(keys)) != len(keys):
        raise StepRecoveryItemsRejected("Stored step recovery items repeat a list")
    held = packet_ids(packet)
    for item in items:
        if item.field not in fields:
            raise StepRecoveryItemsRejected("Stored step recovery item field differs")
        if not set(item.named_ids) <= held:
            raise StepRecoveryItemsRejected("Stored step recovery item names a foreign ID")
        if item.reason == "NOT_ALLOWED":
            comparisons = _target_comparisons(packet, target_id, judge=False)
            if not set(item.comparison_ids) <= set(comparisons):
                raise StepRecoveryItemsRejected("Stored step recovery comparisons differ")
            expected = allowed_citations(packet, target_id, item.field, item.comparison_ids)
            if item.allowed_ids != expected:
                raise StepRecoveryItemsRejected("Stored step recovery allowed set differs")
        if item.reason == "NOT_HELD" and set(item.named_ids) & judge_basis(packet, target_id):
            raise StepRecoveryItemsRejected("Stored step recovery item names a held ID")


# --- ADR-089: patch-style list retry (selector value patch-items-v1) ---

PATCH_NOTE = "patch-items-v1"
# Where a patch retry's note starts (also the batch patch's, ADR-087): the re-ask journal
# marker for retries that carry no RECOVERY_INSTRUCTION.
REJECTED_RULE_MARKER = "\nRejected rule: "
STEP_PATCH_HEAD = (
    "\nYour previous answer was rejected only for the lists named below. The application "
    "keeps that answer and changes nothing else in it, so do not follow the output format "
    "above and do not return the answer again. Return only the corrected lists; each list "
    "as you wrote it is in the rejected_lists context block."
)


def patch_fields(items: Sequence[StepRecoveryItemV1]) -> tuple[str, ...]:
    """The top-level lists a patch must return: every named list, plus
    uncertain_challenge_ids when an argument must move there, plus every citation list
    when the comparison list itself is refused (the others are allowed by it)."""
    fields = {item.field for item in items}
    if any(item.reason == "IN_TWO_GROUPS" for item in items):
        fields.add("uncertain_challenge_ids")
    if any(item.field == "comparison_ids" and item.reason == "NOT_ALLOWED" for item in items):
        fields |= CITATION_FIELDS
    order = (*_CITATION_ORDER, "dispute_ids", "argument_ids", "phase6_basis_ids", *_GROUPS)
    return tuple(field for field in order if field in fields)


def patch_instruction(instruction: str, rule: str, items: Sequence[StepRecoveryItemV1]) -> str:
    """The exact attempt-2 instruction of a patch-items-v1 retry: none of the whole-answer
    recovery text; the rule, the named entries (ADR-084 lines) and the lists to return."""
    if rule not in ALLOWED_RULES or rule != rule_of_items(items):
        raise StepRecoveryItemsRejected("Step list patch rule differs from its items")
    lines = items_note(items).split("\n")[:-1]  # the ADR-084 lines, without its closing
    fields = patch_fields(items)
    tail = (
        "Return one object whose lists entry has one element for each of these lists, "
        "with its field name and the full corrected list: "
        + ", ".join(fields)
        + ". Give the lists elements in exactly that order. Positions count from 0 in "
        "each list as shown in the rejected_lists block. In each corrected list keep the "
        "entries you do not change in their original order. An empty list is valid. The "
        "application puts each list in place of that list in your previous answer and "
        "changes nothing else."
    )
    return (
        instruction
        + REJECTED_RULE_MARKER
        + rule
        + "."
        + STEP_PATCH_HEAD
        + "\n".join(lines)
        + "\n"
        + tail
    )


def rejected_lists_block(items: Sequence[StepRecoveryItemV1], first_answer: Any) -> ContextBlock:
    """The lists a patch must return, exactly as attempt 1 wrote them (untrusted)."""
    if not isinstance(first_answer, Mapping):
        raise StepPatchMismatch("the first answer cannot be read")
    record = cast(Mapping[str, Any], first_answer)
    shown: dict[str, Any] = {}
    for field in patch_fields(items):
        try:
            shown[field] = _texts(record, field)
        except _Unreadable as error:
            raise StepPatchMismatch("the first answer lacks a named list") from error
    return ContextBlock(label="rejected_lists", text=canonical_json(cast(Any, shown)))


class StepPatchMismatch(ValueError):
    """ADR-089: a patch that cannot be applied (its lists are not exactly the lists
    asked for, or the first answer lacks one). A rejection of the patch, never a Phase 7
    rule message."""


def check_step_patch(items: Sequence[StepRecoveryItemV1], patch: StepListPatchV1) -> None:
    if tuple(entry.field for entry in patch.lists) != patch_fields(items):
        raise StepPatchMismatch("the patch lists are not exactly the lists asked for")


def apply_step_patch(
    items: Sequence[StepRecoveryItemV1], first_answer: Any, patch: StepListPatchV1
) -> dict[str, Any]:
    """Attempt 1's answer with each asked-for top-level list replaced by the patch's.
    Mechanical only: the result is then judged by the unchanged schema, validators and
    retry guard."""
    check_step_patch(items, patch)
    rejected_lists_block(items, first_answer)  # every asked-for list exists and is readable
    merged = copy.deepcopy(dict(cast(Mapping[str, Any], first_answer)))
    for entry in patch.lists:
        merged[entry.field] = list(entry.ids)
    return merged


# --- ADR-098: field-level patch retry for schema faults (selector patch-fields-v1) ---

FIELDS_NOTE = "patch-fields-v1"
# The selector values under which a list rule's retry is a list patch (ADR-089).
PATCH_NOTES = frozenset({PATCH_NOTE, FIELDS_NOTE})
# More faulty fields than this keep the whole-answer retry.
MAX_PATCH_FIELDS = 3
STEP_FIELD_PATCH_HEAD = (
    "\nYour previous answer was rejected only because the fields named below hold a value "
    "that the output schema does not allow. The application keeps that answer and changes "
    "nothing else in it, so do not follow the output format above and do not return the "
    "answer again. Return only the named fields; the value you gave for each is in the "
    "rejected_fields context block."
)
STEP_FIELD_PATCH_TAIL = (
    "Return one object whose fields entry has one element for each named field, in exactly "
    "the order named, with its field name and one of its allowed values. Use null only "
    "where null is an allowed value. The application puts each value in place of that "
    "field in your previous answer and changes nothing else."
)


def field_patch_model(kind: str) -> type[BaseModel]:
    """The output model whose fields a field patch of this semantic kind corrects."""
    from novelty_harness.adjudication.judge import JudgeFinding
    from novelty_harness.adjudication.roles import RebuttalCase

    models: dict[str, type[BaseModel]] = {"REBUTTAL": RebuttalCase, "JUDGE_RUN": JudgeFinding}
    if kind not in models:
        raise StepPatchMismatch("this kind has no field patch")
    return models[kind]


def field_choices(model: type[BaseModel]) -> dict[str, tuple[JsonValue, ...]]:
    """Each top-level enum field of ``model`` and its allowed values, read verbatim from
    the model's JSON schema in schema order (null last, when the field may be null)."""
    found: dict[str, tuple[JsonValue, ...]] = {}
    properties = cast(dict[str, Any], model.model_json_schema()["properties"])
    for name, schema in properties.items():
        options = cast(list[dict[str, Any]], schema.get("anyOf", [schema]))
        enums = [o["enum"] for o in options if "enum" in o]
        nullable = any(o.get("type") == "null" for o in options)
        if len(enums) == 1 and len(options) == 1 + nullable:
            found[name] = (*cast(list[JsonValue], enums[0]), *((None,) if nullable else ()))
    return found


def _allowed(value: object, choices: Sequence[JsonValue]) -> bool:
    # Exact JSON equality: a JSON true is never the number 1.
    return any(type(value) is type(c) and value == c for c in choices)


def field_faults(model: type[BaseModel], data: Any) -> tuple[str, ...] | None:
    """The top-level fields whose values alone made ``data`` fail ``model`` (read as the
    runner reads an answer: strict, from JSON), in schema order. None when the answer
    validates, when any fault is elsewhere (another field, a nested item, a missing or
    extra field, a whole-answer check), or when more than MAX_PATCH_FIELDS fields fail."""
    if not isinstance(data, Mapping):
        return None
    record = cast(Mapping[str, Any], data)
    try:
        model.model_validate_json(canonical_json(cast(Any, dict(record))), strict=True)
    except ValidationError as error:
        faults = error.errors()
    else:
        return None
    choices = field_choices(model)
    named: set[str] = set()
    for fault in faults:
        location = fault["loc"]
        if not location or location[0] not in choices:
            return None
        named.add(str(location[0]))
    if not named or len(named) > MAX_PATCH_FIELDS:
        return None
    if any(f not in record or _allowed(record[f], choices[f]) for f in named):
        return None
    return tuple(f for f in choices if f in named)


def _value_text(value: JsonValue) -> str:
    return canonical_json(value)


def field_patch_instruction(instruction: str, kind: str, fields: Sequence[str]) -> str:
    """The exact attempt-2 instruction of a patch-fields-v1 retry: fixed text, the named
    fields and each field's allowed values from the output model's schema. The refused
    values are model text: they are shown only in the untrusted rejected_fields block."""
    choices = field_choices(field_patch_model(kind))
    if (
        not fields
        or len(fields) > MAX_PATCH_FIELDS
        or tuple(fields) != tuple(f for f in choices if f in fields)
    ):
        raise StepPatchMismatch("the named fields are not enum fields in schema order")
    lines = [
        f"- {field}: allowed values are " + ", ".join(_value_text(v) for v in choices[field]) + "."
        for field in fields
    ]
    return (
        instruction
        + REJECTED_RULE_MARKER
        + SCHEMA_RULE
        + "."
        + STEP_FIELD_PATCH_HEAD
        + "\nRejected fields:\n"
        + "\n".join(lines)
        + "\n"
        + STEP_FIELD_PATCH_TAIL
        + " Named fields: "
        + ", ".join(fields)
        + "."
    )


def rejected_fields_block(fields: Sequence[str], first_answer: Any) -> ContextBlock:
    """The named fields exactly as attempt 1 wrote them (untrusted)."""
    if not isinstance(first_answer, Mapping):
        raise StepPatchMismatch("the first answer cannot be read")
    record = cast(Mapping[str, Any], first_answer)
    if not all(field in record for field in fields):
        raise StepPatchMismatch("the first answer lacks a named field")
    return ContextBlock(
        label="rejected_fields",
        text=canonical_json(cast(Any, {field: record[field] for field in fields})),
    )


def check_field_patch(fields: Sequence[str], patch: StepFieldPatchV1) -> None:
    if tuple(entry.field for entry in patch.fields) != tuple(fields):
        raise StepPatchMismatch("the patch fields are not exactly the fields asked for")


def apply_field_patch(
    fields: Sequence[str], first_answer: Any, patch: StepFieldPatchV1
) -> dict[str, Any]:
    """Attempt 1's answer with each named top-level field set to the patch's value.
    Mechanical only: the result is then judged by the unchanged schema, validators and
    retry guard (with the field correction rule of ``reask_guard.keep_field_correction``)."""
    check_field_patch(fields, patch)
    rejected_fields_block(fields, first_answer)  # every named field exists
    merged = copy.deepcopy(dict(cast(Mapping[str, Any], first_answer)))
    for entry in patch.fields:
        merged[entry.field] = entry.value
    return merged
