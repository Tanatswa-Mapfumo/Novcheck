"""Typed categorical Phase 7 gate findings."""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Literal, cast

from pydantic import JsonValue

from novelty_harness.adjudication.combination_statement import stated_relation
from novelty_harness.adjudication.counterfactual import (
    CounterfactualLocalization,
    validate_counterfactual,
)
from novelty_harness.adjudication.disagreement_scope import (
    COMBINATION_EXISTENCE_ONLY_LIMIT,
    COMBINATION_STATED_LIMIT,
    COMBINATION_STATEMENT,
    DIRECT_MATCH_THIN,
    DIRECT_MATCH_THIN_LIMIT,
    ELEMENT_TEST,
    EXISTENCE_ONLY_LIMIT,
    EXISTENCE_ONLY_MECHANISM,
    G1_LIMIT,
    G2_LIMIT,
    STATED_UNKNOWN_LIMIT,
    STATED_UNKNOWN_LIMITS,
    STATED_UNKNOWN_RULES,
    DisagreementScope,
    check_scope_binding,
    parts_overlapped_v2,
)
from novelty_harness.adjudication.element_test import (
    ELEMENT_BELOW_FLOOR_LIMIT,
    ELEMENT_EXISTS_LIMIT,
    ELEMENT_NOT_FOUND_LIMIT,
    ELEMENT_UNDECIDED_LIMIT,
    element_decision,
)
from novelty_harness.adjudication.models import TargetRef, TargetScoped
from novelty_harness.adjudication.needs import (
    GateDExternalEvidenceBasis,
    InputClarificationNeed,
    ResearchGapRequest,
)
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.roles import GateCState, GateDState
from novelty_harness.domain.enums import (
    EvidenceFamily,
    PrecedentState,
    ResearchDepth,
    SufficiencyState,
    SupportVerificationState,
)
from novelty_harness.domain.mcu import MCUGraph
from novelty_harness.domain.part_kinds import part_kind_name, part_kind_unknowns, part_named_in
from novelty_harness.evidence.graph.assessment_view import CommittedComparisonView
from novelty_harness.evidence.graph.models import GraphEdgeKind
from novelty_harness.mcu.part_scope import framing_fields, framing_path
from novelty_harness.research.adaptive.stopping import StopReason
from novelty_harness.research.coverage import CoverageState
from novelty_harness.research.models import FamilyApplicability
from novelty_harness.runtime.budgets.controller import BudgetController
from novelty_harness.runtime.tracing.hashing import canonical_hash

if TYPE_CHECKING:
    from novelty_harness.adjudication.judge import JudgeFinding
    from novelty_harness.domain.idea import CanonicalIdeaRepresentation
    from novelty_harness.evidence.mapping.dimensions import MCUComparisonProfile

GateBPermission = Literal[
    "CLAIM_SPECIFIC_NEGATIVE_SUPPORTED_BY_DECISIVE_EVIDENCE",
    "MEANINGFUL_BOUNDED_POSITIVE_COMPARISON",
    "STRONG_POSITIVE_COVERAGE",
]


# ADR-095: distinct (packet, target) inputs kept; a packet has at most a few dozen targets.
# Each entry holds its packet JSON as key (run 15: about 0.4 MB), so at most about 25 MB.
GATE_A_MEMO_SIZE = 64


class GateFinding(TargetScoped):
    gate_id: str
    basis_ids: tuple[str, ...] = ()
    accepted_judge_finding_ids: tuple[str, ...] = ()
    limiting_factors: tuple[str, ...] = ()
    unresolved_questions: tuple[str, ...] = ()
    method_version: str = "phase7-gates-v2"
    provenance: str | None = None


class GateAFinding(GateFinding):
    contract_kind: Literal["phase7-gate-a-finding-v1"] = "phase7-gate-a-finding-v1"
    state: Literal["ASSESSABLE", "LIMITED", "INSUFFICIENT"]
    missing_fields: tuple[str, ...] = ()


class GateBFinding(GateFinding):
    contract_kind: Literal["phase7-gate-b-finding-v1"] = "phase7-gate-b-finding-v1"
    permissions: tuple[GateBPermission, ...] = ()


class GateCFinding(GateFinding):
    contract_kind: Literal["phase7-gate-c-finding-v1"] = "phase7-gate-c-finding-v1"
    state: GateCState
    comparison_ids: tuple[str, ...] = ()
    graph_relation_ids: tuple[str, ...] = ()
    source_version_ids: tuple[str, ...] = ()
    passage_ids: tuple[str, ...] = ()
    residual_delta: str | None = None


class GateDFinding(GateFinding):
    contract_kind: Literal["phase7-gate-d-finding-v1"] = "phase7-gate-d-finding-v1"
    state: GateDState
    differentiator: str | None = None
    nearest_comparison_ids: tuple[str, ...] = ()
    counterfactual_id: str | None = None


def _unstated_part_kinds(
    cir: CanonicalIdeaRepresentation, profile: MCUComparisonProfile
) -> tuple[str, ...]:
    """ADR-071: the CIR's open part kinds whose part this target's own text names."""
    unknowns = part_kind_unknowns(cir)
    if not unknowns:
        return ()
    flows = (*profile.relationships, *profile.control_flow, *profile.combination_relationships)
    text = "\n".join(
        (
            profile.label,
            profile.statement,
            *(
                value
                for value in (
                    profile.purpose,
                    profile.object_or_target,
                    profile.mechanism,
                    profile.context,
                    profile.intended_effect,
                )
                if value is not None
            ),
            *profile.features,
            *(flow.describe() for flow in flows),
        )
    )
    return tuple(u for u in unknowns if part_named_in(part_kind_name(u) or "", text))


def evaluate_gate_a(
    packet: AdjudicationCasePacket,
    target: TargetRef,
    *,
    disagreement_scope: DisagreementScope | None = None,
) -> tuple[GateAFinding, tuple[InputClarificationNeed, ...]]:
    """Determine claim-input comparison permission without dispatching research.

    ADR-095: the answer depends only on the packet's and target's exact JSON, so it is
    kept for repeated identical inputs within a process. Every distinct input is still
    validated in full (the packet is re-parsed from its JSON as before); a refusal is
    never kept, so it is raised again each time. The returned models are frozen."""
    return _evaluate_gate_a_json(
        packet.model_dump_json(),
        target.model_dump_json(),
        None if disagreement_scope is None else disagreement_scope.model_dump_json(),
    )


