"""ADR-056: the existing Phase 7 retries are guarded on the reference profile.

Before ADR-056 a retried batch-role, rebuttal or judge answer whose verdict or
findings differed from the rejected first answer was accepted. With ``reask`` set,
any such difference is terminal and journaled; without it (legacy) nothing changes.
"""

import ast
import json

import pytest

from novelty_harness.adjudication.judge import JudgeFinding
from novelty_harness.adjudication.prompts import JUDGE_RUBRIC_VERSION
from novelty_harness.adjudication.roles import RebuttalCase
from novelty_harness.application import phase7_reask_guard as guard
from novelty_harness.application.phase7_model_adapter import (
    EvidenceJudgeModelAdapter,
    Phase7ModelOutputError,
    ProsecutionModelAdapter,
    RebuttalModelAdapter,
)
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.step_reask import SRC, QueuedLLM
from tests.unit.adjudication.test_roles import build_packet, scope, valid_case


@pytest.fixture(scope="module")
def packet(tmp_path_factory):
    return build_packet(tmp_path_factory.mktemp("phase7-step-reask"))


def dumped(model):
    return model.model_dump(mode="json")


def judge_setup(packet):
    argument = valid_case(packet).challenges[0]
    second = argument.model_copy(update={"argument_id": "p7arg_defense_position"})
    finding = JudgeFinding(
        **scope(packet, argument.target_id),
        finding_id="p7judge_step",
        accepted_challenge_ids=(argument.argument_id,),
        phase6_basis_ids=argument.comparison_ids,
        proposed_gate_c="DIRECT_ESTABLISHED",
        reason="Exact supported comparison remains material",
    )
    bad = dumped(finding) | {"phase6_basis_ids": [*argument.comparison_ids, "cls_absent"]}
    return (argument, second), finding, bad


async def judge(packet, *queued, reask_on=True):
    arguments, finding, _ = judge_setup(packet)
    provider = QueuedLLM({"phase7_judge": dumped(finding)}, {"phase7_judge": list(queued)})
    log = reask.StepReask() if reask_on else None
    result = await EvidenceJudgeModelAdapter(SemanticRunner(provider), reask=log).judge(
        packet, arguments, order=("A", "B"), rubric_version=JUDGE_RUBRIC_VERSION
    )
    return result, provider, log


async def test_judge_retry_with_the_same_verdict_is_accepted_and_journaled(packet):
    _, finding, bad = judge_setup(packet)
    result, provider, log = await judge(packet, bad)
    assert result == finding and len(provider.requests) == 2
    assert [(r.task, r.category, r.message, r.will_retry) for r in log.records] == [
        (
            "phase7_judge",
            guard.PHASE7_NATIVE_CATEGORY,
            "Judge proposal cites Phase 6 ID absent from target packet",
            True,
        )
    ]


@pytest.mark.parametrize(
    "change",
    [
        {"proposed_gate_c": "NO_DIRECT_IN_REVIEWED_SCOPE"},
        {"accepted_challenge_ids": [], "rejected_challenge_ids": ["p7arg_valid"]},
    ],
)
async def test_judge_retry_that_changes_the_verdict_is_terminal(packet, change):
    _, finding, bad = judge_setup(packet)
    flipped = dumped(finding) | change
    with pytest.raises(Phase7ModelOutputError, match="changed a verdict"):
        _, provider, log = await judge(packet, bad, flipped)


async def test_judge_guard_journals_the_change(packet):
    arguments, finding, bad = judge_setup(packet)
    flipped = dumped(finding) | {"proposed_gate_c": "NO_DIRECT_IN_REVIEWED_SCOPE"}
    provider = QueuedLLM({"phase7_judge": dumped(finding)}, {"phase7_judge": [bad, flipped]})
    log = reask.StepReask()
    with pytest.raises(Phase7ModelOutputError) as caught:
        await EvidenceJudgeModelAdapter(SemanticRunner(provider), reask=log).judge(
            packet, arguments, order=("A", "B"), rubric_version=JUDGE_RUBRIC_VERSION
        )
    assert isinstance(caught.value.__cause__, reask.StepVerdictChanged)
    assert len(provider.requests) == 2
    assert [r.category for r in log.records] == [
        guard.PHASE7_NATIVE_CATEGORY,
        reask.STEP_VERDICT_CATEGORY,
    ]


