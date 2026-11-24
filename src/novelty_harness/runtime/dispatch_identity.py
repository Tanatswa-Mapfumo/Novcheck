"""Task-local application identity, kept outside every model prompt/configuration."""

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Literal

from novelty_harness.adjudication.batch_models import RoleBatchAttemptV1
from novelty_harness.ports.execution_budget import BatchDispatchJournalPort, BudgetRecord


class ModelDispatchIntentV1(BudgetRecord):
    contract_kind: Literal["model-dispatch-intent-v1"] = "model-dispatch-intent-v1"
    attempt: RoleBatchAttemptV1

    @classmethod
    def from_attempt(cls, attempt: RoleBatchAttemptV1) -> "ModelDispatchIntentV1":
        # Copying a shape grants nothing: the native journal revalidates its row
        # immediately before the actual dispatch boundary.
        exact = RoleBatchAttemptV1.model_validate_json(attempt.model_dump_json(), strict=True)
        return cls(attempt=exact)


@dataclass(frozen=True, slots=True)
class DispatchBinding:
    intent: ModelDispatchIntentV1
    journal: BatchDispatchJournalPort


_BINDING: ContextVar[DispatchBinding | None] = ContextVar("novcheck_model_dispatch", default=None)


@contextmanager
def bind_dispatch_intent(
    intent: ModelDispatchIntentV1, *, journal: BatchDispatchJournalPort
) -> Generator[None, None, None]:
    exact = ModelDispatchIntentV1.model_validate_json(intent.model_dump_json(), strict=True)
    token = _BINDING.set(DispatchBinding(exact, journal))
    try:
        yield
    finally:
        _BINDING.reset(token)


def current_dispatch_intent() -> ModelDispatchIntentV1 | None:
    bound = _BINDING.get()
    return bound.intent if bound is not None else None


def current_dispatch_journal() -> BatchDispatchJournalPort | None:
    bound = _BINDING.get()
    return bound.journal if bound is not None else None
