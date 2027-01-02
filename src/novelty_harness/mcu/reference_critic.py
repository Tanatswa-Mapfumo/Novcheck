"""Independent scoped structural review; construction is never model-rewritten."""

import json
from collections.abc import Callable, Sequence
from typing import Any, Literal, get_args

from pydantic import JsonValue

from novelty_harness.domain.base import ContractModel
from novelty_harness.domain.idea import CanonicalIdeaRepresentation, NonBlankText
from novelty_harness.intake.excerpt_faults import EXCERPT_REASONS as SUPPORT_REASONS
from novelty_harness.intake.excerpt_faults import excerpt_fault as _excerpt_fault
from novelty_harness.mcu.alignment import DecompositionAlignment
from novelty_harness.mcu.critic import (
    STRUCTURAL_TESTS,
    ReconciliationProposal,
    StructuralTestResult,
    validate_criticism,
)
from novelty_harness.mcu.models import MCUDecomposition
from novelty_harness.mcu.prompts import CRITIC_VERSION
from novelty_harness.mcu.reconciliation import ReconciliationResult, derive_reconciliation_result
from novelty_harness.mcu.reference_models import (
    ReconciliationConstructionV1,
    ReconciliationPlanV1,
    ReferenceContract,
    ResolvedContextBindingV1,
)
from novelty_harness.mcu.reference_plan_faults import RULE as PLAN_FAULT_RULE
from novelty_harness.mcu.reference_plan_faults import plan_faults
from novelty_harness.mcu.reference_prompts import (
    REFERENCE_PLAN_INSTRUCTION,
    REFERENCE_PLAN_VERSION,
    REFERENCE_REVIEW_INSTRUCTION,
    REFERENCE_REVIEW_VERSION,
)
from novelty_harness.mcu.reference_reask import (
    PLAN_NOTES,
    REVIEW_NOTES,
    VERDICT_CHANGED,
    run_with_reask,
)
from novelty_harness.mcu.reference_reconciliation import construct_reconciliation
from novelty_harness.mcu.source_inventory import MCUSourceInventoryV1, build_source_inventory
from novelty_harness.ports.models import ContextBlock
from novelty_harness.runtime.semantic.fault_text import describe as describe_faults
from novelty_harness.runtime.semantic.reask import FactsUnreadable, json_rows, json_text
from novelty_harness.runtime.semantic.structured import (
    SemanticCallAudit,
    SemanticOutputValidationError,
    SemanticRunner,
    SemanticTaskSpec,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash


class ContextScopeJudgmentV1(ReferenceContract):
    binding_id: NonBlankText
    disposition: Literal["VALID", "INVALID", "UNKNOWN"]
    scope: Literal["GLOBAL", "TARGET"]
    target_ids: tuple[NonBlankText, ...]
    explanation: NonBlankText
    source_support: tuple[NonBlankText, ...] = ()


class StructuralReviewV2(ReferenceContract):
    prompt_version: Literal["mcu-structural-review-v3"] = "mcu-structural-review-v3"
    inventory_digest: NonBlankText
    plan_digest: NonBlankText
    construction_digest: NonBlankText
    structural_tests: tuple[StructuralTestResult, ...]
    context_binding_reviews: tuple[ContextScopeJudgmentV1, ...]
    unresolved_disagreements: tuple[NonBlankText, ...]


class ReferenceArtifactRefV1(ReferenceContract):
    name: NonBlankText
    digest: NonBlankText


class ReconciliationResultV2(ReconciliationResult):
    contract_kind: Literal["mcu-reconciliation-result-v2"] = "mcu-reconciliation-result-v2"
    prompt_version: NonBlankText = REFERENCE_REVIEW_VERSION
    inventory_digest: NonBlankText
    plan_digest: NonBlankText
    construction_digest: NonBlankText
    review_digest: NonBlankText
    context_bindings: tuple[ResolvedContextBindingV1, ...]
    artifact_refs: tuple[ReferenceArtifactRefV1, ...]
    source_audits: tuple[SemanticCallAudit, ...]


def reference_plan_context(
    inventory: MCUSourceInventoryV1, *, alignment_json: str
) -> tuple[ContextBlock, ...]:
    """Plan context; lists the CANDIDATE references the plan must resolve exactly once."""
    candidates = [r.ref_id for r in inventory.references if r.kind == "CANDIDATE"]
    return (
        ContextBlock(label="source_inventory", text=inventory.model_dump_json()),
        ContextBlock(label="alignment", text=alignment_json),
        ContextBlock(label="source_candidate_ref_ids", text=json.dumps(candidates)),
    )


def reference_review_context(
    idea: CanonicalIdeaRepresentation,
    left: MCUDecomposition,
    right: MCUDecomposition,
    alignment: DecompositionAlignment,
    plan: ReconciliationPlanV1,
    construction: ReconciliationConstructionV1,
) -> tuple[ContextBlock, ...]:
    return (
        ContextBlock(label="canonical_idea", text=idea.model_dump_json()),
        ContextBlock(label="decomposition_a", text=left.model_dump_json()),
        ContextBlock(label="decomposition_b", text=right.model_dump_json()),
        ContextBlock(label="alignment", text=alignment.model_dump_json()),
        ContextBlock(label="reference_plan", text=plan.model_dump_json()),
        ContextBlock(label="construction", text=construction.model_dump_json()),
        # The validator binds the review to canonical_hash(construction); that
        # digest is not inside the construction JSON, so show it verbatim.
        ContextBlock(label="construction_digest", text=canonical_hash(construction)),
        # Exact text every structural judgment's source_support must quote from.
        ContextBlock(label="original_input", text=idea.original_input),
    )


_REVIEW_SPEC = SemanticTaskSpec(
    "review_mcu_structure", REFERENCE_REVIEW_VERSION, StructuralReviewV2
)
_PLAN_SPEC = SemanticTaskSpec(
    "plan_mcu_reconciliation", REFERENCE_PLAN_VERSION, ReconciliationPlanV1
)


async def review_constructed_reconciliation(
    idea: CanonicalIdeaRepresentation,
    left: MCUDecomposition,
    right: MCUDecomposition,
    alignment: DecompositionAlignment,
    plan: ReconciliationPlanV1,
    construction: ReconciliationConstructionV1,
    *,
    runner: SemanticRunner,
) -> StructuralReviewV2:
    """Return a schema-valid proposal; native scope/conservation validation follows."""
    return await runner.run(
        _REVIEW_SPEC,
        REFERENCE_REVIEW_INSTRUCTION,
        reference_review_context(idea, left, right, alignment, plan, construction),
    )


def preserve_structural_verdicts(first: StructuralReviewV2, retry: StructuralReviewV2) -> None:
    """ADR-053 option (a): a review re-ask may add support, never change a verdict.

    Every structural test of the rejected first proposal, including ``passed=None``,
    must reappear in the re-ask with identical ``passed`` and ``severity``.
    """
    if not structural_verdicts_kept(
        [(t.test_name, t.passed, t.severity) for t in first.structural_tests],
        [(t.test_name, t.passed, t.severity) for t in retry.structural_tests],
    ):
        raise ValueError(VERDICT_CHANGED)


# (test_name, passed, severity): what ``preserve_structural_verdicts`` compares.
StructuralVerdict = tuple[str, bool | None, str]
_TEST_NAMES = frozenset(get_args(StructuralTestResult.model_fields["test_name"].annotation))
_SEVERITIES = frozenset(get_args(StructuralTestResult.model_fields["severity"].annotation))


def structural_verdicts_kept(
    first: Sequence[StructuralVerdict], retry: Sequence[StructuralVerdict]
) -> bool:
    """Every first structural test reappears exactly once with the same verdict."""
    again: dict[str, list[tuple[bool | None, str]]] = {}
    for name, passed, severity in retry:
        again.setdefault(name, []).append((passed, severity))
    return all(again.get(name) == [(passed, severity)] for name, passed, severity in first)


def merge_structural_verdicts(
    pinned: dict[str, tuple[bool | None, str]], facts: Sequence[StructuralVerdict]
) -> bool:
    """Add an answer's verdicts to ``pinned``; ``False`` if any test was judged
    differently before (``pinned`` is then left unchanged). An empty list adds nothing."""
    for name, passed, severity in facts:
        if pinned.get(name, (passed, severity)) != (passed, severity):
            return False
    for name, passed, severity in facts:
        pinned[name] = (passed, severity)
    return True


def structural_verdict_facts(data: Any) -> list[StructuralVerdict] | None:
    """ADR-056 amendment: the structural verdicts of an answer, read from plain JSON.

    ``None`` only for a wrong top-level shape (not an object, or ``structural_tests``
    missing or not a list). ``FactsUnreadable`` when a verdict cannot be read: a row
    that is not an object, an unknown test name or severity, ``passed`` missing or not
    a boolean/null, or one test judged two different ways. Names are never normalized.
    """
    rows = json_rows(data, "structural_tests")
    if rows is None:
        return None
    facts: list[StructuralVerdict] = []
    seen: dict[str, StructuralVerdict] = {}
    for row in rows:
        name = json_text(row, "test_name") or ""
        severity = json_text(row, "severity") or ""
        passed: Any = row.get("passed", "<missing>")
        if name not in _TEST_NAMES or severity not in _SEVERITIES:
            raise FactsUnreadable()
        if passed is not None and not isinstance(passed, bool):
            raise FactsUnreadable()
        fact: StructuralVerdict = (name, passed, severity)
        if seen.setdefault(name, fact) != fact:
            raise FactsUnreadable()
        facts.append(fact)
    return facts


SUPPORT_MESSAGE = "meaning-level structural judgment requires input support"

SUPPORT_RULE = (
    " Each excerpt must be one unbroken span of original_input, copied character for "
    "character; the whole input, or any one sentence of it copied exactly, is always a valid "
    "excerpt."
)


def structural_support_faults(
    review: StructuralReviewV2, original: str
) -> tuple[tuple[str, str], ...]:
    """(test_name, reason key) for every definite test the support check rejects, in
    the review's order; the first failing excerpt's reason per test."""
    faults: list[tuple[str, str]] = []
    for test in review.structural_tests:
        if test.passed is None:
            continue
        if not test.source_support:
            faults.append((test.test_name, "NO_EXCERPT"))
            continue
        reason = next(
            (r for r in (_excerpt_fault(e, original) for e in test.source_support) if r), None
        )
        if reason is not None:
            faults.append((test.test_name, reason))
    return tuple(faults)


def structural_support_detail(original: str) -> Callable[[StructuralReviewV2, str], str]:
    """The ADR-073 detail of the REVIEW_STRUCTURAL_SUPPORT re-ask: the failing tests
    and fixed reasons, then the span rule. Empty for any other rejection."""

    def detail(review: StructuralReviewV2, message: str) -> str:
        if message != SUPPORT_MESSAGE:
            return ""
        faults = structural_support_faults(review, original)
        if not faults:
            return ""
        named = "; ".join(f"{name}: {SUPPORT_REASONS[reason]}" for name, reason in faults)
        return f" Tests at fault: {named}." + SUPPORT_RULE

    return detail


DIGEST_MESSAGE = "structural review is bound to foreign source/plan/construction"
BINDING_MESSAGE = "every context binding requires exactly one independent scope judgment"
TEST_INVENTORY_MESSAGE = "all six structural tests required exactly once"
TEST_REFERENCE_MESSAGE = "invalid structural test MCU reference"
REVIEW_FAULT_RULE = " Change only these items; keep every structural test verdict unchanged."


def review_faults(
    message: str, review: StructuralReviewV2, construction: ReconciliationConstructionV1
) -> tuple[str, ...]:
    """ADR-075 rank 10: the copy-from-context items a review check rejected, by field
    name, position and test name (a fixed enum), never a digest, ID or excerpt."""
    found: list[str] = []
    if message == DIGEST_MESSAGE:
        for field, ok in (
            ("inventory_digest", review.inventory_digest == construction.inventory_digest),
            ("plan_digest", review.plan_digest == construction.plan_digest),
            ("construction_digest", review.construction_digest == canonical_hash(construction)),
        ):
            if not ok:
                found.append(f"{field}: not copied exactly from the context")
    elif message == BINDING_MESSAGE:
        expected = [b.binding_id for b in construction.context_bindings]
        seen: dict[str, int] = {}
        for k, judgment in enumerate(review.context_binding_reviews):
            if judgment.binding_id not in expected:
                found.append(
                    f"context_binding_reviews[{k}]: its binding_id is not in the construction"
                )
            elif judgment.binding_id in seen:
                found.append(
                    f"context_binding_reviews[{k}]: repeats context_binding_reviews"
                    f"[{seen[judgment.binding_id]}]"
                )
            else:
                seen[judgment.binding_id] = k
        found.extend(
            f"context_bindings[{i}] of the construction: no review entry"
            for i, identity in enumerate(expected)
            if identity not in seen
        )
    elif message == TEST_INVENTORY_MESSAGE:
        names = [t.test_name for t in review.structural_tests]
        found.extend(f"{name}: missing" for name in STRUCTURAL_TESTS if name not in names)
        found.extend(
            f"{name}: listed {names.count(name)} times"
            for name in STRUCTURAL_TESTS
            if names.count(name) > 1
        )
        found.extend(
            f"structural_tests[{k}]: not one of the six tests"
            for k, name in enumerate(names)
            if name not in STRUCTURAL_TESTS
        )
    elif message == TEST_REFERENCE_MESSAGE:
        outputs = {c.mcu.mcu_id for c in construction.candidates}
        for k, test in enumerate(review.structural_tests):
            for j, mcu_id in enumerate(test.mcu_ids):
                if mcu_id not in outputs:
                    found.append(
                        f"structural_tests[{k}].mcu_ids[{j}]: not an MCU ID of the construction"
                    )
                elif mcu_id in test.mcu_ids[:j]:
                    found.append(f"structural_tests[{k}].mcu_ids[{j}]: repeated")
    return tuple(found)


def review_detail(
    original: str, construction: ReconciliationConstructionV1
) -> Callable[[StructuralReviewV2, str], str]:
    """ADR-073 support detail, plus the ADR-075 rank 10 items for the other notes."""
    support = structural_support_detail(original)

    def detail(review: StructuralReviewV2, message: str) -> str:
        if message == SUPPORT_MESSAGE:
            return support(review, message)
        return describe_faults(review_faults(message, review, construction), REVIEW_FAULT_RULE)

    return detail


def _validate_review(
    idea: CanonicalIdeaRepresentation,
    left: MCUDecomposition,
    right: MCUDecomposition,
    construction: ReconciliationConstructionV1,
    review: StructuralReviewV2,
) -> ReconciliationProposal:
    if (
        review.inventory_digest != construction.inventory_digest
        or review.plan_digest != construction.plan_digest
        or review.construction_digest != canonical_hash(construction)
    ):
        raise ValueError("structural review is bound to foreign source/plan/construction")
    expected = {b.binding_id: b for b in construction.context_bindings}
    supplied = {j.binding_id: j for j in review.context_binding_reviews}
    if len(supplied) != len(review.context_binding_reviews) or set(supplied) != set(expected):
        raise ValueError("every context binding requires exactly one independent scope judgment")
    for identity, binding in expected.items():
        judgment = supplied[identity]
        if (
            judgment.disposition != "VALID"
            or judgment.scope != binding.scope
            or judgment.target_ids != binding.target_ids
            or not judgment.source_support
            or any(s not in idea.original_input for s in judgment.source_support)
            or not any(binding.source_value in excerpt for excerpt in judgment.source_support)
        ):
            raise ValueError(
                "context applicability/scope is unresolved; do not publish context-only graph"
            )
    # This newly constructed view reuses unchanged native conservation/tests.
    # It is not a legacy model response, nor an edited saved failed proposal.
    proposal = ReconciliationProposal(
        prompt_version=CRITIC_VERSION,
        candidates=construction.candidates,
        combinations=construction.combinations,
        resolutions=construction.resolutions,
        structural_tests=review.structural_tests,
        unresolved_disagreements=tuple(
            dict.fromkeys(
                (*construction.plan.unresolved_disagreements, *review.unresolved_disagreements)
            )
        ),
    )
    validate_criticism(proposal, idea, left, right)
    return proposal


async def reconcile_reference_decompositions(
    idea: CanonicalIdeaRepresentation,
    left: MCUDecomposition,
    right: MCUDecomposition,
    alignment: DecompositionAlignment,
    *,
    runner: SemanticRunner,
    on_artifact: Callable[[str, ContractModel], None] | None = None,
    combination_links_rule5: bool = False,
    review_lists: bool = False,
    plan_pairs: bool = False,
) -> ReconciliationResultV2:
    """Build mechanically first, then independently review with no gate waiver.

    The optional sink preserves actual partial proposals before rejection; it has
    no provider or graph-rewrite authority. Persisted refs bind these same bytes.
    """
    artifacts: list[ReferenceArtifactRefV1] = []

    def emit(name: str, value: ContractModel) -> None:
        artifacts.append(ReferenceArtifactRefV1(name=name, digest=canonical_hash(value)))
        if on_artifact is not None:
            on_artifact(name, value)

    start = len(runner.audits)
    inventory = build_source_inventory(idea, left, right)
    emit("mcu_source_inventory_v1.json", inventory)

    def emitter(name: str) -> Callable[[ContractModel, bool], None]:
        # A re-asked first proposal keeps its own artifact; the last one keeps the
        # canonical name, exactly as before when no re-ask happens.
        def sink(value: ContractModel, final: bool) -> None:
            emit(name if final else name.replace(".json", ".rejected-1.json"), value)

        return sink

    # ADR-170: with the rule, the accepted first plan is emitted only once it is known
    # whether a second plan replaces it (a rejected first proposal is emitted as before).
    plan_sink = emitter("mcu_reconciliation_plan_v1.json")

    held: list[ReconciliationPlanV1] = []

    def held_plan(value: ReconciliationPlanV1, final: bool) -> None:
        if final:
            held.append(value)
        else:
            plan_sink(value, final)

    # ADR-053: the constructor and validator stay the only judges; one re-ask each.
    try:
        plan, construction = await run_with_reask(
            runner,
            _PLAN_SPEC,
            REFERENCE_PLAN_INSTRUCTION,
            reference_plan_context(inventory, alignment_json=alignment.model_dump_json()),
            check=lambda proposal: construct_reconciliation(idea, inventory, proposal),
            notes=PLAN_NOTES,
            judge="constructor",
            on_proposal=held_plan if plan_pairs else plan_sink,
            # ADR-074: the plan items at fault, by position or inventory reference ID.
            detail=lambda proposal, message: describe_faults(
                plan_faults(message, idea, inventory, proposal), PLAN_FAULT_RULE
            ),
        )
    except Exception:
        # ADR-170, review M1: a final proposal refused for good keeps its artifact
        # (nothing is held with the rule off).
        for value in held:
            plan_sink(value, True)
        raise
    if plan_pairs:  # ADR-170 (research rule plan-named-subsumes-v1)
        first = plan
        try:
            plan, construction = await _plan_pairs(
                runner, idea, inventory, alignment, plan, construction, emit
            )
        except Exception:
            # Review of the fixes: a step that ends on the re-ask (a provider failure)
            # still leaves the first plan and its construction, as with the rule off.
            emit("mcu_reconciliation_plan_v1.json", first)
            emit("mcu_reconciliation_construction_v1.json", construction)
            raise
        if plan is not first:
            emit("mcu_reconciliation_plan_v1.before-pairs.json", first)
        emit("mcu_reconciliation_plan_v1.json", plan)
    emit("mcu_reconciliation_construction_v1.json", construction)
    if review_lists:  # ADR-148 (research rule review-failed-parts-v1)
        review, native = await _review_with_lists(
            runner, idea, left, right, alignment, plan, construction, emitter
        )
    else:
        review, native = await _review(
            runner, idea, left, right, alignment, plan, construction, emitter
        )
    common = derive_reconciliation_result(
        left, right, alignment, native, combination_links_rule5=combination_links_rule5
    )
    return ReconciliationResultV2.model_validate(
        {
            **common.model_dump(),
            "prompt_version": review.prompt_version,  # ADR-148: the lists version when selected
            "inventory_digest": construction.inventory_digest,
            "plan_digest": construction.plan_digest,
            "construction_digest": canonical_hash(construction),
            "review_digest": canonical_hash(review),
            "context_bindings": construction.context_bindings,
            "artifact_refs": tuple(artifacts),
            "source_audits": runner.audits[start:],
        }
    )


async def _review(
    runner: SemanticRunner,
    idea: CanonicalIdeaRepresentation,
    left: MCUDecomposition,
    right: MCUDecomposition,
    alignment: DecompositionAlignment,
    plan: ReconciliationPlanV1,
    construction: ReconciliationConstructionV1,
    emitter: Callable[[str], Callable[[ContractModel, bool], None]],
) -> tuple[StructuralReviewV2, ReconciliationProposal]:
    """The structure review as before ADR-148 (moved unchanged)."""
    return await run_with_reask(
        runner,
        _REVIEW_SPEC,
        REFERENCE_REVIEW_INSTRUCTION,
        reference_review_context(idea, left, right, alignment, plan, construction),
        check=lambda proposal: _validate_review(idea, left, right, construction, proposal),
        notes=REVIEW_NOTES,
        judge="validator",
        on_proposal=emitter("mcu_structural_review_v2.json"),
        guard=preserve_structural_verdicts,
        # ADR-056 amendment (review F2): every review re-ask keeps every verdict. This
        # replaces ADR-053 option (a), which guarded only the missing-evidence re-ask;
        # the owner's approvals make no category exception. Reference profile only.
        guard_categories=frozenset(category for category, _ in REVIEW_NOTES.values()),
        detail=review_detail(idea.original_input, construction),
    )


async def _review_with_lists(
    runner: SemanticRunner,
    idea: CanonicalIdeaRepresentation,
    left: MCUDecomposition,
    right: MCUDecomposition,
    alignment: DecompositionAlignment,
    plan: ReconciliationPlanV1,
    construction: ReconciliationConstructionV1,
    emitter: Callable[[str], Callable[[ContractModel, bool], None]],
) -> tuple[StructuralReviewV2, ReconciliationProposal]:
    """ADR-148: the review answers one named list per test; every check, guard, note
    and record reads the native view with ``passed`` derived from the lists."""
    from novelty_harness.mcu.review_lists import (
        REFERENCE_REVIEW_LISTS_INSTRUCTION,
        REVIEW_LISTS_NOTES,
        REVIEW_LISTS_VERSION,
        StructuralReviewListsV1,
        listed_view,
        preserve_listed_verdicts,
    )

    spec = SemanticTaskSpec("review_mcu_structure", REVIEW_LISTS_VERSION, StructuralReviewListsV1)
    sink = emitter("mcu_structural_review_v2.json")
    detail = review_detail(idea.original_input, construction)
    answer, native = await run_with_reask(
        runner,
        spec,
        REFERENCE_REVIEW_LISTS_INSTRUCTION,
        reference_review_context(idea, left, right, alignment, plan, construction),
        check=lambda proposal: _validate_review(
            idea, left, right, construction, listed_view(proposal)
        ),
        notes=REVIEW_LISTS_NOTES,
        judge="validator",
        on_proposal=lambda value, final: sink(listed_view(value), final),
        guard=lambda first, retry: preserve_listed_verdicts(
            first, retry, frozenset(c.mcu.mcu_id for c in construction.candidates)
        ),
        guard_categories=frozenset(category for category, _ in REVIEW_NOTES.values()),
        detail=lambda proposal, message: detail(listed_view(proposal), message),
    )
    return listed_view(answer), native


async def _plan_pairs(
    runner: SemanticRunner,
    idea: CanonicalIdeaRepresentation,
    inventory: MCUSourceInventoryV1,
    alignment: DecompositionAlignment,
    plan: ReconciliationPlanV1,
    construction: ReconciliationConstructionV1,
    emit: Callable[[str, ContractModel], None],
) -> tuple[ReconciliationPlanV1, ReconciliationConstructionV1]:
    """ADR-170: ONE plan re-ask naming the pairs; the first plan stands unless the
    answer is read and passes ``check_pairs``. No pair named: no call, no record."""
    from novelty_harness.mcu.plan_pairs import (
        PLAN_PAIRS_ARTIFACT,
        PLAN_PAIRS_INSTRUCTION,
        PLAN_PAIRS_VERSION,
        PairsRefused,
        PlanPairsRecordV1,
        ReconciliationPlanPairsV1,
        check_pairs,
        named_pairs,
        not_carried,
        pairs_context,
    )

    named = named_pairs(alignment, inventory, plan)
    if not named:
        return plan, construction
    spec = SemanticTaskSpec(
        "plan_mcu_reconciliation", PLAN_PAIRS_VERSION, ReconciliationPlanPairsV1
    )
    base = reference_plan_context(inventory, alignment_json=alignment.model_dump_json())
    try:
        answer = await runner.run(
            spec,
            REFERENCE_PLAN_INSTRUCTION + "\n" + PLAN_PAIRS_INSTRUCTION,
            pairs_context(base, plan, named),
        )
    except SemanticOutputValidationError as error:
        # Only an answer that could not be read leaves the first plan standing; a
        # provider failure (budget, credential reflection, time limit, transport) ends
        # the run as on every step (the separate review, H1).
        if error.audit.validation_state != "INVALID":
            # The Mac's read A10-F1: the record says the re-ask was made and what was
            # named, then the step ends as on every step.
            emit(PLAN_PAIRS_ARTIFACT, PlanPairsRecordV1(named=named, outcome="PROVIDER_FAILURE"))
            raise
        emit(PLAN_PAIRS_ARTIFACT, PlanPairsRecordV1(named=named, outcome="ANSWER_UNREADABLE"))
        return plan, construction
    try:
        second = check_pairs(idea, inventory, plan, answer, named)
    except PairsRefused as refused:
        record = PlanPairsRecordV1(
            named=named,
            outcome="ANSWER_REFUSED",
            refusal=str(refused),
            decisions=answer.pair_decisions,
        )
        emit(PLAN_PAIRS_ARTIFACT, record)
        return plan, construction
    emit(
        PLAN_PAIRS_ARTIFACT,
        PlanPairsRecordV1(
            named=named,
            outcome="ACCEPTED",
            decisions=answer.pair_decisions,
            not_carried=not_carried(plan, answer.plan, named),
        ),
    )
    return answer.plan, second


def parse_reconciliation_result(document: str) -> ReconciliationResult:
    data: JsonValue = json.loads(document)
    if not isinstance(data, dict):
        raise ValueError("reconciliation result must be a versioned object")
    version = data.get("contract_kind")
    if version is None:
        return ReconciliationResult.model_validate_json(document, strict=True)
    if version == "mcu-reconciliation-result-v2":
        return ReconciliationResultV2.model_validate_json(document, strict=True)
    raise ValueError("unsupported reconciliation result version")