@functools.lru_cache(maxsize=GATE_A_MEMO_SIZE)
def _evaluate_gate_a_json(
    packet_json: str, target_json: str, scope_json: str | None = None
) -> tuple[GateAFinding, tuple[InputClarificationNeed, ...]]:
    packet = AdjudicationCasePacket.model_validate_json(packet_json)
    target = TargetRef.model_validate_json(target_json)
    profile = next(
        (
            item
            for item in packet.target_profiles
            if item.target_id == target.id and item.target_kind == target.kind
        ),
        None,
    )
    if profile is None:
        raise ValueError("Gate A target is absent from the sealed packet")
    sufficiency = packet.manifest.sufficiency
    graph = packet.manifest.mcu_graph
    disagreements = graph.unresolved_disagreements if isinstance(graph, MCUGraph) else ()
    missing: list[str] = []
    clarification: list[str] = []
    limits: list[str] = []
    if sufficiency.state == SufficiencyState.INSUFFICIENT:
        missing.append("phase2_sufficiency")
        limits.append("phase2_insufficient")
    elif sufficiency.state == SufficiencyState.EXPLORATORY:
        limits.append("phase2_exploratory")
    # ADR-117 (selected runs only): which disagreements reach this target. ADR-121: a
    # live run carries its scope in the sealed manifest; a frozen run's re-adjudication
    # passes one instead, and never over a manifest that already has one.
    scope = None if scope_json is None else DisagreementScope.model_validate_json(scope_json)
    if scope is not None and packet.manifest.disagreement_scope is not None:
        raise ValueError("The sealed packet already carries a disagreement scope")
    scope = scope or packet.manifest.disagreement_scope
    if scope is not None:
        if not isinstance(graph, MCUGraph):
            raise ValueError("Disagreement scope is not bound to this packet's graph")
        check_scope_binding(scope, graph, packet.manifest.cir.unknowns)
    unknowns = packet.manifest.cir.unknowns
    stated_limit = False
    stated_rules = set(STATED_UNKNOWN_RULES) & set(scope.rules if scope is not None else ())
    if stated_rules and isinstance(graph, MCUGraph):
        # ADR-127 (research Rule 4, selected runs only): a stated unknown withholds every
        # new verdict on the parts it matches (on every target when it matches none).
        # Only a limit is added: the keyword checks below still read every unknown, so
        # a wrongly matched unknown can never free a missing field (review finding).
        touched = {profile.target_id, *profile.combination_members}
        # v2 (ADR-127 amendment): an unknown that matches no part withholds nothing.
        unmatched_limits = STATED_UNKNOWN_LIMITS in stated_rules
        stated_limit = any(
            bool(touched & set(found))
            if (found := parts_overlapped_v2(u, graph))
            else unmatched_limits
            for u in unknowns
        )
    unresolved = " ".join((*unknowns, *disagreements)).casefold()
    # ADR-071: a recognised part-kind sentence ("The kind of drive mechanism is not
    # stated.") is not a statement that the mechanism is unknown, so it is left out of
    # the mechanism check only. The topology and relationship-direction checks still
    # read it, so such a sentence can never make Gate A less cautious there (Mac
    # review, 27 Dec).
    kinds = set(part_kind_unknowns(packet.manifest.cir))
    unresolved_mechanism = " ".join(
        (*(u for u in unknowns if u not in kinds), *disagreements)
    ).casefold()
    if scope is None:
        blocked, shown_global, general = bool(disagreements), False, False
    else:
        parts_reach, global_reach = scope.reaching(
            profile.target_id,
            tuple(profile.combination_members),
            profile.combination_id if profile.target_kind == "COMBINATION" else None,
        )
        blocked = parts_reach or (global_reach and scope.global_mode == "g0")
        shown_global = global_reach and scope.global_mode != "g0"
        # ADR-126: any note (its rule only) withholds every new verdict on every target.
        general = any(item.note for item in scope.items)
    if profile.target_kind == "COMBINATION":
        if (
            scope is not None
            and COMBINATION_STATEMENT in scope.rules
            and isinstance(graph, MCUGraph)
            and not profile.combination_relationships
            and "topology" not in unresolved
        ):
            # ADR-129 (research Rule 5, selected runs only): with no agreed link, a
            # sentence of the idea relating two members makes the combination
            # assessable; without one it may only be found to exist, never new. The
            # topology keyword check stays as it was.
            parts = {m.mcu_id: m for m in graph.mcus}
            members = [parts[i] for i in profile.combination_members if i in parts]
            if stated_relation(packet.manifest.cir.original_input, members, graph.mcus):
                limits.append(COMBINATION_STATED_LIMIT)
            else:
                limits.extend(("unknown_combination_topology", COMBINATION_EXISTENCE_ONLY_LIMIT))
        elif not profile.combination_relationships or "topology" in unresolved:
            missing.append("combination_topology")
            limits.append("unknown_combination_topology")
        if blocked:
            missing.append("stable_decomposition")
            limits.append("unresolved_graph_decomposition")
    else:
        if profile.mechanism is None:
            if scope is not None and EXISTENCE_ONLY_MECHANISM in scope.rules:
                # ADR-125 (research Rule 7, selected runs only): no stated mechanism
                # limits the part to an "already exists" answer; it neither blocks it
                # nor asks for input.
                limits.append(EXISTENCE_ONLY_LIMIT)
            elif not profile.relationships or "mechanism" in unresolved_mechanism:
                missing.append("mechanism")
                limits.append("unknown_material_mechanism")
            else:
                clarification.append("mechanism")
                limits.append("mechanism_unspecified")
        if "relationship direction" in unresolved and (
            target.id.casefold() in unresolved or profile.label.casefold() in unresolved
        ):
            missing.append("relationship_direction")
            limits.append("unresolved_relationship_direction")
        if blocked and (
            not missing
            or (scope is not None and {DIRECT_MATCH_THIN, ELEMENT_TEST} & set(scope.rules))
        ):
            # ADR-131 (selected runs only): a disagreement reaching the part is kept
            # even beside a missing field, so a thin-description direct match sees it.
            limits.append("unresolved_graph_decomposition")
    if shown_global and scope is not None:
        limits.append(G1_LIMIT if scope.global_mode == "g1" else G2_LIMIT)
    if general and G1_LIMIT not in limits:
        limits.append(G1_LIMIT)
    if stated_limit:
        limits.append(STATED_UNKNOWN_LIMIT)
    # ADR-071: a part whose kind the input leaves open limits only the
    # targets that name it. A limit and an open question, never a missing field, so
    # the run is not paused, nothing is asked, and no research is added.
    open_kinds = _unstated_part_kinds(packet.manifest.cir, profile)
    if open_kinds:
        limits.append("unstated_part_kind")
    state: Literal["ASSESSABLE", "LIMITED", "INSUFFICIENT"] = (
        "INSUFFICIENT" if missing else "LIMITED" if limits else "ASSESSABLE"
    )
    missing_fields = tuple(dict.fromkeys((*missing, *clarification)))
    limiting_factors = tuple(dict.fromkeys(limits))
    basis_ids = (
        packet.manifest_id,
        str(packet.manifest.cir.idea_id),
        packet.manifest.cir.original_input_ref,
        profile.target_id,
    )
    gate_id = "p7gate_" + canonical_hash(
        cast(
            JsonValue,
            {
                "gate": "A",
                "case_id": packet.case_id,
                "target_id": target.id,
                "state": state,
                "missing_fields": missing_fields,
                "limiting_factors": limiting_factors,
                "method_version": "phase7-gates-v2",
                # ADR-117: named only when selected, so default gate IDs are unchanged.
                **({} if scope is None else {"disagreement_scope": canonical_hash(scope)}),
            },
        )
    )
    finding = GateAFinding(
        assessment_id=packet.assessment_id,
        assessment_context_id=packet.assessment_context_id,
        phase6_snapshot_id=packet.phase6_snapshot_id,
        target_id=target.id,
        gate_id=gate_id,
        state=state,
        basis_ids=basis_ids,
        limiting_factors=limiting_factors,
        missing_fields=missing_fields,
        unresolved_questions=(*missing_fields, *open_kinds),
        provenance="SEALED_PHASE2_INPUT_AND_TARGET_PROFILE",
    )
    if not missing_fields:
        return finding, ()
    need = InputClarificationNeed(
        assessment_id=packet.assessment_id,
        assessment_context_id=packet.assessment_context_id,
        phase6_snapshot_id=packet.phase6_snapshot_id,
        target_id=target.id,
        need_id="p7need_"
        + canonical_hash(
            cast(
                JsonValue,
                {"case_id": packet.case_id, "target_id": target.id, "missing": missing_fields},
            )
        ),
        reason="The target claim lacks material input needed for comparison",
        missing_input_fields=missing_fields,
        material_gate="A",
        resolution_requirement="Clarify the named claim fields before adjudication",
        provenance="SEALED_PHASE2_INPUT_AND_TARGET_PROFILE",
    )
    return finding, (need,)


