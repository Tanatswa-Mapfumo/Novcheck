"""ADR-053: at most one fixed-note re-ask for the reference plan and review steps."""

import ast
import json
from pathlib import Path

import pytest

from novelty_harness.domain.idea import CanonicalIdeaRepresentation
from novelty_harness.mcu.alignment import align_decompositions
from novelty_harness.mcu.reference_models import MCUSourceInventoryV1, ReconciliationPlanV1
from novelty_harness.mcu.reference_reconciliation import construct_reconciliation
from novelty_harness.ports.retrieval_audit import BudgetExhausted
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.reference_batch import reference_inputs
from tests.unit.mcu.test_reference_understanding import ReferenceLLM, merged_fixture_plan

FOREIGN = "plan belongs to a foreign inventory"
DIGEST = "structural review is bound to foreign source/plan/construction"
SRC = Path(__file__).parents[3] / "src" / "novelty_harness" / "mcu"


def reask():
    from novelty_harness.mcu import reference_reask

    return reference_reask


def plan_sequence(*failures):
    """Each entry is None (valid plan) or a mutation applied to that attempt's plan."""
    pending = list(failures)

    def factory(inventory):
        plan = merged_fixture_plan(inventory)
        change = pending.pop(0) if pending else None
        if change is not None:
            change(plan)
        return plan

    return factory


def foreign(plan):
    plan["inventory_id"] = "foreign"


def review_sequence(*failures):
    pending = list(failures)

    def change(data):
        mutate = pending.pop(0) if pending else None
        if mutate is not None:
            mutate(data)

    return change


def bad_digest(data):
    data["construction_digest"] = "not-the-digest"


def calls(provider, task):
    return [r for r in provider.requests if r[0] == task]


def instruction(request):
    block = request[2][0]
    assert block.trusted_instruction
    return block.text


