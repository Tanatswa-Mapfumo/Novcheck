"""Structured contribution localization without editing the claim or evidence."""

import re
from typing import TYPE_CHECKING, Literal

from novelty_harness.adjudication.models import TargetRef, TargetScoped

if TYPE_CHECKING:
    from novelty_harness.adjudication.judge import JudgeFinding
    from novelty_harness.adjudication.packet import AdjudicationCasePacket


class CounterfactualLocalization(TargetScoped):
    contract_kind: Literal["phase7-counterfactual-localization-v2"] = (
        "phase7-counterfactual-localization-v2"
    )
    localization_id: str
    nearest_comparison_id: str | None
    removed_element: str
    remaining_differences: tuple[str, ...] = ()
    substantial_equivalence_after_removal: bool | None = None
    reason: str
    limiting_factors: tuple[str, ...] = ()


GATE_D_JUDGE_STATES = frozenset({"SUBSTANTIVE", "NON_SUBSTANTIVE"})


def counterfactual_can_set_gate_d(
    proposed_gate_d: str | None,
    phase6_basis_ids: tuple[str, ...],
    localization: CounterfactualLocalization | None,
) -> bool:
    """The judge-side condition under which gates.evaluate_gate_d takes the judge's Gate D
    from this counterfactual: a Gate D proposal, equivalence after removal, a nearest
    comparison the judge cited, and no remaining difference (ADR-107 shares it)."""
    return (
        localization is not None
        and proposed_gate_d in GATE_D_JUDGE_STATES
        and localization.substantial_equivalence_after_removal is True
        and localization.nearest_comparison_id is not None
        and not localization.remaining_differences
        and localization.nearest_comparison_id in phase6_basis_ids
    )


def validate_counterfactual(
    packet: "AdjudicationCasePacket", target: TargetRef, proposal: CounterfactualLocalization
) -> CounterfactualLocalization:
    """Require an exact target and a comparison-localized claimed difference."""

    proposal = CounterfactualLocalization.model_validate_json(proposal.model_dump_json())
    if (
        proposal.assessment_id,
        proposal.assessment_context_id,
        proposal.phase6_snapshot_id,
        proposal.target_id,
    ) != (
        packet.assessment_id,
        packet.assessment_context_id,
        packet.phase6_snapshot_id,
        target.id,
    ):
        raise ValueError("Counterfactual scope differs from case packet")
    profile = next(
        (
            item
            for item in packet.target_profiles
            if item.target_id == target.id and item.target_kind == target.kind
        ),
        None,
    )
    if profile is None:
        raise ValueError("Counterfactual target is absent from packet")
    comparisons = {
        str(item.comparison.classification.classification_id): item
        for item in packet.comparisons
        if item.comparison.classification.mcu_id == target.id
    }
    if proposal.nearest_comparison_id is None:
        if comparisons or proposal.substantial_equivalence_after_removal is not None:
            raise ValueError("Counterfactual equivalence needs a nearest Phase 6 comparison")
        return proposal
    nearest = comparisons.get(proposal.nearest_comparison_id)
    if nearest is None:
        raise ValueError("Counterfactual nearest comparison is absent from target packet")
    classification = nearest.comparison.classification
    packet_differences = {
        *classification.missing_elements,
        *classification.missing_relationships,
        *((classification.configuration_gap,) if classification.configuration_gap else ()),
    }
    if proposal.removed_element not in packet_differences:
        raise ValueError("Counterfactual removed element is not a localized Phase 6 difference")
    if set(proposal.remaining_differences) != packet_differences - {proposal.removed_element}:
        raise ValueError("Counterfactual must completely account for remaining Phase 6 differences")
    return proposal


def counterfactual_choices(
    packet: "AdjudicationCasePacket", target_id: str
) -> dict[str, tuple[str, ...]]:
    """Rubric v6: for each comparison of ``target_id``, exactly the strings
    ``validate_counterfactual`` accepts as ``removed_element`` (and, minus the one
    removed, requires as ``remaining_differences``), sorted and without repeats.

    Display only: the validator above is unchanged and keeps its own computation; a
    test checks that every listed choice, with all the others as remaining, passes it.
    """
    choices: dict[str, tuple[str, ...]] = {}
    for item in packet.comparisons:
        classification = item.comparison.classification
        if classification.mcu_id != target_id:
            continue
        differences = {
            *classification.missing_elements,
            *classification.missing_relationships,
            *((classification.configuration_gap,) if classification.configuration_gap else ()),
        }
        choices[str(classification.classification_id)] = tuple(sorted(differences))
    return dict(sorted(choices.items()))


# ADR-101 (rubric v7): the judge names its counterfactual by the number of a listed
# choice; the application writes the choice's text and the remaining differences, then
# the unchanged validator and retry guard read the result. Verbatim text stays valid.
COUNTERFACTUAL_CHOICE_PATTERN = re.compile(r"choice ([1-9][0-9]{0,3})")
COUNTERFACTUAL_CHOICE_UNLISTED = "Counterfactual choice number is not listed"


def resolve_counterfactual_choice[F: "JudgeFinding"](
    finding: F, packet: "AdjudicationCasePacket"
) -> F:
    """Rubric v7: replace ``removed_element`` "choice N" by entry N (1-based) of the
    nearest comparison's ``counterfactual_choices`` and set ``remaining_differences`` to
    every other entry. Anything else (null counterfactual, verbatim text, an unknown
    comparison) is returned unchanged for the validator to judge. Idempotent."""
    counterfactual = finding.counterfactual
    if counterfactual is None or counterfactual.nearest_comparison_id is None:
        return finding
    match = COUNTERFACTUAL_CHOICE_PATTERN.fullmatch(counterfactual.removed_element)
    if match is None:
        return finding
    choices = counterfactual_choices(packet, counterfactual.target_id).get(
        counterfactual.nearest_comparison_id
    )
    if choices is None or counterfactual.removed_element in choices:
        return finding
    number = int(match.group(1))
    if number > len(choices):
        raise ValueError("Counterfactual choice number is not listed")
    removed = choices[number - 1]
    return finding.model_copy(
        update={
            "counterfactual": counterfactual.model_copy(
                update={
                    "removed_element": removed,
                    "remaining_differences": tuple(c for c in choices if c != removed),
                }
            )
        }
    )