def evaluate_gate_b(packet: AdjudicationCasePacket, target: TargetRef) -> GateBFinding:
    """Intersect actual target evidence with sealed research coverage facts."""

    packet = AdjudicationCasePacket.model_validate_json(packet.model_dump_json())
    target = TargetRef.model_validate_json(target.model_dump_json())
    profile = next(
        (
            item
            for item in packet.target_profiles
            if item.target_id == target.id and item.target_kind == target.kind
        ),
        None,
    )
    if profile is None:
        raise ValueError("Gate B target is absent from the sealed packet")
    comparisons = tuple(
        item
        for item in packet.comparisons
        if item.comparison.comparison.chain.edge.mcu_id == target.id
    )
    assessed = tuple(
        item
        for item in packet.candidate_outcomes
        if item.target_id == target.id and item.decision == "ASSESSED"
    )
    unassessed = tuple(
        item
        for item in packet.candidate_outcomes
        if item.target_id == target.id and item.decision != "ASSESSED"
    )
    exclusions = tuple(
        item
        for item in (*packet.coverage.excluded_sources, *packet.coverage.excluded_versions)
        if item.target_id is None or item.target_id == target.id
    )
    eligible = tuple(
        item
        for item in comparisons
        if item.projection_status == "GRAPH_AUTHORIZED"
        and item.comparison.comparison.chain.verification.state
        in {SupportVerificationState.SUPPORTED, SupportVerificationState.PARTIALLY_SUPPORTED}
        and item.cited_passages
    )
    negative = tuple(
        item
        for item in eligible
        if (
            item.comparison.classification.relation == PrecedentState.DIRECT_PRECEDENT
            and item.comparison.classification.decisive
            and item.comparison.comparison.chain.verification.state
            == SupportVerificationState.SUPPORTED
        )
        or (
            item.comparison.classification.relation == PrecedentState.STRONG_PARTIAL_PRECEDENT
            and item.comparison.comparison.chain.edge.chronology.state == "PREDATES_CUTOFF"
            and item.comparison.comparison.source_version_id is not None
            and bool(item.comparison.classification.covered_elements)
            and bool(
                item.comparison.classification.missing_elements
                or item.comparison.classification.missing_relationships
                or item.comparison.classification.configuration_gap
            )
            and any(
                relation.commit_id == item.commit_id
                and relation.classification_id == item.comparison.classification.classification_id
                and relation.edge.kind == GraphEdgeKind.STRONG_PARTIAL_PRECEDENT
                for relation in packet.authorized_relations
            )
        )
    )
    meaningful = tuple(
        item
        for item in eligible
        if item.comparison.classification.relation
        not in {
            PrecedentState.SUPERFICIAL_SIMILARITY,
            PrecedentState.UNASSESSABLE,
            PrecedentState.UNRESOLVED,
        }
    )
    permissions: list[GateBPermission] = []
    if negative:
        permissions.append("CLAIM_SPECIFIC_NEGATIVE_SUPPORTED_BY_DECISIVE_EVIDENCE")
    if meaningful and assessed:
        permissions.append("MEANINGFUL_BOUNDED_POSITIVE_COMPARISON")
    manifest = packet.manifest
    limits: list[str] = []
    plan = manifest.research_plan
    research = manifest.research_result
    if plan is None or research is None or manifest.coverage_policy is None:
        limits.append("historical_research_unknown")
    elif not plan.reviewed:
        limits.append("research_plan_unreviewed")
    if unassessed or exclusions:
        limits.append("unassessed_candidate")
    if packet.coverage.limitations:
        limits.append("phase6_coverage_limited")
    if manifest.stop_reason == "BUDGET_STOPPED" or (
        research is not None
        and any(stop.reason == StopReason.BUDGET_STOPPED for stop in research.stop_assessments)
    ):
        limits.append("budget_stopped")
    if manifest.stop_reason == "NO_NEW_YIELD":
        limits.append("no_new_yield_is_not_saturation")
    if (
        manifest.access_failures
        or manifest.stop_reason == "ACCESS_BLOCKED"
        or any(
            cell.state in {CoverageState.BLOCKED_NO_PROVIDER, CoverageState.PROVIDER_FAILURE}
            for cell in manifest.coverage_cells
            if cell.mcu_id in ({target.id} | set(profile.combination_members))
        )
    ):
        limits.append("provider_or_access_blocked")
    if manifest.remaining_gaps:
        limits.append("material_external_gap")
    if not meaningful:
        limits.append("no_relevant_assessed_comparison")
    if (
        plan is not None
        and research is not None
        and plan.reviewed
        and manifest.coverage_policy is not None
        and manifest.budget_limits is not None
        and manifest.budget_usage is not None
        and BudgetController().check(manifest.budget_usage, manifest.budget_limits).allowed
        and not limits
    ):
        research_targets = {target.id} | set(profile.combination_members)
        branches = tuple(
            item for item in plan.family_assessments if item.mcu_id in research_targets
        )
        branch_keys = {(item.mcu_id, item.evidence_family) for item in branches}
        expected_branch_keys = {
            (mcu_id, family) for mcu_id in research_targets for family in EvidenceFamily
        }
        applicable = tuple(
            item
            for item in branches
            if item.applicability
            in {FamilyApplicability.APPLICABLE, FamilyApplicability.POSSIBLY_APPLICABLE}
        )
        matrix = {
            (cell.screening.mcu_id, cell.screening.evidence_family): cell
            for cell in research.coverage_matrix
        }
        manifest_cells = {
            (cell.mcu_id, cell.evidence_family): cell for cell in manifest.coverage_cells
        }
        states = {(item.mcu_id, item.evidence_family): item for item in research.branch_states}
        policy = manifest.coverage_policy
        if (
            branch_keys == expected_branch_keys
            and applicable
            and all(
                branch.applicability != FamilyApplicability.UNRESOLVED and not branch.limitations
                for branch in branches
            )
            and not plan.limitations
            and not research.limitations
            and all(
                (cell := matrix.get((branch.mcu_id, branch.evidence_family))) is not None
                and cell.screening == manifest_cells.get((branch.mcu_id, branch.evidence_family))
                and cell.screening.state == CoverageState.SCREENED
                and len(cell.screening.planned_query_families)
                >= policy.by_family[branch.evidence_family].min_distinct_query_families
                and policy.by_family[branch.evidence_family].required_query_families
                <= cell.screening.planned_query_families
                and len(cell.screening.configured_providers)
                >= policy.by_family[branch.evidence_family].min_configured_providers
                and len(cell.screening.successful_providers)
                >= policy.by_family[branch.evidence_family].min_configured_providers
                and cell.screening.planned_query_families
                == frozenset(
                    query.query_family
                    for query in plan.intents
                    if (query.mcu_id, query.evidence_family)
                    == (branch.mcu_id, branch.evidence_family)
                )
                and cell.depth == ResearchDepth.SATURATED
                and cell.stop.reason == StopReason.SATURATED
                and (state := states.get((branch.mcu_id, branch.evidence_family))) is not None
                and not state.unresolved
                and not state.budget_stopped
                and not state.access_failures
                and not state.deferred_neighborhoods
                and not cell.screening.limitations
                for branch in applicable
            )
        ):
            permissions.append("STRONG_POSITIVE_COVERAGE")
        else:
            limits.append("coverage_not_converged")
    elif "historical_research_unknown" not in limits and "budget_stopped" not in limits:
        limits.append("strong_coverage_not_established")
    limiting_factors = tuple(dict.fromkeys(limits))
    basis_ids = tuple(
        dict.fromkeys(
            (
                packet.manifest_id,
                target.id,
                *(str(item.comparison.classification.classification_id) for item in eligible),
            )
        )
    )
    return GateBFinding(
        assessment_id=packet.assessment_id,
        assessment_context_id=packet.assessment_context_id,
        phase6_snapshot_id=packet.phase6_snapshot_id,
        target_id=target.id,
        gate_id="p7gate_"
        + canonical_hash(
            cast(
                JsonValue,
                {
                    "gate": "B",
                    "case_id": packet.case_id,
                    "target_id": target.id,
                    "permissions": permissions,
                    "limitations": limiting_factors,
                    "method_version": "phase7-gates-v2",
                },
            )
        ),
        permissions=tuple(permissions),
        basis_ids=basis_ids,
        limiting_factors=limiting_factors,
        unresolved_questions=manifest.remaining_gaps,
        provenance="SEALED_RESEARCH_AND_PHASE6_ASSESSMENT",
    )


