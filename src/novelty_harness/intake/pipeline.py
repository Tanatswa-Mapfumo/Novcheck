from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from novelty_harness.application.understanding import UnderstandingUpdate
from novelty_harness.domain.assessment import AssessmentRequest
from novelty_harness.domain.base import ContractModel, utc_now
from novelty_harness.domain.idea import (
    ArtifactProvenance,
    CanonicalIdeaRepresentation,
    SufficiencyAssessment,
)
from novelty_harness.domain.ids import AssessmentId
from novelty_harness.domain.mcu import MCU, MCUGraph
from novelty_harness.intake.models import NormalizationResult
from novelty_harness.intake.normalization import FaithfulIdeaNormalizer
from novelty_harness.intake.prompts import INTAKE_PROMPTS, IntakePrompts
from novelty_harness.intake.sufficiency import StructuralSufficiencyAnalyzer, lower_resolution
from novelty_harness.mcu.alignment import ALIGNMENT_RULES, AlignmentRule, align_decompositions
from novelty_harness.mcu.context_retention import validate_context_retention
from novelty_harness.mcu.decomposition import (
    IndependenceFocusedDecomposer,
    ReferenceIndependenceFocusedDecomposer,
    ReferenceRelationshipFocusedDecomposer,
    RelationshipFocusedDecomposer,
)
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.overrides import MCUVersion, create_mcu_version
from novelty_harness.mcu.reconciliation import ReconciliationResult, reconcile_decompositions
from novelty_harness.mcu.reference_critic import reconcile_reference_decompositions
from novelty_harness.mcu.reference_models import ReconciliationConstructionV1
from novelty_harness.mcu.structural_scope import apply_structural_scope
from novelty_harness.mcu.typed_decomposition import typed_record
from novelty_harness.mcu.typed_parts import apply_typed_parts
from novelty_harness.runtime.artifacts.writer import RunArtifactWriter
from novelty_harness.runtime.semantic.structured import SemanticRunner
from novelty_harness.runtime.tracing.hashing import canonical_hash


@dataclass(frozen=True, slots=True)
class UnderstandingResult:
    cir: CanonicalIdeaRepresentation
    sufficiency: SufficiencyAssessment
    decomposition_a: MCUDecomposition
    decomposition_b: MCUDecomposition
    reconciliation: ReconciliationResult
    active_mcu_version: MCUVersion


def cap_understanding_sufficiency(
    assessment: SufficiencyAssessment,
    reconciliation: ReconciliationResult,
) -> SufficiencyAssessment:
    state = lower_resolution(assessment.state, reconciliation.assessment_ceiling)
    if state == assessment.state:
        return assessment
    return SufficiencyAssessment.model_validate(
        {
            **assessment.model_dump(),
            "state": state,
            "consequences": (
                *assessment.consequences,
                "MCU_DECOMPOSITION_INSTABILITY: " + ", ".join(reconciliation.affected_mcu_ids),
            ),
            "missing_information": (
                *assessment.missing_information,
                *reconciliation.unresolved_disagreements,
            ),
        }
    )