async def test_legacy_judge_retry_is_unchanged(packet):
    """Without ``reask`` the old behaviour (accept a changed verdict) is kept."""
    _, finding, bad = judge_setup(packet)
    flipped = dumped(finding) | {"proposed_gate_c": "NO_DIRECT_IN_REVIEWED_SCOPE"}
    legacy, legacy_provider, _ = await judge(packet, bad, flipped, reask_on=False)
    assert legacy.proposed_gate_c == "NO_DIRECT_IN_REVIEWED_SCOPE"
    _, reference_provider, _ = await judge(packet, bad)
    assert [r[2] for r in legacy_provider.requests] == [r[2] for r in reference_provider.requests]


async def test_role_retry_that_drops_or_changes_a_challenge_is_terminal(packet):
    case = dumped(valid_case(packet))
    bad = json.loads(json.dumps(case))
    bad["challenges"][0]["passage_ids"] = ["pass_fabricated"]
    changed = json.loads(json.dumps(case))
    changed["challenges"][0]["effect"] = "NO_MATERIAL_CHALLENGE"
    for retry in (changed, {**case, "challenges": []}):
        provider = QueuedLLM({"phase7_prosecutor": case}, {"phase7_prosecutor": [bad, retry]})
        with pytest.raises(Phase7ModelOutputError, match="changed a verdict"):
            await ProsecutionModelAdapter(
                SemanticRunner(provider), reask=reask.StepReask()
            ).propose(packet)
    provider = QueuedLLM({"phase7_prosecutor": case}, {"phase7_prosecutor": [bad]})
    assert await ProsecutionModelAdapter(SemanticRunner(provider), reask=reask.StepReask()).propose(
        packet
    ) == valid_case(packet)


async def test_rebuttal_retry_that_drops_a_dispute_link_is_terminal(packet):
    argument = valid_case(packet).challenges[0]
    rebuttal = RebuttalCase(
        **scope(packet, argument.target_id),
        rebuttal_id="p7rebuttal_step",
        role="PROSECUTOR",
        dispute_ids=("p7dispute_step",),
        argument_ids=(argument.argument_id,),
        comparison_ids=argument.comparison_ids,
    )
    first = dumped(rebuttal) | {"passage_ids": ["pass_fabricated"]}
    dropped = dumped(rebuttal) | {"role": "DEFENDER"}
    provider = QueuedLLM(
        {"phase7_rebuttal": dumped(rebuttal)}, {"phase7_rebuttal": [first, dropped]}
    )
    with pytest.raises(Phase7ModelOutputError, match="changed a verdict"):
        await RebuttalModelAdapter(SemanticRunner(provider), reask=reask.StepReask()).propose(
            packet, ("p7dispute_step",), valid_case(packet)
        )


def test_guard_batch_requires_every_first_finding_per_target(packet):
    from novelty_harness.adjudication.batch_models import BatchProsecutionResponseV1

    case = valid_case(packet)
    first = BatchProsecutionResponseV1(items=(case,))
    empty = BatchProsecutionResponseV1(items=(case.model_copy(update={"challenges": ()}),))
    with pytest.raises(reask.StepVerdictChanged):
        guard.guard_batch(first, empty, (case.target_id,))
    guard.guard_batch(first, first, (case.target_id,))
    with pytest.raises(reask.StepVerdictChanged):  # review LOW: no new finding on retry
        guard.guard_batch(empty, first, (case.target_id,))