def _authorized_gate_c_relations(
    packet: AdjudicationCasePacket, item: CommittedComparisonView
) -> tuple[str, ...]:
    """Return an exact graph join, or no usable relation for this chain."""

    classification = item.comparison.classification
    relations = tuple(
        relation
        for relation in packet.authorized_relations
        if relation.commit_id == item.commit_id
        and relation.classification_id == classification.classification_id
        and relation.verified_edge_id == item.comparison.comparison.chain.edge.edge_id
    )
    if item.projection_status != "GRAPH_AUTHORIZED" or {
        relation.edge.edge_id for relation in relations
    } != set(item.graph_edge_ids):
        return ()
    if any(
        relation.edge.verification is None
        or relation.edge.verification.support_state
        != item.comparison.comparison.chain.verification.state
        or relation.edge.verification.precedent_relation not in {None, classification.relation}
        for relation in relations
    ):
        return ()
    return tuple(sorted(relation.edge.edge_id for relation in relations))


# ADR-144: the element rule applies Gate C's own join to a source it finds decisive.
authorized_gate_c_relations = _authorized_gate_c_relations

JUDGE_GATE_C_UNPROVED = "judge_gate_c_claim_unproved"
# ADR-078: a judge's NOT_APPLICABLE_TO_DIRECT on a part whose Gate C is not
# DIRECT_ESTABLISHED claims direct applicability the checked evidence does not show.
JUDGE_GATE_D_UNPROVED = "judge_gate_d_claim_unproved"


