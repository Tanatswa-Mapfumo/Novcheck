"""Provider-neutral application ports for Phase 7 semantic proposals."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, Protocol

from novelty_harness.adjudication.context import SealedAssessmentContext
from novelty_harness.adjudication.judge import JudgeFinding
from novelty_harness.adjudication.needs import (
    ResearchEscalationBudget,
    ResearchEscalationOutcome,
    ResearchGapRequest,
)
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.roles import (
    DefenseCase,
    Dispute,
    ProsecutionCase,
    RebuttalCase,
    RoleArgument,
)
from novelty_harness.ports.adjudication_batch import BatchDefensePort, BatchProsecutionPort
from novelty_harness.ports.execution_budget import (
    BatchExecutionBudgetPort,
    BatchPartitionPolicyV1,
    ExecutionBudgetPlanSink,
)
from novelty_harness.runtime.tracing.sinks import TraceSink

if TYPE_CHECKING:
    from novelty_harness.adjudication.repository import Phase7AdjudicationRepository


class ProsecutionPort(Protocol):
    async def propose(self, packet: AdjudicationCasePacket) -> ProsecutionCase: ...


class DefensePort(Protocol):
    async def propose(self, packet: AdjudicationCasePacket) -> DefenseCase: ...


class RebuttalPort(Protocol):
    async def propose(
        self,
        packet: AdjudicationCasePacket,
        disputed_ids: tuple[str, ...],
        other_case: ProsecutionCase | DefenseCase,
        *,
        disputes: tuple[Dispute, ...] = (),
    ) -> RebuttalCase: ...


class EvidenceJudgePort(Protocol):
    @property
    def model_config_id(self) -> str: ...

    async def judge(
        self,
        packet: AdjudicationCasePacket,
        arguments: tuple[RoleArgument, ...],
        *,
        order: tuple[str, str],
        rubric_version: str,
    ) -> JudgeFinding: ...


class ResearchEscalationPort(Protocol):
    async def execute(
        self, request: ResearchGapRequest, context: SealedAssessmentContext
    ) -> ResearchEscalationOutcome: ...


@dataclass(frozen=True, slots=True)
class Phase7TargetRoles:
    prosecutor: ProsecutionPort
    defender: DefensePort


def _empty_target_roles() -> Mapping[str, Phase7TargetRoles]:
    return {}


@dataclass(frozen=True, slots=True)
class Phase7BatchRoles:
    prosecutor: BatchProsecutionPort
    defender: BatchDefensePort
    partition: BatchPartitionPolicyV1
    budget: BatchExecutionBudgetPort


class Phase7BatchRolesFactory(Protocol):
    def bind(
        self, *, repository: "Phase7AdjudicationRepository", packet: AdjudicationCasePacket
    ) -> Phase7BatchRoles: ...


@dataclass(frozen=True, slots=True)
class Phase7Ports:
    prosecutor: ProsecutionPort
    defender: DefensePort
    prosecutor_rebuttal: RebuttalPort
    defender_rebuttal: RebuttalPort
    judge: EvidenceJudgePort
    research_escalation: ResearchEscalationPort | None = None
    research_budget: ResearchEscalationBudget | None = None
    trace_sink: TraceSink | None = None
    alternate_judge: EvidenceJudgePort | None = None
    target_roles: Mapping[str, Phase7TargetRoles] = field(default_factory=_empty_target_roles)
    batch_roles: Phase7BatchRoles | None = None
    batch_roles_factory: Phase7BatchRolesFactory | None = None
    execution_budget: ExecutionBudgetPlanSink | None = None
    # ADR-121: "scoped-v1" seals the run's own disagreement scope (g0) into the Phase 7
    # manifest; the default "every-target" leaves the manifest as before.
    disagreement_scope: Literal["every-target", "scoped-v1"] = "every-target"
    # ADR-125 onward: research verdict rules sealed with that scope (scoped-v1 only).
    verdict_rules: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (
            sum(
                (
                    self.batch_roles is not None,
                    self.batch_roles_factory is not None,
                    bool(self.target_roles),
                )
            )
            > 1
        ):
            raise ValueError(
                "Batch factory, direct batch and target-role composition cannot be mixed"
            )
        if self.verdict_rules and self.disagreement_scope != "scoped-v1":
            raise ValueError("research verdict rules need the scoped disagreement rule")
        if {"general-note-new-only-v1", "general-note-new-only-v2"} <= set(self.verdict_rules):
            raise ValueError("verdict rules name both versions of the general-note rule")
        if {"stated-unknown-limits-v1", "stated-unknown-limits-v2"} <= set(self.verdict_rules):
            raise ValueError("verdict rules name both versions of the stated-unknown rule")
        if (
            "link-differences-to-combination-v1" in self.verdict_rules
            and "combination-statement-v1" not in self.verdict_rules
        ):
            raise ValueError("link-differences-to-combination-v1 needs combination-statement-v1")
        if (
            "direct-match-thin-description-v1" in self.verdict_rules
            and "typed-parts-v1" not in self.verdict_rules
        ):
            raise ValueError("direct-match-thin-description-v1 needs typed-parts-v1")
        if (
            "settled-partner-separate-v1" in self.verdict_rules
            and "call-confirmed-v2" not in self.verdict_rules
        ):
            raise ValueError("settled-partner-separate-v1 needs call-confirmed-v2")
        if (
            "align-contained-unmatched-v1" in self.verdict_rules
            and "call-confirmed-v2" not in self.verdict_rules
        ):
            raise ValueError("align-contained-unmatched-v1 needs call-confirmed-v2")
        object.__setattr__(self, "target_roles", MappingProxyType(dict(self.target_roles)))
