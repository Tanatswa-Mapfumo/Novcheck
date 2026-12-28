from typing import Literal

from pydantic import ConfigDict

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.enums import SufficiencyState
from novelty_harness.domain.idea import CanonicalIdeaRepresentation, NonBlankText
from novelty_harness.domain.ids import MCUId
from novelty_harness.domain.mcu import MCU, MCUCombination
from novelty_harness.mcu.alignment import (
    LINK_DIFFERENCE_PREFIX,
    DecompositionAlignment,
    normalized,
    quotes_overlap,
)
from novelty_harness.mcu.critic import (
    CandidateResolution,
    ReconciliationProposal,
    StructuralTestResult,
    criticize_structure,
)
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.prompts import CRITIC_VERSION
from novelty_harness.runtime.semantic.structured import SemanticRunner

# ADR-116: the fixed opening of a combination-links disagreement, counted by the
# finish check.
COMBINATION_DISAGREEMENT = "combination directed interpretations disagree: "


def links_differ_text(left_id: str, right_id: str, moved: list[str] | tuple[str, ...]) -> str:
    """ADR-129: the item of a settled pair whose differing links no combination holds."""
    return f"{left_id}/{right_id}: links differ; " + "; ".join(moved)


class ReconciliationResult(ContractModel):
    model_config = ConfigDict(frozen=True)
    mcus: tuple[MCU, ...]
    combinations: tuple[MCUCombination, ...]
    alignment: DecompositionAlignment
    structural_tests: tuple[StructuralTestResult, ...]
    unresolved_disagreements: tuple[NonBlankText, ...]
    decomposition_stability: Literal["STABLE", "MINOR_DISAGREEMENT", "MATERIAL_DISAGREEMENT"]
    assessment_ceiling: SufficiencyState
    affected_mcu_ids: tuple[MCUId, ...] = ()
    resolutions: tuple[CandidateResolution, ...] = ()
    prompt_version: NonBlankText = CRITIC_VERSION


async def reconcile_decompositions(
    idea: CanonicalIdeaRepresentation,
    left: MCUDecomposition,
    right: MCUDecomposition,
    alignment: DecompositionAlignment,
    *,
    runner: SemanticRunner,
) -> ReconciliationResult:
    proposal = await criticize_structure(idea, left, right, alignment, runner=runner)
    return derive_reconciliation_result(left, right, alignment, proposal)