def judge_gate_c_unproved(proposed: GateCState | None, direct: bool, partial: bool) -> bool:
    """ADR-082: a judge's positive Gate C claim whose own Phase 6 chain kind the checked
    evidence does not hold: DIRECT_ESTABLISHED without a qualifying direct chain, or
    SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA without a qualifying strong partial
    chain, whatever other chain the target has. These are exactly the claims that ended
    the run before ADR-082; each is recorded as unproved and not used."""
    return (proposed == "DIRECT_ESTABLISHED" and not direct) or (
        proposed == "SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA" and not partial
    )


def evaluate_gate_c(
    packet: AdjudicationCasePacket, target: TargetRef, judge: JudgeFinding | None
) -> GateCFinding:
    """Resolve one target from repository-derived Phase 6 chains without reclassification."""

    from novelty_harness.adjudication.judge import JudgeFinding

    packet = AdjudicationCasePacket.model_validate_json(packet.model_dump_json())
    target = TargetRef.model_validate_json(target.model_dump_json())
    if not any(
        profile.target_id == target.id and profile.target_kind == target.kind
        for profile in packet.target_profiles
    ):
        raise ValueError("Gate C target is absent from the sealed packet")
    comparisons = tuple(
        item for item in packet.comparisons if item.comparison.classification.mcu_id == target.id
    )
    if judge is not None:
        judge = JudgeFinding.model_validate_json(judge.model_dump_json())
        if (
            judge.assessment_id,
            judge.assessment_context_id,
            judge.phase6_snapshot_id,
            judge.target_id,
        ) != (
            packet.assessment_id,
            packet.assessment_context_id,
            packet.phase6_snapshot_id,
            target.id,
        ):
            raise ValueError("Gate C judge finding has foreign scope")
        phase6_ids = (
            {str(item.comparison.classification.classification_id) for item in comparisons}
            | {
                str(passage.passage.passage_id)
                for item in comparisons
                for passage in item.cited_passages
            }
            | {
                relation.edge.edge_id
                for relation in packet.authorized_relations
                if relation.classification_id
                in {item.comparison.classification.classification_id for item in comparisons}
            }
        )
        if not set(judge.phase6_basis_ids) <= phase6_ids:
            raise ValueError("Gate C judge cites absent Phase 6 evidence")

    eligible: list[tuple[CommittedComparisonView, tuple[str, ...]]] = []
    for item in comparisons:
        compared = item.comparison.comparison
        classification = item.comparison.classification
        relation_ids = _authorized_gate_c_relations(packet, item)
        if (
            relation_ids
            and compared.source_id == classification.source_id
            and compared.source_version_id is not None
            and compared.source_version_id == classification.source_version_id
            and compared.mcu_id == target.id
            and compared.chain.edge.chronology.state == "PREDATES_CUTOFF"
            and compared.chain.verification.state
            in {SupportVerificationState.SUPPORTED, SupportVerificationState.PARTIALLY_SUPPORTED}
            and compared.chain.verification.context_completeness == "COMPLETE"
            and item.cited_passages
            and all(
                passage.passage.source_id == compared.source_id
                and passage.passage.source_version_id == compared.source_version_id
                for passage in item.cited_passages
            )
        ):
            eligible.append((item, relation_ids))
    direct = tuple(
        (item, relation_ids)
        for item, relation_ids in eligible
        if item.comparison.classification.relation == PrecedentState.DIRECT_PRECEDENT
        and item.comparison.classification.decisive
        and item.comparison.comparison.chain.verification.state
        == SupportVerificationState.SUPPORTED
        and any(
            relation.edge.kind == GraphEdgeKind.DIRECT_PRECEDENT
            for relation in packet.authorized_relations
            if relation.edge.edge_id in relation_ids
        )
    )
    partial = tuple(
        (item, relation_ids)
        for item, relation_ids in eligible
        if item.comparison.classification.relation == PrecedentState.STRONG_PARTIAL_PRECEDENT
        and (
            item.comparison.classification.missing_elements
            or item.comparison.classification.missing_relationships
            or item.comparison.classification.configuration_gap
        )
        and any(
            relation.edge.kind == GraphEdgeKind.STRONG_PARTIAL_PRECEDENT
            for relation in packet.authorized_relations
            if relation.edge.edge_id in relation_ids
        )
    )
    limits: list[str] = []
    chosen: tuple[CommittedComparisonView, tuple[str, ...]] | None = None
    residual_delta: str | None = None
    if direct:
        state: GateCState = "DIRECT_ESTABLISHED"
        chosen = min(
            direct,
            key=lambda pair: str(pair[0].comparison.classification.classification_id),
        )
    elif partial:
        state = "SUBSTANTIALLY_REPRODUCED_WITH_RESIDUAL_DELTA"
        chosen = min(
            partial,
            key=lambda pair: str(pair[0].comparison.classification.classification_id),
        )
        classification = chosen[0].comparison.classification
        residual_delta = "; ".join(
            (
                *classification.missing_elements,
                *classification.missing_relationships,
                *((classification.configuration_gap,) if classification.configuration_gap else ()),
            )
        )
    elif not comparisons:
        state = "UNASSESSABLE"
        limits.append("no_target_comparison")
    elif any(
        item.comparison.classification.relation == PrecedentState.UNASSESSABLE
        for item in comparisons
    ):
        state = "UNASSESSABLE"
        limits.append("phase6_unassessable_comparison")
    elif any(
        item.comparison.classification.relation
        in {
            PrecedentState.UNRESOLVED,
            PrecedentState.CONTRADICTORY_EVIDENCE,
        }
        for item in comparisons
    ):
        state = "DISPUTED"
        limits.append("phase6_unresolved_or_contradictory_comparison")
    else:
        state = "NO_DIRECT_IN_REVIEWED_SCOPE"
        limits.append("reviewed_scope_only")
    accepted_judge = judge is not None
    if judge is not None and judge_gate_c_unproved(
        judge.proposed_gate_c, bool(direct), bool(partial)
    ):
        # ADR-082: a judge's DIRECT_ESTABLISHED or SUBSTANTIALLY_REPRODUCED proposal without
        # its Phase 6 chain is an unusable contribution. Gate C keeps the Phase 6 baseline,
        # exactly as for a judge that proposed no Gate C, the finding is not accepted, and
        # the unproved claim is recorded by name (the report states it). It no longer ends
        # the run after the retry guard has pinned the judge's proposed_gate_c.
        accepted_judge = False
        limits.append("judge_gate_c_claim_unproved")  # JUDGE_GATE_C_UNPROVED
    elif judge is not None and judge.proposed_gate_c is not None:
        if judge.proposed_gate_c != state:
            state = "DISPUTED"
            chosen = None
            residual_delta = None
            limits.append("judge_scope_disagrees_with_phase6_chain")
    comparison_ids: tuple[str, ...] = ()
    graph_relation_ids: tuple[str, ...] = ()
    source_version_ids: tuple[str, ...] = ()
    passage_ids: tuple[str, ...] = ()
    if chosen is not None:
        item, graph_relation_ids = chosen
        comparison_ids = (str(item.comparison.classification.classification_id),)
        version_id = item.comparison.comparison.source_version_id
        source_version_ids = (str(version_id),) if version_id is not None else ()
        passage_ids = tuple(
            sorted(str(passage.passage.passage_id) for passage in item.cited_passages)
        )
    if state == "NO_DIRECT_IN_REVIEWED_SCOPE" and "reviewed_scope_only" not in limits:
        limits.append("reviewed_scope_only")
    limiting_factors = tuple(dict.fromkeys(limits))
    gate_id = "p7gate_" + canonical_hash(
        cast(
            JsonValue,
            {
                "gate": "C",
                "case_id": packet.case_id,
                "target_id": target.id,
                "state": state,
                "comparison_ids": comparison_ids,
                "graph_relation_ids": graph_relation_ids,
                "source_version_ids": source_version_ids,
                "passage_ids": passage_ids,
                "residual_delta": residual_delta,
                "limiting_factors": limiting_factors,
                "judge_finding_id": judge.finding_id if judge is not None else None,
                "method_version": "phase7-gates-v2",
            },
        )
    )
    return GateCFinding(
        assessment_id=packet.assessment_id,
        assessment_context_id=packet.assessment_context_id,
        phase6_snapshot_id=packet.phase6_snapshot_id,
        target_id=target.id,
        gate_id=gate_id,
        state=state,
        comparison_ids=comparison_ids,
        graph_relation_ids=graph_relation_ids,
        source_version_ids=source_version_ids,
        passage_ids=passage_ids,
        residual_delta=residual_delta,
        basis_ids=tuple((*comparison_ids, *graph_relation_ids, *passage_ids)),
        accepted_judge_finding_ids=(judge.finding_id,)
        if judge is not None and accepted_judge
        else (),
        limiting_factors=limiting_factors,
        provenance="PHASE6_VERIFIED_CHAIN_AND_AUTHORIZED_GRAPH",
    )