class UnderstandingComponents:
    """One request-scoped understanding session behind the four existing async ports."""

    def __init__(
        self,
        runner: SemanticRunner,
        *,
        clock: Callable[[], datetime] = utc_now,
        reconciliation_profile: Literal["legacy-v1", "mcu-reference-plan-v1"] = "legacy-v1",
        intake_prompts: IntakePrompts = "intake-v1",
        part_scope: bool = False,
        alignment_rule: AlignmentRule = "exact-scope-v1",
        structural_scope: bool = False,
        on_structural_set_aside: Callable[[list[dict[str, str]]], None] | None = None,
        carry_set_aside_features: bool = False,
        keep_shared_steps: bool = False,
        combination_links_rule5: bool = False,
        links_to_combination: bool = False,
        separate_settled: bool = False,
        contained_unmatched: bool = False,
        on_typed_attributes: Callable[[list[dict[str, object]]], None] | None = None,
        on_typed_decomposition: Callable[[str, dict[str, object]], None] | None = None,
        review_lists: bool = False,
        plan_pairs: bool = False,
    ) -> None:
        if reconciliation_profile not in {"legacy-v1", "mcu-reference-plan-v1"}:
            raise ValueError("unsupported reconciliation profile")
        if part_scope and reconciliation_profile != "mcu-reference-plan-v1":
            raise ValueError("part scope requires the reference reconciliation profile")
        # ADR-114: parts are only what the idea is and does (decompositions v3).
        self.part_scope = part_scope
        if alignment_rule not in ALIGNMENT_RULES:
            raise ValueError("unsupported alignment rule")
        if alignment_rule != "exact-scope-v1" and not part_scope:
            raise ValueError("an alignment rule other than the original needs part scope")
        # ADR-118: how the two readings' parts are paired.
        self.alignment_rule: AlignmentRule = alignment_rule
        # ADR-119: steps and the whole configuration are set aside before alignment,
        # each written down through on_structural_set_aside.
        if structural_scope and (
            alignment_rule not in ("call-confirmed-v1", "call-confirmed-v2")
            or on_structural_set_aside is None
        ):
            raise ValueError("structural scope needs call-confirmed alignment and a record")
        self.structural_scope = structural_scope
        self.on_structural_set_aside = on_structural_set_aside
        # ADR-128: a set-aside candidate's features go onto its holding combination.
        if carry_set_aside_features and (
            not structural_scope or reconciliation_profile != "mcu-reference-plan-v1"
        ):
            raise ValueError("carried features need the structural scope")
        self.carry_set_aside_features = carry_set_aside_features
        # ADR-119 amendment: a step both readings list stays a part in reading A.
        if keep_shared_steps and not structural_scope:
            raise ValueError("the shared-step guard needs the structural scope")
        self.keep_shared_steps = keep_shared_steps
        # ADR-129 (research Rule 5 and its link rule): links compared by linked members
        # and overlapping quotes; a strictly best confirmed pair's link difference goes
        # to its combinations. The second needs the first.
        if (combination_links_rule5 or links_to_combination) and (
            not structural_scope or reconciliation_profile != "mcu-reference-plan-v1"
        ):
            raise ValueError("the combination link rules need the structural scope")
        if links_to_combination and not combination_links_rule5:
            raise ValueError("moving link differences needs the Rule 5 link comparison")
        if links_to_combination and alignment_rule not in (
            "call-confirmed-v1",
            "call-confirmed-v2",
        ):
            # Review m5: refused here, before any paid call.
            raise ValueError("moving link differences needs call-confirmed alignment")
        self.combination_links_rule5 = combination_links_rule5
        self.links_to_combination = links_to_combination
        # ADR-132: a "contained" pair whose parts each have a settled partner is two
        # separate parts sharing text (call-confirmed-v2 only).
        if separate_settled and alignment_rule != "call-confirmed-v2":
            raise ValueError("the settled-partner guard needs call-confirmed-v2 alignment")
        self.separate_settled = separate_settled
        # ADR-149: unmatched parts whose quotes contain one another get one more
        # alignment call (call-confirmed-v2 only).
        if contained_unmatched and alignment_rule != "call-confirmed-v2":
            raise ValueError("the contained-quote check needs call-confirmed-v2 alignment")
        self.contained_unmatched = contained_unmatched
        # ADR-130 (research rule typed-parts-v1): constraints, benefits and context
        # become attributes of parts after the structural scope, each written down.
        if on_typed_attributes is not None and not structural_scope:
            raise ValueError("typed parts need the structural scope")
        self.on_typed_attributes = on_typed_attributes
        # ADR-140 (research rule typed-decomposition-v1): the typed answer (v5), folded
        # into v4's form; what the fold did is written down per reading.
        if on_typed_decomposition is not None and not structural_scope:
            raise ValueError("the typed decomposition needs the structural scope")
        self.on_typed_decomposition = on_typed_decomposition
        # ADR-148 (research rule review-failed-parts-v1): each structural test lists the
        # parts it finds and "passed" is derived from the list.
        if review_lists and reconciliation_profile != "mcu-reference-plan-v1":
            raise ValueError("the listed review needs the reference reconciliation profile")
        if review_lists and not structural_scope:  # review finding 6
            raise ValueError("the listed review needs the structural scope")
        self.review_lists = review_lists
        # ADR-170 (research rule plan-named-subsumes-v1): one plan re-ask naming the
        # call-confirmed one-to-one SUBSUMES pairs left in two groups.
        if plan_pairs and reconciliation_profile != "mcu-reference-plan-v1":
            raise ValueError("naming pairs to the plan needs the reference profile")
        if plan_pairs and alignment_rule != "call-confirmed-v2":
            raise ValueError("naming pairs to the plan needs call-confirmed-v2 alignment")
        self.plan_pairs = plan_pairs
        if intake_prompts not in INTAKE_PROMPTS:
            raise ValueError("unsupported intake prompts")
        # ADR-071: web/assessment.py selects intake-v2 on the reference profile only.
        self.intake_prompts: IntakePrompts = intake_prompts
        self.reconciliation_profile = reconciliation_profile
        self.runner = runner
        self.clock = clock
        self.normalization: NormalizationResult | None = None
        self.sufficiency: SufficiencyAssessment | None = None
        self.decomposition_a: MCUDecomposition | None = None
        self.decomposition_b: MCUDecomposition | None = None
        self.reconciliation: ReconciliationResult | None = None
        self.result: UnderstandingResult | None = None
        self._pending: list[tuple[str, ContractModel]] = []
        self._audit_cursor = len(runner.audits)
        self._final_published = False

    def _require_idea(self, idea: CanonicalIdeaRepresentation) -> None:
        if self.normalization is None or canonical_hash(idea) != canonical_hash(
            self.normalization.cir
        ):
            raise ValueError("understanding component belongs to another CIR/request")

    async def normalize(self, request: AssessmentRequest) -> CanonicalIdeaRepresentation:
        if self.normalization is not None:
            raise ValueError("create a new understanding session for each request")
        self.normalization = await FaithfulIdeaNormalizer(
            self.runner, intake_prompts=self.intake_prompts
        ).normalize_result(request)
        self._pending.append(("normalization.json", self.normalization))
        return self.normalization.cir

    async def analyze(self, idea: CanonicalIdeaRepresentation) -> SufficiencyAssessment:
        self._require_idea(idea)
        if self.sufficiency is not None:
            raise ValueError("sufficiency already analyzed")
        analyzer = StructuralSufficiencyAnalyzer(self.runner, intake_prompts=self.intake_prompts)
        reasoning = await analyzer.analyze_reasoning(idea)
        from novelty_harness.intake.sufficiency import apply_sufficiency_ceiling

        self.sufficiency = apply_sufficiency_ceiling(
            reasoning, idea, normalization=self.normalization
        )
        self._pending.extend(
            (
                ("sufficiency_reasoning.json", reasoning),
                ("sufficiency_initial.json", self.sufficiency),
            )
        )
        return self.sufficiency

    async def decompose(self, idea: CanonicalIdeaRepresentation) -> tuple[MCU, ...]:
        self._require_idea(idea)
        if self.sufficiency is None or self.decomposition_a is not None:
            raise ValueError("decomposition requires initial sufficiency and a fresh session")
        # Each strategy receives only a defensive CIR copy, never the other result.
        decomposer_a = (
            ReferenceIndependenceFocusedDecomposer
            if self.reconciliation_profile == "mcu-reference-plan-v1"
            else IndependenceFocusedDecomposer
        )
        decomposer_b = (
            ReferenceRelationshipFocusedDecomposer
            if self.reconciliation_profile == "mcu-reference-plan-v1"
            else RelationshipFocusedDecomposer
        )
        typed = self.on_typed_decomposition is not None  # ADR-140
        if self.part_scope:
            reading_a = ReferenceIndependenceFocusedDecomposer(
                self.runner, part_scope=True, typed=typed
            )
            self.decomposition_a = await reading_a.decompose_result(idea.model_copy(deep=True))
            if self.on_typed_decomposition is not None and reading_a.typed_answer is not None:
                self.on_typed_decomposition(
                    "decompose_a", typed_record(reading_a.typed_answer, reading_a.typed_rows)
                )
        else:
            self.decomposition_a = await decomposer_a(self.runner).decompose_result(
                idea.model_copy(deep=True)
            )
        self._pending.append(("mcu_candidates_A.json", self.decomposition_a))
        if self.part_scope:
            reading_b = ReferenceRelationshipFocusedDecomposer(
                self.runner, part_scope=True, typed=typed
            )
            self.decomposition_b = await reading_b.decompose_result(idea.model_copy(deep=True))
            if self.on_typed_decomposition is not None and reading_b.typed_answer is not None:
                self.on_typed_decomposition(
                    "decompose_b", typed_record(reading_b.typed_answer, reading_b.typed_rows)
                )
        else:
            self.decomposition_b = await decomposer_b(self.runner).decompose_result(
                idea.model_copy(deep=True)
            )
        self._pending.append(("mcu_candidates_B.json", self.decomposition_b))
        return tuple(c.mcu for c in self.decomposition_a.candidates)

    async def reconcile(
        self, idea: CanonicalIdeaRepresentation, candidates: Sequence[MCU]
    ) -> MCUGraph:
        self._require_idea(idea)
        left, right = self.decomposition_a, self.decomposition_b
        if left is None or right is None or self.sufficiency is None or self.result is not None:
            raise ValueError("reconciliation requires both independent decompositions")
        if tuple(candidates) != tuple(c.mcu for c in left.candidates):
            raise ValueError("reconciliation candidate snapshot mismatch")
        if self.structural_scope and self.on_structural_set_aside is not None:
            # ADR-140: the typed answer decides steps at source, under its own native
            # checks; ADR-119's S1 would set aside a step the typed rule keeps as a part
            # (a material's novel step), so only S2 applies under the rule (a part
            # restating the other reading's whole configuration is set aside as before).
            left, right, set_aside = apply_structural_scope(
                left,
                right,
                carry_features=self.carry_set_aside_features,
                keep_shared_steps=self.keep_shared_steps,
                steps=self.on_typed_decomposition is None,
            )
            self.on_structural_set_aside([row.record() for row in set_aside])
            if self.on_typed_attributes is not None:
                left, right, typed = apply_typed_parts(left, right, idea)
                self.on_typed_attributes([row.record() for row in typed])
        aligned = await align_decompositions(
            left,
            right,
            runner=self.runner,
            rule=self.alignment_rule,
            links_to_combination=self.links_to_combination,
            separate_settled=self.separate_settled,
            # ADR-149: passed only when selected, so the call is otherwise unchanged.
            **({"contained_unmatched": True} if self.contained_unmatched else {}),
        )
        self._pending.append(("mcu_alignment.json", aligned))
        if self.reconciliation_profile == "mcu-reference-plan-v1":

            def record_reference(name: str, value: ContractModel) -> None:
                self._pending.append((name, value))

            reconciled = await reconcile_reference_decompositions(
                idea,
                left,
                right,
                aligned,
                runner=self.runner,
                on_artifact=record_reference,
                combination_links_rule5=self.combination_links_rule5,
                # ADR-148: passed only when selected, so the call is otherwise unchanged.
                **({"review_lists": True} if self.review_lists else {}),
                # ADR-170: passed only when selected, so the call is otherwise unchanged.
                **({"plan_pairs": True} if self.plan_pairs else {}),
            )
        else:
            reconciled = await reconcile_decompositions(
                idea, left, right, aligned, runner=self.runner
            )
        self.reconciliation = reconciled
        version = create_mcu_version(
            mcus=reconciled.mcus,
            combinations=reconciled.combinations,
            source_reconciliation_hash=canonical_hash(reconciled),
            created_at=self.clock(),
            created_by="understanding-engine",
        )
        graph = MCUGraph(
            idea_id=idea.idea_id,
            mcus=version.mcus,
            combinations=version.combinations,
            unresolved_disagreements=reconciled.unresolved_disagreements,
            provenance=ArtifactProvenance(
                kind="implemented",
                component="UnderstandingComponents",
                detail=f"Two independent decompositions; critic {reconciled.prompt_version}; "
                f"ceiling {reconciled.assessment_ceiling.value}.",
            ),
        )
        final_idea = CanonicalIdeaRepresentation.model_validate(
            {
                **idea.model_dump(),
                "mcu_ids": tuple(m.mcu_id for m in graph.mcus),
                "combination_ids": tuple(c.combination_id for c in graph.combinations),
            }
        )
        if self.reconciliation_profile == "mcu-reference-plan-v1":
            constructions = [
                artifact
                for _, artifact in self._pending
                if isinstance(artifact, ReconciliationConstructionV1)
            ]
            if len(constructions) != 1:
                raise ValueError("actual reference construction artifact is missing or ambiguous")
            validate_context_retention(final_idea, graph, constructions[0])
        self.result = UnderstandingResult(
            final_idea,
            cap_understanding_sufficiency(self.sufficiency, reconciled),
            left,
            right,
            reconciled,
            version,
        )
        self._pending.extend(
            (
                ("mcu_reconciliation.json", reconciled),
                ("mcu_version.json", version),
                ("canonical_idea_initial.json", idea),
            )
        )
        return graph

    def drain_understanding_update(self) -> UnderstandingUpdate:
        calls = self.runner.audits[self._audit_cursor :]
        self._audit_cursor += len(calls)
        final = self.result if not self._final_published else None
        update = UnderstandingUpdate(
            tuple(self._pending),
            calls,
            final.cir if final else None,
            final.reconciliation.assessment_ceiling if final else None,
        )
        self._pending.clear()
        self._final_published = self._final_published or final is not None
        return update


