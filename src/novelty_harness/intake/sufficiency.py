from pydantic import ConfigDict

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.enums import SufficiencyState
from novelty_harness.domain.idea import (
    ArtifactProvenance,
    CanonicalIdeaRepresentation,
    NonBlankText,
    SufficiencyAssessment,
)
from novelty_harness.domain.part_kinds import PART_KIND_SUFFICIENCY_VERSION, part_kind_unknowns
from novelty_harness.intake.models import InputSpanAttribution, NormalizationResult
from novelty_harness.intake.prompts import (
    INTAKE_PROMPTS,
    SUFFICIENCY_VERSION,
    IntakePrompts,
)
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.structured import SemanticRunner, SemanticTaskSpec

PART_KIND_CONSEQUENCE = "Findings depend on the kind of a part the description does not state."

RESOLUTION_ORDER = (
    SufficiencyState.INSUFFICIENT,
    SufficiencyState.EXPLORATORY,
    SufficiencyState.ASSESSABLE,
    SufficiencyState.HIGH_RESOLUTION,
)


def lower_resolution(left: SufficiencyState, right: SufficiencyState) -> SufficiencyState:
    return min((left, right), key=RESOLUTION_ORDER.index)


class SufficiencySignals(ContractModel):
    model_config = ConfigDict(frozen=True)
    problem_defined: bool
    contribution_identifiable: bool
    mechanism_described: bool
    relationship_structure_described: bool
    comparison_scope_identifiable: bool
    critical_unknowns: tuple[NonBlankText, ...] = ()
    withheld_mechanism: bool = False
    contradictory_specification: bool = False


class SufficiencyReasoning(ContractModel):
    model_config = ConfigDict(frozen=True)
    proposed_state: SufficiencyState
    assessable_dimensions: tuple[NonBlankText, ...]
    unassessable_dimensions: tuple[NonBlankText, ...]
    missing_information: tuple[NonBlankText, ...]
    consequences: tuple[NonBlankText, ...]
    signals: SufficiencySignals
    prompt_version: NonBlankText
    source_attributions: tuple[InputSpanAttribution, ...] = ()


def apply_sufficiency_ceiling(
    reasoning: SufficiencyReasoning,
    cir: CanonicalIdeaRepresentation,
    *,
    normalization: NormalizationResult | None = None,
) -> SufficiencyAssessment:
    if normalization is not None and normalization.cir != cir:
        raise ValueError("normalization blocker belongs to another CIR")
    attrs = {a.field_path: a.supporting_excerpt for a in reasoning.source_attributions}
    if len(attrs) != len(reasoning.source_attributions):
        raise ValueError("duplicate sufficiency attribution")
    signals = reasoning.signals

    def grounded(name: str, value: bool) -> bool:
        support = attrs.get(name)
        return value and support is not None and support in cir.original_input

    contribution = grounded("contribution_identifiable", signals.contribution_identifiable)
    mechanism = (
        grounded("mechanism_described", signals.mechanism_described)
        and not signals.withheld_mechanism
        and (normalization is None or normalization.mechanism is not None)
    )
    scope = grounded("comparison_scope_identifiable", signals.comparison_scope_identifiable)
    relationship = grounded(
        "relationship_structure_described", signals.relationship_structure_described
    )
    problem = grounded("problem_defined", signals.problem_defined)
    ceiling = SufficiencyState.HIGH_RESOLUTION
    missing = list(reasoning.missing_information)
    unassessable = list(reasoning.unassessable_dimensions)
    consequences = list(reasoning.consequences)
    if not contribution:
        ceiling = SufficiencyState.INSUFFICIENT
        missing.append("Identifiable contribution")
    elif not mechanism or not scope or signals.contradictory_specification:
        ceiling = SufficiencyState.EXPLORATORY
    elif not relationship or not problem or signals.critical_unknowns or cir.unknowns:
        ceiling = SufficiencyState.ASSESSABLE
    if not mechanism:
        unassessable.append("mechanism")
        missing.append(
            "Core mechanism withheld" if signals.withheld_mechanism else "Core mechanism"
        )
    if not relationship:
        unassessable.append("relationship_structure")
        missing.append("Contribution-bearing relationships")
    if not scope:
        unassessable.append("comparison_scope")
        missing.append("Comparison scope")
    missing.extend(signals.critical_unknowns)
    # ADR-071: only a CIR normalized under normalization-v2 yields these (else empty).
    part_kinds = part_kind_unknowns(cir)
    missing.extend(part_kinds)
    if part_kinds:
        consequences.append(PART_KIND_CONSEQUENCE)
    if normalization is not None and normalization.mechanism is None:
        missing.extend(normalization.explicit_unknowns)
    if signals.contradictory_specification:
        missing.append("Resolve contradictory specification")
    state = lower_resolution(reasoning.proposed_state, ceiling)
    if state != SufficiencyState.HIGH_RESOLUTION:
        consequences.append("Specification limits resolution; missing detail is not novelty.")
    assessable = tuple(d for d in reasoning.assessable_dimensions if d not in unassessable)
    version = (
        PART_KIND_SUFFICIENCY_VERSION
        if reasoning.prompt_version == PART_KIND_SUFFICIENCY_VERSION
        else SUFFICIENCY_VERSION
    )
    return SufficiencyAssessment(
        idea_id=cir.idea_id,
        state=state,
        assessable_dimensions=assessable,
        unassessable_dimensions=tuple(dict.fromkeys(unassessable)),
        missing_information=tuple(dict.fromkeys(missing)),
        consequences=tuple(dict.fromkeys(consequences)),
        provenance=ArtifactProvenance(
            kind="implemented",
            component="StructuralSufficiencyAnalyzer",
            detail=f"Structural ceiling; prompt {version}; no length thresholds.",
        ),
    )


class StructuralSufficiencyAnalyzer:
    def __init__(
        self,
        runner: SemanticRunner,
        *,
        normalization: NormalizationResult | None = None,
        intake_prompts: IntakePrompts = "intake-v1",
    ) -> None:
        if intake_prompts not in INTAKE_PROMPTS:
            raise ValueError("unsupported intake prompts")
        self.runner = runner
        self.normalization = normalization
        self.intake_prompts: IntakePrompts = intake_prompts

    async def analyze_reasoning(self, idea: CanonicalIdeaRepresentation) -> SufficiencyReasoning:
        _, _, version, instruction = INTAKE_PROMPTS[self.intake_prompts]
        result = await self.runner.run(
            SemanticTaskSpec("assess_sufficiency", version, SufficiencyReasoning),
            instruction + f"\nprompt_version: {version}",
            [ContextBlock(label="canonical_idea", text=idea.model_dump_json())],
        )
        if result.prompt_version != version:
            raise ValueError("sufficiency prompt version mismatch")
        return result

    async def analyze(self, idea: CanonicalIdeaRepresentation) -> SufficiencyAssessment:
        return apply_sufficiency_ceiling(
            await self.analyze_reasoning(idea), idea, normalization=self.normalization
        )