def restates_framing(packet: AdjudicationCasePacket, target_id: str) -> bool:
    """ADR-131: the part's statement only restates framing fields of the idea (ADR-114's
    reading). Such a part is kept by the typed step in a few cases (a link names it, a
    combination needs it, nothing carries it), and is never a thin-description match."""
    graph = packet.manifest.mcu_graph
    if not isinstance(graph, MCUGraph):
        return False
    mcu = next((m for m in graph.mcus if m.mcu_id == target_id), None)
    if mcu is None:
        return False
    cir = packet.manifest.cir
    return (
        framing_path(
            mcu.statement,
            framing_fields(cir),
            original=cir.original_input,
            concepts=[f.concept for f in mcu.features],
        )
        is not None
    )


def every_feature_shown(packet: AdjudicationCasePacket, gate_c: GateCFinding) -> bool:
    """ADR-131: each comparison Gate C chose names no missing element, relationship or
    configuration gap (a direct precedent already requires every commitment supported;
    this is checked again here, not assumed)."""
    chosen = set(gate_c.comparison_ids)
    found = [
        item.comparison.classification
        for item in packet.comparisons
        if str(item.comparison.classification.classification_id) in chosen
    ]
    return len(found) == len(chosen) and all(
        not c.missing_elements and not c.missing_relationships and not c.configuration_gap
        for c in found
    )


