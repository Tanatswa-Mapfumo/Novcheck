from collections.abc import Mapping, Sequence
from typing import Any, Literal

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.idea import CanonicalIdeaRepresentation, NonBlankText
from novelty_harness.domain.mcu import MCU
from novelty_harness.ports.models import ContextBlock
from novelty_harness.research.applicability_faults import RULE as MATRIX_RULE
from novelty_harness.research.applicability_faults import matrix_faults
from novelty_harness.research.models import EvidenceFamilyAssessment, FamilyApplicability
from novelty_harness.research.prompts import APPLICABILITY, APPLICABILITY_VERSION
from novelty_harness.runtime.semantic.fault_text import describe as describe_faults
from novelty_harness.runtime.semantic.reask import (
    FactsUnreadable,
    StepGuard,
    StepReask,
    StepVerdictChanged,
    json_rows,
    json_text,
    run_step_reask,
)
from novelty_harness.runtime.semantic.structured import SemanticRunner, SemanticTaskSpec

# ADR-056: exact native message -> fixed (category, note). The check is unchanged.
FAMILY_NOTES: Mapping[str, tuple[str, str]] = {
    "applicability must assess all families exactly once per known MCU": (
        "FAMILY_MATRIX",
        "Return exactly one assessment row per supplied mcu_id and evidence family: every "
        "supplied MCU, all nine evidence families, no duplicate row and no other mcu_id. "
        "Keep the applicability of every row you already assessed exactly as it was.",
    ),
    "exclusion is required only for NOT_APPLICABLE": (
        "FAMILY_EXCLUSION_REASON",
        "Set exclusion_reason on every NOT_APPLICABLE row and on no other row. Keep the "
        "applicability of every row exactly as it was.",
    ),
}
FAMILY_TERMINAL: frozenset[str] = frozenset()


class FamilyProposal(EvidenceFamilyAssessment):
    exclusion_basis: (
        Literal["SEMANTIC_INCOMPATIBILITY", "PROVIDER_AVAILABILITY", "USER_ASSERTION"] | None
    ) = None
    exclusion_support: tuple[NonBlankText, ...] = ()


class ApplicabilityProposal(ContractModel):
    prompt_version: Literal["family-applicability-v1"]
    assessments: tuple[FamilyProposal, ...]


Verdicts = dict[tuple[str, str], str]


def _keep_applicability(mcus: Sequence[MCU]) -> StepGuard[Verdicts]:
    """ADR-056 guard: a re-ask may only add missing rows, never change a verdict.

    Facts are read from plain JSON, so a first answer rejected by a validator
    (for example a stray exclusion_reason) is guarded the same way. An MCU ID that
    is not exactly a supplied one, an unknown family or applicability, or one
    (MCU, family) assessed two different ways cannot be attributed: the step stops
    (second review; IDs are never normalized)."""
    known = {m.mcu_id for m in mcus}
    families = {item.value for item in EvidenceFamily}
    values = {item.value for item in FamilyApplicability}

    def facts(data: Any) -> Verdicts | None:
        rows = json_rows(data, "assessments")
        if rows is None:
            return None
        verdicts: Verdicts = {}
        for row in rows:
            key = (json_text(row, "mcu_id") or "", json_text(row, "evidence_family") or "")
            verdict = json_text(row, "applicability") or ""
            if key[0] not in known or key[1] not in families or verdict not in values:
                raise FactsUnreadable()
            if verdicts.setdefault(key, verdict) != verdict:
                raise FactsUnreadable()
        return verdicts

    def keep(first: Verdicts, retry: Verdicts) -> None:
        for key, verdict in first.items():
            if retry.get(key) != verdict:
                raise StepVerdictChanged()

    return StepGuard(facts, keep)


class EvidenceFamilyApplicabilityAssessor:
    def __init__(self, runner: SemanticRunner, *, reask: StepReask | None = None) -> None:
        # ADR-056: ``reask`` is set only by the reference profile; None is unchanged.
        self.runner = runner
        self.reask = reask

    async def assess(
        self, *, idea: CanonicalIdeaRepresentation, mcus: Sequence[MCU]
    ) -> list[EvidenceFamilyAssessment]:
        spec = SemanticTaskSpec("assess_families", APPLICABILITY_VERSION, ApplicabilityProposal)
        context = [
            ContextBlock(label="idea", text=idea.model_dump_json()),
            ContextBlock(
                label="mcus", text="[" + ",".join(m.model_dump_json() for m in mcus) + "]"
            ),
        ]
        if self.reask is None:
            proposal = await self.runner.run(spec, APPLICABILITY, context)
            return _check(proposal, idea, mcus)
        _, result = await run_step_reask(
            self.reask,
            self.runner,
            spec,
            APPLICABILITY,
            context,
            check=lambda proposal: _check(proposal, idea, mcus),
            notes=FAMILY_NOTES,
            judge="family applicability check",
            scope="all_mcus",
            guard=_keep_applicability(mcus),
            # ADR-074: name the rows at fault (positions, enums, fixed phrases only).
            detail=lambda proposal, message: describe_faults(
                matrix_faults(message, proposal.assessments, mcus), MATRIX_RULE
            ),
        )
        return result


def _check(
    proposal: ApplicabilityProposal, idea: CanonicalIdeaRepresentation, mcus: Sequence[MCU]
) -> list[EvidenceFamilyAssessment]:
    expected = {(m.mcu_id, family) for m in mcus for family in EvidenceFamily}
    actual = [(a.mcu_id, a.evidence_family) for a in proposal.assessments]
    if len(actual) != len(set(actual)) or set(actual) != expected:
        raise ValueError("applicability must assess all families exactly once per known MCU")
    by_id = {m.mcu_id: m for m in mcus}
    result: list[EvidenceFamilyAssessment] = []
    for row in proposal.assessments:
        data = row.model_dump(exclude={"exclusion_basis", "exclusion_support"})
        mcu = by_id[row.mcu_id]
        if row.applicability == FamilyApplicability.NOT_APPLICABLE:
            supported = (
                row.exclusion_basis == "SEMANTIC_INCOMPATIBILITY"
                and bool(row.exclusion_support)
                and all(quote in idea.original_input for quote in row.exclusion_support)
                and bool(mcu.features or mcu.relationships or mcu.mechanism)
            )
            if not supported:
                data.update(
                    applicability=FamilyApplicability.UNRESOLVED,
                    exclusion_reason=None,
                    limitations=(
                        *row.limitations,
                        "Exclusion lacks grounded semantic support; "
                        "applicability remains unresolved",
                    ),
                )
        result.append(EvidenceFamilyAssessment.model_validate(data))
    return result