def rows(path):
    file = path / "recovery-attempts.jsonl"
    return [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []


async def reconcile(provider, runner):
    from novelty_harness.mcu.reference_critic import reconcile_reference_decompositions

    idea, left, right = reference_inputs()
    alignment = await align_decompositions(left, right)
    return await reconcile_reference_decompositions(idea, left, right, alignment, runner=runner)


def alpha(provider, tmp_path):
    from novelty_harness.web.semantic import AlphaSemanticRunner

    return AlphaSemanticRunner(provider, recovery_dir=tmp_path)


@pytest.mark.asyncio
async def test_plan_rejected_once_with_known_message_is_reasked_once_then_constructed(tmp_path):
    notes = reask().PLAN_NOTES
    provider = ReferenceLLM(plan_factory=plan_sequence(foreign, None))
    names = []
    from novelty_harness.mcu.reference_critic import reconcile_reference_decompositions

    idea, left, right = reference_inputs()
    alignment = await align_decompositions(left, right)
    result = await reconcile_reference_decompositions(
        idea,
        left,
        right,
        alignment,
        runner=alpha(provider, tmp_path),
        on_artifact=lambda name, _: names.append(name),
    )
    plans = calls(provider, "plan_mcu_reconciliation")
    assert len(plans) == 2
    retry = instruction(plans[1])
    category, note = notes[FOREIGN]
    assert note in retry and category in retry
    assert FOREIGN not in retry
    labels = [b.label for b in plans[1][2]]
    assert labels.count("reference_rejected_proposal") == 1
    rejected = next(b for b in plans[1][2] if b.label == "reference_rejected_proposal")
    assert not rejected.trusted_instruction and '"foreign"' in rejected.text
    assert "reference_rejected_proposal" not in [b.label for b in plans[0][2]]
    [row] = rows(tmp_path)
    assert row["task"] == "plan_mcu_reconciliation" and row["policy"] == reask().POLICY
    assert (row["attempt"], row["max_attempts"], row["will_retry"]) == (1, 2, True)
    assert row["native_category"] == category and row["error_type"] == "ValueError"
    assert {"semantic_request_hash", "provider_request_hash", "response_hash"} <= set(row)
    assert FOREIGN not in json.dumps(row)
    assert result.mcus and len(result.source_audits) == 3
    assert "mcu_reconciliation_plan_v1.rejected-1.json" in names
    assert names.count("mcu_reconciliation_plan_v1.json") == 1


@pytest.mark.asyncio
async def test_plan_rejected_twice_is_terminal_after_exactly_two_calls(tmp_path):
    provider = ReferenceLLM(plan_factory=plan_sequence(foreign, foreign))
    with pytest.raises(ValueError, match="foreign inventory"):
        await reconcile(provider, alpha(provider, tmp_path))
    assert len(calls(provider, "plan_mcu_reconciliation")) == 2
    assert not calls(provider, "review_mcu_structure")
    assert [(r["attempt"], r["will_retry"]) for r in rows(tmp_path)] == [(1, True), (2, False)]


@pytest.mark.asyncio
async def test_unknown_or_dynamic_plan_rejection_is_terminal_after_one_call(tmp_path, monkeypatch):
    from novelty_harness.mcu import reference_critic

    def unexpected(*args):
        raise ValueError("dynamic detail grp_7 is not in the table")

    monkeypatch.setattr(reference_critic, "construct_reconciliation", unexpected)
    provider = ReferenceLLM()
    with pytest.raises(ValueError, match="dynamic detail"):
        await reconcile(provider, alpha(provider, tmp_path))
    assert len(calls(provider, "plan_mcu_reconciliation")) == 1
    assert rows(tmp_path) == []


@pytest.mark.asyncio
async def test_value_error_subclass_with_known_text_is_terminal(tmp_path, monkeypatch):
    from novelty_harness.mcu import reference_critic

    class Other(ValueError):
        pass

    def unexpected(*args):
        raise Other(FOREIGN)

    monkeypatch.setattr(reference_critic, "construct_reconciliation", unexpected)
    provider = ReferenceLLM()
    with pytest.raises(Other):
        await reconcile(provider, alpha(provider, tmp_path))
    assert len(calls(provider, "plan_mcu_reconciliation")) == 1


@pytest.mark.asyncio
async def test_review_digest_rejection_is_reasked_once_then_accepted(tmp_path):
    provider = ReferenceLLM(review_change=review_sequence(bad_digest, None))
    result = await reconcile(provider, alpha(provider, tmp_path))
    reviews = calls(provider, "review_mcu_structure")
    assert len(reviews) == 2 and len(calls(provider, "plan_mcu_reconciliation")) == 1
    category, note = reask().REVIEW_NOTES[DIGEST]
    assert note in instruction(reviews[1]) and DIGEST not in instruction(reviews[1])
    [row] = rows(tmp_path)
    assert (row["task"], row["attempt"], row["will_retry"]) == ("review_mcu_structure", 1, True)
    assert row["native_category"] == category
    assert result.review_digest


@pytest.mark.asyncio
async def test_review_rejected_twice_is_terminal_after_exactly_two_calls(tmp_path):
    provider = ReferenceLLM(review_change=review_sequence(bad_digest, bad_digest))
    with pytest.raises(ValueError, match="foreign source/plan/construction"):
        await reconcile(provider, alpha(provider, tmp_path))
    assert len(calls(provider, "review_mcu_structure")) == 2
    assert [r["will_retry"] for r in rows(tmp_path)] == [True, False]


@pytest.mark.asyncio
async def test_unresolved_context_scope_judgment_is_never_reasked(tmp_path, monkeypatch):
    from novelty_harness.mcu import reference_critic

    def unresolved(*args):
        raise ValueError(
            "context applicability/scope is unresolved; do not publish context-only graph"
        )

    monkeypatch.setattr(reference_critic, "_validate_review", unresolved)
    provider = ReferenceLLM()
    with pytest.raises(ValueError, match="scope is unresolved"):
        await reconcile(provider, alpha(provider, tmp_path))
    assert len(calls(provider, "review_mcu_structure")) == 1
    assert rows(tmp_path) == []


@pytest.mark.asyncio
async def test_budget_denial_on_the_reask_is_terminal(tmp_path):
    class Denied(ReferenceLLM):
        async def generate_structured(self, *, task, schema, context, config):
            if task == "plan_mcu_reconciliation" and calls(self, task):
                self.requests.append((task, schema, tuple(context), config))
                raise BudgetExhausted()
            return await super().generate_structured(
                task=task, schema=schema, context=context, config=config
            )

    provider = Denied(plan_factory=plan_sequence(foreign, None))
    runner = alpha(provider, tmp_path)
    with pytest.raises(BudgetExhausted):
        await reconcile(provider, runner)
    assert len(calls(provider, "plan_mcu_reconciliation")) == 2
    assert len(runner.audits) == 1
    assert [r["will_retry"] for r in rows(tmp_path)] == [True]


@pytest.mark.asyncio
async def test_plain_semantic_runner_reasks_without_a_journal(tmp_path):
    provider = ReferenceLLM(plan_factory=plan_sequence(foreign, None))
    result = await reconcile(provider, SemanticRunner(provider))
    assert len(calls(provider, "plan_mcu_reconciliation")) == 2
    assert result.mcus


@pytest.mark.parametrize(
    ("fixture", "message"),
    [
        ("live_smoke_02", "context feature requires an exact actual output feature attachment"),
        ("live_smoke_03", "every source candidate requires exactly one resolution"),
    ],
)
def test_saved_live_plan_rejections_select_fixed_notes(fixture, message):
    root = Path(__file__).parents[2] / "fixtures" / fixture
    idea = CanonicalIdeaRepresentation.model_validate_json((root / "cir.json").read_text())
    inventory = MCUSourceInventoryV1.model_validate_json(
        (root / "source_inventory.json").read_text()
    )
    plan = ReconciliationPlanV1.model_validate_json((root / "reconciliation_plan.json").read_text())
    with pytest.raises(ValueError) as caught:
        construct_reconciliation(idea, inventory, plan)
    assert type(caught.value) is ValueError and str(caught.value) == message
    assert message in reask().PLAN_NOTES


def _messages(*files):
    found = set()
    for name in files:
        for node in ast.walk(ast.parse((SRC / name).read_text())):
            if (
                isinstance(node, ast.Raise)
                and isinstance(node.exc, ast.Call)
                and getattr(node.exc.func, "id", None) == "ValueError"
                and node.exc.args
                and isinstance(node.exc.args[0], ast.Constant)
            ):
                found.add(node.exc.args[0].value)
    return found


def test_every_constructor_and_validator_message_is_classified_exactly_once():
    module = reask()
    plan_side = _messages("reference_reconciliation.py", "context_retention.py", "critic.py")
    review_side = _messages("critic.py") | {
        m for m in _messages("reference_critic.py") if "review" in m or "context" in m
    }
    assert plan_side == set(module.PLAN_NOTES) | module.PLAN_TERMINAL
    assert not set(module.PLAN_NOTES) & module.PLAN_TERMINAL
    assert review_side <= set(module.REVIEW_NOTES) | module.REVIEW_TERMINAL
    # A negative structural finding is never re-asked toward null.
    assert "meaning-level structural judgment requires input support" in module.REVIEW_TERMINAL
    assert not set(module.REVIEW_NOTES) & module.REVIEW_TERMINAL
    for notes in (module.PLAN_NOTES, module.REVIEW_NOTES):
        for message, (category, note) in notes.items():
            assert message not in note and category.isupper()