def test_role_and_rebuttal_guards_forbid_added_findings(packet):
    case = valid_case(packet)
    extra = case.challenges[0].model_copy(
        update={"argument_id": "p7arg_extra", "effect": "NO_MATERIAL_CHALLENGE"}
    )
    with pytest.raises(reask.StepVerdictChanged):
        guard.guard_role_case(
            case, case.model_copy(update={"challenges": (*case.challenges, extra)})
        )
    rebuttal = RebuttalCase(
        **scope(packet, case.target_id),
        rebuttal_id="p7rebuttal_step",
        role="PROSECUTOR",
        dispute_ids=("p7dispute_step",),
        argument_ids=(case.challenges[0].argument_id,),
        comparison_ids=case.challenges[0].comparison_ids,
    )
    guard.guard_rebuttal(rebuttal, rebuttal)
    with pytest.raises(reask.StepVerdictChanged):
        guard.guard_rebuttal(
            rebuttal, rebuttal.model_copy(update={"argument_ids": ("p7arg_valid", "p7arg_new")})
        )


# --- review M2: the judge guard covers the Phase 6 basis and counterfactual content ---


def test_judge_guard_compares_the_phase6_basis(packet):
    _, finding, _ = judge_setup(packet)
    with pytest.raises(reask.StepVerdictChanged):
        guard.guard_judge(finding, finding.model_copy(update={"phase6_basis_ids": ("cls_other",)}))
    with pytest.raises(reask.StepVerdictChanged):
        guard.guard_judge(
            finding,
            finding.model_copy(update={"phase6_basis_ids": (*finding.phase6_basis_ids, "x")}),
        )
    # Only a basis ID the packet does not hold may be dropped.
    noisy = finding.model_copy(update={"phase6_basis_ids": (*finding.phase6_basis_ids, "bad")})
    guard.guard_judge(noisy, finding, known=frozenset(finding.phase6_basis_ids))
    with pytest.raises(reask.StepVerdictChanged):
        guard.guard_judge(noisy, finding)


def test_judge_guard_compares_counterfactual_content(packet):
    from novelty_harness.adjudication.counterfactual import CounterfactualLocalization

    _, finding, _ = judge_setup(packet)
    counterfactual = CounterfactualLocalization(
        **scope(packet, finding.target_id),
        localization_id="p7cf_step",
        nearest_comparison_id=finding.phase6_basis_ids[0],
        removed_element="the feedback loop",
        substantial_equivalence_after_removal=True,
        reason="Without the loop the reference matches",
    )
    first = finding.model_copy(update={"counterfactual": counterfactual})
    reworded = counterfactual.model_copy(update={"reason": "Reworded reason"})
    guard.guard_judge(first, first.model_copy(update={"counterfactual": reworded}))
    for change in (
        {"substantial_equivalence_after_removal": False},
        {"nearest_comparison_id": None},
        {"removed_element": "another element"},
        {"remaining_differences": ("a new difference",)},
    ):
        changed = counterfactual.model_copy(update=change)
        with pytest.raises(reask.StepVerdictChanged):
            guard.guard_judge(first, first.model_copy(update={"counterfactual": changed}))


async def test_judge_retry_that_swaps_the_phase6_basis_is_terminal(packet):
    _, finding, _ = judge_setup(packet)
    first = dumped(finding) | {"phase6_basis_ids": ["cls_absent"]}
    with pytest.raises(Phase7ModelOutputError, match="changed a verdict"):
        await judge(packet, first)


def test_journaled_phase7_messages_are_exactly_the_validator_constants():
    found: set[str] = set()
    for name in ("roles.py", "judge.py", "needs.py", "batch_prompts.py"):
        tree = ast.parse((SRC / "adjudication" / name).read_text())
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Raise)
                and isinstance(node.exc, ast.Call)
                and getattr(node.exc.func, "id", None) == "ValueError"
                and node.exc.args
                and isinstance(node.exc.args[0], ast.Constant)
            ):
                found.add(node.exc.args[0].value)
    found.add("Role response differs from the explicitly selected target")
    assert found == guard.PHASE7_MESSAGES
    assert guard.logged_message(ValueError("dynamic pass_123")) == guard.UNCLASSIFIED_MESSAGE
