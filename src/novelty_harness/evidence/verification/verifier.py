"""Blinded independent support verifier and its bounded context-retry loop.

The verifier is a separate stage from mapping and classification. Its only
input is the blinded verification input built from a support bundle, and its
only output is a support state for the claimed proposition. It cannot see a
novelty verdict, a proposed precedent class, a prosecutor/defender role, a
source-quality tier, a retrieval rank, a provider score, a user novelty claim
or report wording.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from novelty_harness.domain.base import utc_now
from novelty_harness.domain.enums import SupportVerificationState
from novelty_harness.evidence.context.expansion import (
    DEFAULT_WINDOW_CHARS,
    ContextCompleteness,
    expanded_bundle,
    inspect_passage_context,
)
from novelty_harness.evidence.context.selection import SupportEvidenceBundle
from novelty_harness.evidence.passages.models import PassageRecord
from novelty_harness.evidence.verification.gates import (
    PassageIntegrityError,
    VerificationValidationError,
    aggregate_verification,
    build_blinded_input,
    check_passage_integrity,
)
from novelty_harness.evidence.verification.models import (
    ContextExpansion,
    SupportVerification,
)
from novelty_harness.evidence.verification.prompts import (
    VERIFIER_INSTRUCTION,
    VERIFIER_PROMPT_VERSION,
    VERIFIER_REFERENCE_INSTRUCTION,
    VERIFIER_REFERENCE_PROMPT_VERSION,
    VerifierProposal,
    VerifierProposalV2,
)
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.reask import (
    FactsUnreadable,
    StepGuard,
    StepReask,
    StepVerdictChanged,
    json_rows,
    json_text,
    run_step_reask,
)
from novelty_harness.runtime.semantic.structured import (
    SemanticOutputValidationError,
    SemanticRunner,
    SemanticTaskSpec,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json

VERIFIER_TASK = "verify_support"

# ADR-056: exact native message -> fixed (category, note); the gates are unchanged.
_KEEP = " Keep the state of every commitment you already judged exactly as it was."
VERIFY_NOTES: Mapping[str, tuple[str, str]] = {
    "Verifier must judge every material commitment exactly once": (
        "VERIFY_COMMITMENT_COVERAGE",
        "Return exactly one judgment for every commitment_id in verification_input "
        "commitments and no other commitment_id." + _KEEP,
    ),
    "Each commitment must be judged at most once": (
        "VERIFY_DUPLICATE_JUDGMENT",
        "Judge each commitment_id exactly once." + _KEEP,
    ),
    "Verifier cited passages that were not supplied": (
        "VERIFY_PASSAGE_REFERENCE",
        "Cite only passage_id values present in verification_input passages." + _KEEP,
    ),
    "Evidential judgment must cite at least one supplied passage": (
        "VERIFY_PASSAGE_REQUIRED",
        "Every SUPPORTED, PARTIALLY_SUPPORTED or CONTRADICTED judgment cites at least one "
        "supplied passage_id that shows it." + _KEEP,
    ),
    "PARTIALLY_SUPPORTED requires the supported subset and the unsupported remainder": (
        "VERIFY_PARTIAL_FIELDS",
        "A PARTIALLY_SUPPORTED judgment sets both supported_subset (what the passages "
        "entail) and unsupported_remainder (what they do not)." + _KEEP,
    ),
    "Scoped support fields belong only to PARTIALLY_SUPPORTED judgments": (
        "VERIFY_PARTIAL_FIELDS_SCOPE",
        "Leave supported_subset and unsupported_remainder null on every judgment that is "
        "not PARTIALLY_SUPPORTED." + _KEEP,
    ),
}
# Application binding, not a model slip.
VERIFY_TERMINAL = frozenset({"Blinded input does not match the support claim"})


_STATES = frozenset(
    {"SUPPORTED", "PARTIALLY_SUPPORTED", "NOT_SUPPORTED", "CONTRADICTED", "INSUFFICIENT"}
)


def _verifier_states(known: frozenset[str]) -> Callable[[Any], dict[str, str] | None]:
    def facts(data: Any) -> dict[str, str] | None:
        rows = json_rows(data, "judgments")
        if rows is None:
            return None
        states: dict[str, str] = {}
        for row in rows:
            commitment = json_text(row, "commitment_id") or ""
            state = json_text(row, "state") or ""
            # An ID that is not exactly a supplied commitment is not normalized: its
            # verdict cannot be attributed, so the step stops (second review).
            if state not in _STATES or commitment not in known:
                raise FactsUnreadable()
            if states.setdefault(commitment, state) != state:  # two verdicts: unclear
                raise FactsUnreadable()
        return states

    return facts


def _keep_verifier_states(first: dict[str, str], retry: dict[str, str]) -> None:
    """ADR-056 guard: every commitment judged first keeps its state (a downgrade
    would weaken prior-art support, the direction that favours novelty). Only
    missing commitments may be added; passages and partial fields may change.
    Facts are read from plain JSON, so validator-rejected answers are guarded too."""
    for commitment, state in first.items():
        if commitment in retry and retry[commitment] != state:
            raise StepVerdictChanged()


def _keep_states(known: frozenset[str]) -> StepGuard[dict[str, str]]:
    return StepGuard(_verifier_states(known), _keep_verifier_states)


# ADR-086: the one verifier check that is about the app's own input, not the answer.
_INPUT_CHECK = "Blinded input does not match the support claim"


def verifier_answer_rejected(error: BaseException) -> bool:
    """Whether ``error`` rejects the verifier's answer (a model-output rejection that
    Phase 6 records as FAILED_VERIFICATION) rather than the app's input or state.

    Only these are: a schema rejection of the answer (``INVALID``), a re-ask that
    changed a finding, a ``VerificationValidationError`` about the answer, or a plain
    ``ValueError`` whose text is one of the verifier's fixed rule messages. Passage
    integrity, provider failures, audit binding and every other error stay fatal."""
    if isinstance(error, SemanticOutputValidationError):
        return error.audit.validation_state == "INVALID"
    if type(error) is StepVerdictChanged:
        return True
    if isinstance(error, VerificationValidationError):
        return str(error) != _INPUT_CHECK
    return type(error) is ValueError and str(error) in VERIFY_NOTES


class IndependentSupportVerifier:
    """LLM-assisted, deterministically gated entailment judgment."""

    def __init__(
        self,
        runner: SemanticRunner,
        *,
        reask: StepReask | None = None,
        prompt_version: str = VERIFIER_PROMPT_VERSION,
    ) -> None:
        # ADR-056: ``reask`` and the v2 prompt are set only by the reference profile;
        # the defaults keep every request byte-identical.
        if prompt_version not in (VERIFIER_PROMPT_VERSION, VERIFIER_REFERENCE_PROMPT_VERSION):
            raise ValueError("unsupported verifier prompt version")
        self.runner = runner
        self.reask = reask
        self.prompt_version = prompt_version

    async def verify(
        self,
        bundle: SupportEvidenceBundle,
        *,
        clock: Callable[[], datetime] = utc_now,
    ) -> SupportVerification:
        check_passage_integrity(bundle)
        blinded = build_blinded_input(bundle)
        reference = self.prompt_version == VERIFIER_REFERENCE_PROMPT_VERSION
        spec: SemanticTaskSpec[VerifierProposal] = SemanticTaskSpec(
            VERIFIER_TASK,
            self.prompt_version,
            VerifierProposalV2 if reference else VerifierProposal,
        )
        instruction = VERIFIER_REFERENCE_INSTRUCTION if reference else VERIFIER_INSTRUCTION
        context = [
            ContextBlock(
                label="verification_input",
                text=canonical_json(blinded.model_dump(mode="json")),
            )
        ]
        if self.reask is None:
            proposal = await self.runner.run(spec, instruction, context)
            return aggregate_verification(
                bundle=bundle, blinded=blinded, proposal=proposal, clock=clock
            )
        _, verification = await run_step_reask(
            self.reask,
            self.runner,
            spec,
            instruction,
            context,
            check=lambda proposal: aggregate_verification(
                bundle=bundle, blinded=blinded, proposal=proposal, clock=clock
            ),
            notes=VERIFY_NOTES,
            judge="support verification gate",
            scope=bundle.claim.claim_id,
            guard=_keep_states(frozenset(c.commitment_id for c in blinded.commitments)),
            error_types=(ValueError, VerificationValidationError),
        )
        return verification


@dataclass(frozen=True, slots=True)
class ContextRetryResult:
    verification: SupportVerification
    expansions: tuple[ContextExpansion, ...]
    verification_attempts: int
    expansion_rounds: int
    context_completeness: ContextCompleteness
    context_reasons: tuple[str, ...]
    verified_bundle: SupportEvidenceBundle


def _bounded_verification(
    verification: SupportVerification,
    *,
    expansions: Sequence[ContextExpansion],
    completeness: ContextCompleteness,
    reasons: tuple[str, ...],
) -> SupportVerification:
    payload = verification.model_dump(mode="python")
    payload["context_expansions"] = len(expansions)
    payload["context_completeness"] = completeness.value
    if (
        completeness != ContextCompleteness.COMPLETE
        and verification.state == SupportVerificationState.SUPPORTED
    ):
        needed = tuple(dict.fromkeys((*verification.context_needed, *reasons)))
        for record in payload["commitment_states"]:
            if record["state"] in {"SUPPORTED", "PARTIALLY_SUPPORTED"}:
                record["state"] = "INSUFFICIENT"
                record["rationale"] += "; context boundary was not established"
                record["supported_subset"] = None
                record["unsupported_remainder"] = None
        payload["state"] = SupportVerificationState.INSUFFICIENT_CONTEXT
        payload["context_needed"] = needed
        payload["verification_id"] = "ver_" + canonical_hash(
            {
                "original_verification_id": verification.verification_id,
                "context_completeness": completeness.value,
                "context_needed": list(needed),
                "expansion_ids": [
                    item.window_passage.passage_id
                    for item in expansions
                    if item.window_passage is not None
                ],
            }
        )
    return SupportVerification.model_validate(payload)


async def verify_with_context_retry(
    verifier: IndependentSupportVerifier,
    bundle: SupportEvidenceBundle,
    *,
    available_passages: Sequence[PassageRecord],
    max_expansions: int = 2,
    window_chars: int = DEFAULT_WINDOW_CHARS,
    clock: Callable[[], datetime] = utc_now,
) -> ContextRetryResult:
    """Verify, then expand same-source context only for INSUFFICIENT_CONTEXT.

    ``NOT_SUPPORTED``, ``PARTIALLY_SUPPORTED`` and ``CONTRADICTED`` results are
    final: nothing is retried merely to obtain a preferred answer. Expansion is
    bounded; when no wider window exists the insufficient result stands.
    """

    if max_expansions < 0 or window_chars < 1:
        raise ValueError("Retry bounds must be non-negative and positive")
    check_passage_integrity(bundle)
    current = bundle
    expansions: list[ContextExpansion] = []
    rounds = 0
    completeness = ContextCompleteness.UNKNOWN
    reasons: tuple[str, ...] = ("Context precheck was not run within the expansion budget",)
    if max_expansions > 0:
        rounds = 1
        inspections = tuple(
            inspect_passage_context(
                passage,
                available_passages=available_passages,
                attempt=1,
                window_chars=window_chars,
                clock=clock,
            )
            for passage in bundle.passages
        )
        precheck = tuple(item for inspection in inspections for item in inspection.expansions)
        expansions.extend(precheck)
        statuses = {inspection.completeness for inspection in inspections}
        completeness = next(
            (
                status
                for status in (
                    ContextCompleteness.TRUNCATED,
                    ContextCompleteness.UNKNOWN,
                    ContextCompleteness.UNAVAILABLE,
                )
                if status in statuses
            ),
            ContextCompleteness.COMPLETE,
        )
        reasons = tuple(
            dict.fromkeys(
                inspection.reason
                for inspection in inspections
                if inspection.completeness != ContextCompleteness.COMPLETE
            )
        )
        if any(expansion.available for expansion in precheck):
            current = expanded_bundle(bundle, precheck, attempt=1, clock=clock)
    attempts = 0
    while True:
        attempts += 1
        verification = await verifier.verify(current, clock=clock)
        if verification.state != SupportVerificationState.INSUFFICIENT_CONTEXT:
            return ContextRetryResult(
                verification=_bounded_verification(
                    verification,
                    expansions=expansions,
                    completeness=completeness,
                    reasons=reasons,
                ),
                expansions=tuple(expansions),
                verification_attempts=attempts,
                expansion_rounds=rounds,
                context_completeness=completeness,
                context_reasons=reasons,
                verified_bundle=current,
            )
        if rounds >= max_expansions:
            return ContextRetryResult(
                verification=_bounded_verification(
                    verification,
                    expansions=expansions,
                    completeness=completeness,
                    reasons=reasons,
                ),
                expansions=tuple(expansions),
                verification_attempts=attempts,
                expansion_rounds=rounds,
                context_completeness=completeness,
                context_reasons=reasons,
                verified_bundle=current,
            )
        skip = {expansion.origin_passage_id for expansion in expansions}
        new_expansions = tuple(
            expansion
            for passage in current.passages
            if passage.passage_id not in skip and passage.locator.label != "context-window"
            for expansion in inspect_passage_context(
                passage,
                available_passages=available_passages,
                attempt=rounds + 1,
                window_chars=window_chars,
                clock=clock,
            ).expansions
        )
        expansions.extend(new_expansions)
        rounds += 1
        if not any(expansion.available for expansion in new_expansions):
            return ContextRetryResult(
                verification=_bounded_verification(
                    verification,
                    expansions=expansions,
                    completeness=completeness,
                    reasons=reasons,
                ),
                expansions=tuple(expansions),
                verification_attempts=attempts,
                expansion_rounds=rounds,
                context_completeness=completeness,
                context_reasons=reasons,
                verified_bundle=current,
            )
        current = expanded_bundle(current, new_expansions, attempt=rounds, clock=clock)


__all__ = [
    "ContextRetryResult",
    "IndependentSupportVerifier",
    "PassageIntegrityError",
    "SupportVerificationState",
    "VerificationValidationError",
    "VERIFIER_TASK",
    "verify_with_context_retry",
]