def evaluate_gate_d(
    packet: AdjudicationCasePacket,
    target: TargetRef,
    judge: JudgeFinding | None,
    localization: CounterfactualLocalization | None,
    *,
    disagreement_scope: DisagreementScope | None = None,
    proposed_needs: tuple[InputClarificationNeed, ...] = (),
    element_rule: bool = True,
) -> GateDFinding:
    """Localize the surviving claim difference without using value claims.

    ``element_rule=False`` (ADR-144): Gate D as without element-test-v1, for the dispute
    impact check, so the debate runs exactly as it would without the rule."""

    from novelty_harness.adjudication.judge import JudgeFinding

    packet = AdjudicationCasePacket.model_validate_json(packet.model_dump_json())
    target = TargetRef.model_validate_json(target.model_dump_json())
    gate_a, input_needs = evaluate_gate_a(packet, target, disagreement_scope=disagreement_scope)
    gate_c = evaluate_gate_c(packet, target, judge)
    limits: list[str] = []
    state: GateDState = "UNRESOLVED"
    nearest: tuple[str, ...] = ()
    counterfactual_id: str | None = None
    differentiator: str | None = None
    judge_accepted = False
    scope = disagreement_scope or packet.manifest.disagreement_scope
    element_marks: list[str] = []
    element = (
        element_decision(packet, target.id)
        if element_rule and scope is not None and ELEMENT_TEST in scope.rules
        else None
    )
    if (
        element is not None
        and element.kind == "EXISTS"
        # ADR-144: Gate A may block it only for what ADR-131 keeps: the idea-wide
        # sufficiency check alone does not; any input need, a role's or judge's request,
        # a disagreement reaching the part, or a framing-only part does.
        and all(n.missing_input_fields == ("phase2_sufficiency",) for n in input_needs)
        and not proposed_needs
        and set(gate_a.missing_fields) <= {"phase2_sufficiency"}
        and "unresolved_graph_decomposition" not in gate_a.limiting_factors
        and not restates_framing(packet, target.id)
    ):
        # ADR-144 (element-test-v1 only): one compared source shows every material
        # element, so the target already exists as described; the policy checks it again.
        state = "NOT_APPLICABLE_TO_DIRECT"
        nearest = element.classification_ids
        element_marks.append(ELEMENT_EXISTS_LIMIT)
    elif (
        scope is not None
        and DIRECT_MATCH_THIN in scope.rules
        # Gate A's own need for the sufficiency check is the only need here; a role's
        # or judge's request is refused again by the policy (A7 unchanged).
        and all(n.missing_input_fields == ("phase2_sufficiency",) for n in input_needs)
        and not proposed_needs  # a role's or judge's request for input (A7)
        and gate_a.missing_fields == ("phase2_sufficiency",)
        and "unresolved_graph_decomposition" not in gate_a.limiting_factors
        # A part that only restates the idea's framing (a constraint, benefit, context,
        # evidence or unknown the typed step kept as a part) never gets it.
        and not restates_framing(packet, target.id)
        and gate_c.state == "DIRECT_ESTABLISHED"
        and gate_c.comparison_ids
        and every_feature_shown(packet, gate_c)
    ):
        # ADR-131 (research rule direct-match-thin-description-v1 only): the idea-wide
        # sufficiency check is the one thing missing, and one verified source shows
        # every stated feature of this part, so the direct match stands at the level
        # stated. Only "already exists" can follow (the policy allows nothing else).
        state = "NOT_APPLICABLE_TO_DIRECT"
        nearest = gate_c.comparison_ids
        limits.append(DIRECT_MATCH_THIN_LIMIT)
    elif gate_a.state == "INSUFFICIENT" or input_needs:
        limits.append("input_clarification_required")
    elif gate_c.state == "DIRECT_ESTABLISHED":
        state = "NOT_APPLICABLE_TO_DIRECT"
        nearest = gate_c.comparison_ids
    elif judge is None or localization is None:
        limits.append("contribution_not_localized")
    elif JUDGE_GATE_C_UNPROVED in gate_c.limiting_factors:
        # ADR-082: a judge whose positive Gate C claim lacks its own chain (refused before
        # ADR-082) contradicts the evidence it rests on; no gate takes anything else from
        # it for this target. A claim that has its chain is unchanged.
        limits.append("judge_contribution_unresolved")
    else:
        judge = JudgeFinding.model_validate_json(judge.model_dump_json())
        if (
            judge.assessment_id,
            judge.assessment_context_id,
            judge.phase6_snapshot_id,
            judge.target_id,
        ) != (
            packet.assessment_id,
            packet.assessment_context_id,
            packet.phase6_snapshot_id,
            target.id,
        ):
            raise ValueError("Gate D judge finding has foreign scope")
        localization = validate_counterfactual(packet, target, localization)
        if localization.nearest_comparison_id is not None:
            nearest = (localization.nearest_comparison_id,)
        counterfactual_id = localization.localization_id
        differentiator = localization.removed_element
        if judge.proposed_gate_d in {"SUBSTANTIVE", "NON_SUBSTANTIVE"}:
            if (
                localization.substantial_equivalence_after_removal is True
                and nearest
                and not localization.remaining_differences
                and localization.nearest_comparison_id in judge.phase6_basis_ids
            ):
                state = judge.proposed_gate_d
                judge_accepted = True
            else:
                limits.append("counterfactual_or_judge_basis_unresolved")
        elif judge.proposed_gate_d == "NOT_APPLICABLE_TO_DIRECT":
            # ADR-078: NOT_APPLICABLE_TO_DIRECT without a Phase 6 direct chain (Gate C is
            # not DIRECT_ESTABLISHED here) is an unproved claim. Gate D stays UNRESOLVED,
            # nothing is taken from the judge, and the claim is recorded by name, as
            # ADR-082 records an unproved Gate C claim; the report states it. It no longer
            # ends the run after the retry guard has pinned the judge's Gate D.
            limits.append(JUDGE_GATE_D_UNPROVED)
        else:
            limits.append("judge_contribution_unresolved")
    if gate_c.state in {"UNASSESSABLE", "DISPUTED"} and state != "NOT_APPLICABLE_TO_DIRECT":
        state = "UNRESOLVED"
        limits.append("closest_phase6_comparison_unresolved")
    if element is not None and not element_marks:
        # ADR-144: every target under the rule carries exactly one element mark.
        kind = "UNDECIDED" if element.kind == "EXISTS" else element.kind
        element_marks.append(
            {
                "NOT_FOUND": ELEMENT_NOT_FOUND_LIMIT,
                "BELOW_FLOOR": ELEMENT_BELOW_FLOOR_LIMIT,
                "UNDECIDED": ELEMENT_UNDECIDED_LIMIT,
            }[kind]
        )
    limiting_factors = tuple(dict.fromkeys([*limits, *element_marks]))
    gate_id = "p7gate_" + canonical_hash(
        cast(
            JsonValue,
            {
                "gate": "D",
                "case_id": packet.case_id,
                "target_id": target.id,
                "state": state,
                "nearest": nearest,
                "counterfactual_id": counterfactual_id,
                "differentiator": differentiator,
                "judge_id": judge.finding_id if judge is not None else None,
                "limiting_factors": limiting_factors,
                "method_version": "phase7-gates-v2",
            },
        )
    )
    return GateDFinding(
        assessment_id=packet.assessment_id,
        assessment_context_id=packet.assessment_context_id,
        phase6_snapshot_id=packet.phase6_snapshot_id,
        target_id=target.id,
        gate_id=gate_id,
        state=state,
        nearest_comparison_ids=nearest,
        counterfactual_id=counterfactual_id,
        differentiator=differentiator,
        basis_ids=tuple((*nearest, *((counterfactual_id,) if counterfactual_id else ()))),
        accepted_judge_finding_ids=(judge.finding_id,) if judge_accepted and judge else (),
        limiting_factors=limiting_factors,
        unresolved_questions=tuple(limits) if state == "UNRESOLVED" else (),
        provenance="SEALED_CLAIM_AND_PHASE6_LOCALIZED_DIFFERENCE",
    )


