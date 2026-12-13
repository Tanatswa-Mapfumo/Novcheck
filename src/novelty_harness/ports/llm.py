from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

from pydantic import JsonValue

from novelty_harness.ports.models import ContextBlock, LLMCallConfig, StructuredResult


@runtime_checkable
class LLMProvider(Protocol):
    @property
    def name(self) -> str: ...
    async def generate_structured(
        self,
        *,
        task: str,
        schema: dict[str, JsonValue],
        context: Sequence[ContextBlock],
        config: LLMCallConfig,
    ) -> StructuredResult: ...


UnreadableKind = Literal["OUTPUT_LIMIT", "UNPARSABLE", "OTHER"]


@dataclass(frozen=True, slots=True)
class UnreadableAnswer:
    """The text of a completed provider answer that could not be read (ADR-060).

    ``OUTPUT_LIMIT``: the answer was cut off at the per-call output limit;
    ``UNPARSABLE``: it finished but its text is not one JSON object; ``OTHER``: any
    other unreadable completion. The text never contains the provider credential.
    """

    request_hash: str
    finish_reason: str | None
    kind: UnreadableKind
    text: str


@runtime_checkable
class UnreadableAnswerSource(Protocol):
    """Optional: a provider that keeps unreadable answers for this run (ADR-060)."""

    def unreadable_answer(self, request_hash: str) -> UnreadableAnswer | None: ...