async def understand_idea(
    request: AssessmentRequest,
    *,
    runner: SemanticRunner,
    writer: RunArtifactWriter | None = None,
    assessment_id: AssessmentId | None = None,
    clock: Callable[[], datetime] = utc_now,
) -> UnderstandingResult:
    if (writer is None) != (assessment_id is None):
        raise ValueError("writer and assessment_id must be supplied together")
    components = UnderstandingComponents(runner, clock=clock)
    start_audit = len(runner.audits)
    try:
        idea = await components.normalize(request)
        await components.analyze(idea)
        candidates = await components.decompose(idea)
        graph = await components.reconcile(idea, candidates)
        result = components.result
        if result is None:
            raise RuntimeError("understanding result was not frozen")
        if writer is not None and assessment_id is not None:
            for name, artifact in components.drain_understanding_update().artifacts:
                writer.write_json(assessment_id, name, artifact)
            writer.write_json(assessment_id, "canonical_idea.json", result.cir)
            writer.write_json(assessment_id, "sufficiency.json", result.sufficiency)
            writer.write_json(assessment_id, "mcu_graph.json", graph)
        return result
    finally:
        if writer is not None and assessment_id is not None:
            writer.write_jsonl(assessment_id, "semantic_calls.jsonl", runner.audits[start_audit:])