def gate_d_research_gap(
    packet: AdjudicationCasePacket, target: TargetRef, finding: GateDFinding
) -> ResearchGapRequest | None:
    """Name a missing historical reference only when Gate A is assessable."""

    packet = AdjudicationCasePacket.model_validate_json(packet.model_dump_json())
    finding = GateDFinding.model_validate_json(finding.model_dump_json())
    gate_a, input_needs = evaluate_gate_a(packet, target)
    if (
        gate_a.state == "INSUFFICIENT"
        or input_needs
        or finding.state != "UNRESOLVED"
        or finding.nearest_comparison_ids
        or finding.assessment_id != packet.assessment_id
        or finding.assessment_context_id != packet.assessment_context_id
        or finding.phase6_snapshot_id != packet.phase6_snapshot_id
        or finding.target_id != target.id
    ):
        return None
    excluded = next(
        (
            item
            for item in (*packet.coverage.excluded_sources, *packet.coverage.excluded_versions)
            if item.target_id in {None, target.id}
        ),
        None,
    )
    if excluded is None:
        return None
    reference = str(excluded.source_version_id or excluded.source_id)
    return ResearchGapRequest(
        assessment_id=packet.assessment_id,
        assessment_context_id=packet.assessment_context_id,
        phase6_snapshot_id=packet.phase6_snapshot_id,
        target_id=target.id,
        request_id="p7gap_"
        + canonical_hash(
            cast(JsonValue, {"case_id": packet.case_id, "gate": "D", "reference": reference})
        ),
        requesting_stage="ADJUDICATION",
        gap_type="ACCESS",
        reason="An excluded historical implementation remains unassessed",
        research_hypothesis="The excluded reference may clarify the surviving difference",
        material_gate="D",
        linked_comparison_ids=finding.nearest_comparison_ids,
        missing_prior_art_reference=reference,
        external_fact_basis=GateDExternalEvidenceBasis(
            assessment_id=packet.assessment_id,
            assessment_context_id=packet.assessment_context_id,
            phase6_snapshot_id=packet.phase6_snapshot_id,
            target_id=target.id,
            target_profile_digest=canonical_hash(
                next(p for p in packet.target_profiles if p.target_id == target.id)
            ),
            contribution=next(
                p.statement for p in packet.target_profiles if p.target_id == target.id
            ),
            source_id=str(excluded.source_id),
            source_version_id=str(excluded.source_version_id)
            if excluded.source_version_id
            else None,
            missing_external_fact_type="UNASSESSED_IMPLEMENTATION",
        ),
        priority="HIGH",
        stop_condition="Assess the named reference or record its access limitation",
        provenance="PHASE6_COVERAGE_EXCLUSION",
    )


def evaluate_gate_a_with_needs(
    packet: AdjudicationCasePacket,
    target: TargetRef,
    proposed_needs: tuple[InputClarificationNeed, ...],
    *,
    disagreement_scope: DisagreementScope | None = None,
) -> tuple[GateAFinding, tuple[InputClarificationNeed, ...]]:
    """Semantic claim ambiguity can only reduce the sealed input permission."""
    from novelty_harness.adjudication.needs import validate_input_clarification_need

    gate, deterministic = evaluate_gate_a(packet, target, disagreement_scope=disagreement_scope)
    all_needs = {n.need_id: n for n in deterministic}
    for need in proposed_needs:
        validate_input_clarification_need(need, packet)
        if need.target_id != target.id:
            raise ValueError("Input need differs from gate target")
        if need.need_id in all_needs and all_needs[need.need_id] != need:
            raise ValueError("Input need ID conflicts")
        all_needs[need.need_id] = need
    if proposed_needs:
        fields = tuple(
            sorted(
                {
                    *gate.missing_fields,
                    *(
                        f
                        for n in proposed_needs
                        for f in (*n.missing_input_fields, *n.unresolved_structure)
                    ),
                }
            )
        )
        gate = gate.model_copy(
            update={
                "gate_id": "p7gate_"
                + canonical_hash(
                    {
                        "sealed_gate": gate.gate_id,
                        "proposed_needs": [
                            n.model_dump(mode="json")
                            for n in sorted(proposed_needs, key=lambda n: n.need_id)
                        ],
                    }
                ),
                "state": "INSUFFICIENT",
                "missing_fields": fields,
                "unresolved_questions": fields,
                "limiting_factors": tuple(
                    sorted({*gate.limiting_factors, "role_or_judge_input_clarification_required"})
                ),
            }
        )
    return gate, tuple(all_needs.values())


def evaluate_gate_b_with_gaps(
    packet: AdjudicationCasePacket, target: TargetRef, gaps: tuple[ResearchGapRequest, ...]
) -> GateBFinding:
    gate = evaluate_gate_b(packet, target)
    if not gaps:
        return gate
    return gate.model_copy(
        update={
            "gate_id": "p7gate_"
            + canonical_hash(
                {
                    "sealed_gate": gate.gate_id,
                    "unresolved_requests": cast(JsonValue, sorted(g.request_id for g in gaps)),
                }
            ),
            "permissions": tuple(
                p
                for p in gate.permissions
                if p == "CLAIM_SPECIFIC_NEGATIVE_SUPPORTED_BY_DECISIVE_EVIDENCE"
            ),
            "limiting_factors": tuple(
                sorted({*gate.limiting_factors, "unresolved_proposed_research_gap"})
            ),
            "unresolved_questions": tuple(
                sorted({*gate.unresolved_questions, *(g.reason for g in gaps)})
            ),
        }
    )