def derive_reconciliation_result(
    left: MCUDecomposition,
    right: MCUDecomposition,
    alignment: DecompositionAlignment,
    proposal: ReconciliationProposal,
    *,
    combination_links_rule5: bool = False,
) -> ReconciliationResult:
    """Derive conservative ceilings from a separately native-validated proposal.

    With ``combination_links_rule5`` (ADR-129, research Rule 5): two readings' links on
    the same members agree when they join the same members in the same direction,
    whatever the relation's wording, and the two combinations' quotes overlap; a
    reading with no links on those members never disagrees."""
    unresolved = list(proposal.unresolved_disagreements)
    affected: set[str] = set()
    outputs = {c.mcu.mcu_id for c in proposal.candidates}
    resolutions = {(r.strategy, r.input_mcu_id): r.output_mcu_ids for r in proposal.resolutions}
    non_equivalent = [p for p in alignment.pairs if p.relation != "EQUIVALENT"]
    for pair in non_equivalent:
        # Explicit structural repairs may resolve granularity, never opposing directed meanings.
        if pair.relation in ("DISTINCT", "UNRESOLVED"):
            unresolved.append(
                f"{pair.left_mcu_id}/{pair.right_mcu_id}: {pair.relation}; "
                + "; ".join(pair.relationship_differences)
            )
            affected.update(resolutions[(left.strategy, pair.left_mcu_id)])
            affected.update(resolutions[(right.strategy, pair.right_mcu_id)])

    def combination_graphs(
        decomposition: MCUDecomposition,
    ) -> dict[frozenset[str], set[frozenset[tuple[str, str, str]]]]:
        groups: dict[frozenset[str], set[frozenset[tuple[str, str, str]]]] = {}
        for candidate in decomposition.combinations:
            combination = candidate.combination
            members = frozenset(
                target
                for member in combination.member_ids
                for target in resolutions[(decomposition.strategy, member)]
            )
            links = frozenset(
                (subject, normalized(r.relation), obj)
                for r in combination.relationships
                for subject in resolutions[(decomposition.strategy, r.subject)]
                for obj in resolutions[(decomposition.strategy, r.object)]
            )
            groups.setdefault(members, set()).add(links)
        return groups

    def rule5_links(
        decomposition: MCUDecomposition,
    ) -> dict[frozenset[str], list[tuple[frozenset[tuple[str, str]], tuple[str, ...]]]]:
        groups: dict[frozenset[str], list[tuple[frozenset[tuple[str, str]], tuple[str, ...]]]]
        groups = {}
        for candidate in decomposition.combinations:
            combination = candidate.combination
            members = frozenset(
                target
                for member in combination.member_ids
                for target in resolutions[(decomposition.strategy, member)]
            )
            links = frozenset(
                (subject, obj)
                for r in combination.relationships
                for subject in resolutions[(decomposition.strategy, r.subject)]
                for obj in resolutions[(decomposition.strategy, r.object)]
            )
            if links:  # a reading with no links on these members never disagrees
                groups.setdefault(members, []).append((links, candidate.source_support))
        return groups

    def rule5_agree(
        ours: list[tuple[frozenset[tuple[str, str]], tuple[str, ...]]],
        theirs: list[tuple[frozenset[tuple[str, str]], tuple[str, ...]]],
    ) -> bool:
        return {links for links, _ in ours} == {links for links, _ in theirs} and any(
            quotes_overlap(qa, qb) for _, qa in ours for _, qb in theirs
        )

    if combination_links_rule5:
        left_links, right_links = rule5_links(left), rule5_links(right)
        for members in sorted(left_links.keys() & right_links.keys(), key=sorted):
            if not rule5_agree(left_links[members], right_links[members]):
                unresolved.append(COMBINATION_DISAGREEMENT + ", ".join(sorted(members)))
                affected.update(members)
    else:
        left_combinations, right_combinations = combination_graphs(left), combination_graphs(right)
        for members in left_combinations.keys() & right_combinations.keys():
            if left_combinations[members] != right_combinations[members]:
                unresolved.append(COMBINATION_DISAGREEMENT + ", ".join(sorted(members)))
                affected.update(members)
    for pair in alignment.pairs:
        # ADR-129 (link-differences-to-combination-v1): a settled pair whose links
        # differ is one part; the difference is an item on every combination holding
        # it. With no such combination it stays an item on the pair's parts, as the
        # DISTINCT pair it replaces was (LINKS_DIFFER_TEXT, traced like a pair).
        moved = [n for n in pair.relationship_differences if n.startswith(LINK_DIFFERENCE_PREFIX)]
        if not moved:
            continue
        outputs_of_pair = {
            *resolutions[(left.strategy, pair.left_mcu_id)],
            *resolutions[(right.strategy, pair.right_mcu_id)],
        }
        holding = [
            c.combination
            for c in proposal.combinations
            if outputs_of_pair & set(c.combination.member_ids)
        ]
        for combination in holding:
            unresolved.append(COMBINATION_DISAGREEMENT + ", ".join(sorted(combination.member_ids)))
            affected.update(combination.member_ids)
        if not holding:
            unresolved.append(links_differ_text(pair.left_mcu_id, pair.right_mcu_id, moved))
            affected.update(outputs_of_pair)
    for test in proposal.structural_tests:
        if test.passed is not True:
            unresolved.append(f"{test.test_name}: {test.explanation}")
            affected.update(test.mcu_ids or outputs)
    for unknown in (*left.global_unknowns, *right.global_unknowns):
        unresolved.append(unknown)
        affected.update(outputs)
    for c in (*left.candidates, *right.candidates):
        if c.unresolved_questions:
            unresolved.extend(c.unresolved_questions)
            affected.update(outputs)
    if unresolved:
        affected.update(outputs if not affected else ())
    stability: Literal["STABLE", "MINOR_DISAGREEMENT", "MATERIAL_DISAGREEMENT"] = (
        "MATERIAL_DISAGREEMENT"
        if unresolved
        else "MINOR_DISAGREEMENT"
        if non_equivalent or alignment.unmatched_left or alignment.unmatched_right
        else "STABLE"
    )
    return ReconciliationResult(
        mcus=tuple(c.mcu for c in proposal.candidates),
        combinations=tuple(c.combination for c in proposal.combinations),
        alignment=alignment,
        structural_tests=proposal.structural_tests,
        unresolved_disagreements=tuple(dict.fromkeys(unresolved)),
        decomposition_stability=stability,
        assessment_ceiling=SufficiencyState.EXPLORATORY
        if unresolved
        else SufficiencyState.HIGH_RESOLUTION,
        affected_mcu_ids=tuple(sorted(affected)),
        resolutions=proposal.resolutions,
    )
