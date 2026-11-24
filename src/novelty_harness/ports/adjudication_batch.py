"""Same-role batch proposal ports; completion wrappers are application-owned."""

from typing import Protocol

from pydantic import JsonValue

from novelty_harness.adjudication.batch_models import (
    BatchDefenseResponseV1,
    BatchProsecutionResponseV1,
    RoleBatchAttemptOutcomeV1,
    RoleBatchAttemptV1,
)
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.ports.execution_budget import BudgetRecord


class CompletedProsecutionBatchV1(BudgetRecord):
    response: BatchProsecutionResponseV1
    outcome: RoleBatchAttemptOutcomeV1


class CompletedDefenseBatchV1(BudgetRecord):
    response: BatchDefenseResponseV1
    outcome: RoleBatchAttemptOutcomeV1


class BatchProsecutionPort(Protocol):
    @property
    def execution_configuration(self) -> dict[str, JsonValue]: ...

    async def propose(
        self,
        packet: AdjudicationCasePacket,
        *,
        target_ids: tuple[str, ...],
        attempt: RoleBatchAttemptV1,
    ) -> CompletedProsecutionBatchV1: ...


class BatchDefensePort(Protocol):
    @property
    def execution_configuration(self) -> dict[str, JsonValue]: ...

    async def propose(
        self,
        packet: AdjudicationCasePacket,
        *,
        target_ids: tuple[str, ...],
        attempt: RoleBatchAttemptV1,
    ) -> CompletedDefenseBatchV1: ...
