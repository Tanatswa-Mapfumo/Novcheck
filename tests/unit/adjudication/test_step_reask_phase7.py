"""ADR-056: the existing Phase 7 retries are guarded on the reference profile.

Before ADR-056 a retried batch-role, rebuttal or judge answer whose verdict or
findings differed from the rejected first answer was accepted. With ``reask`` set,
any such difference is terminal and journaled; without it (legacy) nothing changes.
"""

import ast
import json

import pytest

from novelty_harness.adjudication import reask_guard as guard
from novelty_harness.adjudication.judge import JudgeFinding
from novelty_harness.adjudication.prompts import JUDGE_RUBRIC_VERSION
from novelty_harness.adjudication.roles import RebuttalCase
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


def facts_kept(step_guard, first, retry):
    """Apply a StepGuard to two plain-JSON answers (True: kept)."""
    before = step_guard.facts(first)
    after = step_guard.facts(retry)
    try:
        step_guard.keep(before, after)
    except reask.StepVerdictChanged:
        return False
    return True


def held(case, *extra):
    ids = {i for c in case["challenges"] for i in c["comparison_ids"]} | set(extra)
    return {case["target_id"]: frozenset(ids)}


def challenge(case, **update):
    return {**case["challenges"][0], **update}


def test_batch_guard_requires_the_same_findings_per_target(packet):
    case = dumped(valid_case(packet))
    target = case["target_id"]
    batch = guard.batch_guard((target,), prosecution=True, held=held(case))
    empty = {"items": [{**case, "challenges": []}]}
    full = {"items": [case]}
    assert facts_kept(batch, full, full)
    assert not facts_kept(batch, full, empty)
    assert not facts_kept(batch, empty, full)  # no new finding on retry
    relinked = {"items": [{**case, "challenges": [challenge(case, comparison_ids=[])]}]}
    assert not facts_kept(batch, full, relinked)  # a held comparison may not be dropped
    flipped = {"items": [{**case, "challenges": [challenge(case, effect="NO_MATERIAL_CHALLENGE")]}]}
    assert not facts_kept(batch, full, flipped)


def test_role_guard_keeps_kinds_not_labels_or_links(packet):
    case = dumped(valid_case(packet))
    role = guard.role_case_guard(prosecution=True, held=held(case))
    extra = {**case, "challenges": [*case["challenges"], challenge(case, argument_id="p7arg_x")]}
    assert not facts_kept(role, case, extra)
    renamed = {**case, "challenges": [challenge(case, argument_id="p7arg_renamed")]}
    assert facts_kept(role, case, renamed)
    unreadable = {**case, "challenges": [challenge(case, effect="MAYBE")]}
    with pytest.raises(reask.FactsUnreadable):
        role.facts(unreadable)
    with pytest.raises(reask.FactsUnreadable):
        role.facts({**case, "challenges": None})
    assert role.facts(["not", "an", "object"]) is None


def rebuttal_case(packet):
    argument = valid_case(packet).challenges[0]
    return RebuttalCase(
        **scope(packet, argument.target_id),
        rebuttal_id="p7rebuttal_step",
        role="PROSECUTOR",
        dispute_ids=("p7dispute_step",),
        argument_ids=(argument.argument_id,),
        comparison_ids=argument.comparison_ids,
    )


def test_rebuttal_guard_lets_links_change_but_not_role(packet):
    rebuttal = dumped(rebuttal_case(packet))
    guarded = guard.rebuttal_guard()
    for links in (
        {"dispute_ids": []},  # "Rebuttal must name a dispute and an argument"
        {"argument_ids": ["p7arg_valid", "p7arg_new"]},
        {"comparison_ids": []},
    ):
        assert facts_kept(guarded, rebuttal | links, rebuttal)
    assert not facts_kept(guarded, rebuttal, rebuttal | {"role": "DEFENDER"})


async def test_rebuttal_without_a_dispute_is_repaired_by_the_retry(packet):
    rebuttal = dumped(rebuttal_case(packet))
    provider = QueuedLLM(
        {"phase7_rebuttal": rebuttal}, {"phase7_rebuttal": [rebuttal | {"dispute_ids": []}]}
    )
    log = reask.StepReask()
    result = await RebuttalModelAdapter(SemanticRunner(provider), reask=log).propose(
        packet, ("p7dispute_step",), valid_case(packet)
    )
    assert result.dispute_ids == ("p7dispute_step",) and len(provider.requests) == 2
    assert [r.message for r in log.records] == ["Rebuttal must name a dispute and an argument"]


async def test_role_retry_that_adds_held_prior_art_is_terminal(packet):
    """Third review: the held comparisons cited per effect are fixed, so a first
    answer citing only an absent comparison (or none) cannot gain one on retry."""
    case = dumped(valid_case(packet))
    absent = {**case, "challenges": [challenge(case, comparison_ids=["cls_absent"])]}
    uncited = {**case, "challenges": [challenge(case, comparison_ids=[])]}
    duplicate = {**case, "challenges": [challenge(case), challenge(case)]}  # schema error
    flipped = {**case, "challenges": [challenge(case, effect="NO_MATERIAL_CHALLENGE")]}
    for first in (absent, uncited):
        provider = QueuedLLM({"phase7_prosecutor": case}, {"phase7_prosecutor": [first]})
        with pytest.raises(Phase7ModelOutputError, match="changed a verdict"):
            await ProsecutionModelAdapter(
                SemanticRunner(provider), reask=reask.StepReask()
            ).propose(packet)
    assert flipped
    # "Challenge IDs must be unique" surfaces as a schema error: still guarded.
    provider = QueuedLLM({"phase7_prosecutor": case}, {"phase7_prosecutor": [duplicate]})
    with pytest.raises(Phase7ModelOutputError, match="changed a verdict"):
        await ProsecutionModelAdapter(SemanticRunner(provider), reask=reask.StepReask()).propose(
            packet
        )  # retry has one challenge where the first had two
    renamed = {**case, "challenges": [challenge(case), challenge(case, argument_id="p7arg_b")]}
    provider = QueuedLLM({"phase7_prosecutor": case}, {"phase7_prosecutor": [duplicate, renamed]})
    log = reask.StepReask()
    repaired = await ProsecutionModelAdapter(SemanticRunner(provider), reask=log).propose(packet)
    assert [c.argument_id for c in repaired.challenges] == ["p7arg_valid", "p7arg_b"]
    assert [r.category for r in log.records] == [guard.PHASE7_SCHEMA_CATEGORY]


async def test_unreadable_first_answer_is_terminal_without_a_retry(packet):
    case = dumped(valid_case(packet))
    first = {**case, "challenges": [challenge(case, effect="MAYBE")]}
    provider = QueuedLLM({"phase7_prosecutor": case}, {"phase7_prosecutor": [first]})
    log = reask.StepReask()
    with pytest.raises(Phase7ModelOutputError, match="unreadable verdict facts"):
        await ProsecutionModelAdapter(SemanticRunner(provider), reask=log).propose(packet)
    assert len(provider.requests) == 1
    assert [r.will_retry for r in log.records] == [False]


def test_stitch_repair_keeps_the_finding(packet):
    """'One direct challenge cannot stitch multiple comparisons': the retry may cite
    one comparison; the challenge and its effect stay."""
    case = dumped(valid_case(packet))
    role = guard.role_case_guard(prosecution=True, held=held(case))
    stitched = {
        **case,
        "challenges": [
            challenge(case, comparison_ids=[*case["challenges"][0]["comparison_ids"], "x"])
        ],
    }
    assert facts_kept(role, stitched, case)


# --- judge: verdict facts exact, citations may change ---


def judge_guard(packet, finding):
    arguments, _, _ = judge_setup(packet)
    return guard.judge_guard(
        frozenset(a.argument_id for a in arguments), frozenset(finding.phase6_basis_ids)
    )


def test_judge_guard_split_gates_and_basis(packet):
    _, finding, _ = judge_setup(packet)
    first = dumped(finding)
    judged = judge_guard(packet, finding)
    assert facts_kept(judged, first, first)
    for change in (
        {"proposed_gate_c": "NO_DIRECT_IN_REVIEWED_SCOPE"},
        {"accepted_challenge_ids": [], "rejected_challenge_ids": ["p7arg_valid"]},
        {"accepted_challenge_ids": []},
        {"uncertain_challenge_ids": ["p7arg_defense_position"]},  # newly classified
        {"phase6_basis_ids": []},  # a basis ID the packet holds was dropped
    ):
        assert not facts_kept(judged, first, first | change), change
    # "cites an absent or contradictory argument": both repairs keep the verdict.
    absent = first | {"accepted_challenge_ids": ["p7arg_valid", "p7arg_absent"]}
    contradictory = first | {"rejected_challenge_ids": ["p7arg_valid"]}
    assert facts_kept(judged, absent, first)
    # Third review: an argument listed in two groups may settle only as uncertain.
    assert not facts_kept(judged, contradictory, first)
    assert not facts_kept(
        judged,
        contradictory,
        first | {"accepted_challenge_ids": [], "rejected_challenge_ids": ["p7arg_valid"]},
    )
    assert facts_kept(
        judged,
        contradictory,
        first | {"accepted_challenge_ids": [], "uncertain_challenge_ids": ["p7arg_valid"]},
    )
    # Basis IDs the packet does not hold may change; held ones are fixed (third review).
    assert facts_kept(
        judged, first | {"phase6_basis_ids": [*finding.phase6_basis_ids, "bad"]}, first
    )
    assert facts_kept(judged, first, first | {"phase6_basis_ids": [*finding.phase6_basis_ids, "y"]})


def test_judge_guard_counterfactual_presence_and_conclusion(packet):
    from novelty_harness.adjudication.counterfactual import CounterfactualLocalization

    _, finding, _ = judge_setup(packet)
    counterfactual = CounterfactualLocalization(
        **scope(packet, finding.target_id),
        localization_id="p7cf_step",
        nearest_comparison_id="cls_elsewhere",
        removed_element="the feedback loop",
        substantial_equivalence_after_removal=True,
        reason="Without the loop the reference matches",
    )
    judged = judge_guard(packet, finding)
    first = dumped(finding.model_copy(update={"counterfactual": counterfactual}))
    # "counterfactual lacks its decisive nearest comparison": the retry may fix the link.
    fixed = counterfactual.model_copy(
        update={"nearest_comparison_id": finding.phase6_basis_ids[0], "reason": "Reworded"}
    )
    assert facts_kept(judged, first, dumped(finding.model_copy(update={"counterfactual": fixed})))
    assert not facts_kept(judged, first, dumped(finding))  # presence
    for change in (
        {"substantial_equivalence_after_removal": False},
        {"removed_element": "another element"},
    ):
        changed = counterfactual.model_copy(update=change)
        assert not facts_kept(
            judged, first, dumped(finding.model_copy(update={"counterfactual": changed}))
        )


async def test_judge_absent_argument_is_repaired_by_the_retry(packet):
    _, finding, _ = judge_setup(packet)
    first = dumped(finding) | {"accepted_challenge_ids": ["p7arg_valid", "p7arg_absent"]}
    result, provider, log = await judge(packet, first)
    assert result == finding and len(provider.requests) == 2
    assert [r.message for r in log.records] == [
        "Judge proposal cites an absent or contradictory argument"
    ]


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


# --- third review ---


def test_role_retry_that_swaps_the_cited_prior_art_is_caught(packet):
    case = dumped(valid_case(packet))
    role = guard.role_case_guard(prosecution=True, held=held(case, "cls_other"))
    swapped = {**case, "challenges": [challenge(case, comparison_ids=["cls_other"])]}
    assert not facts_kept(role, case, swapped)
    batch = guard.batch_guard((case["target_id"],), prosecution=True, held=held(case, "cls_other"))
    assert not facts_kept(batch, {"items": [case]}, {"items": [swapped]})


def test_stitched_challenge_may_split_or_drop_but_not_add(packet):
    case = dumped(valid_case(packet))
    own = case["challenges"][0]["comparison_ids"][0]
    role = guard.role_case_guard(prosecution=True, held=held(case, "cls_b", "cls_c"))
    stitched = {**case, "challenges": [challenge(case, comparison_ids=[own, "cls_b"])]}
    split = {
        **case,
        "challenges": [
            challenge(case, comparison_ids=[own]),
            challenge(case, argument_id="p7arg_b", comparison_ids=["cls_b"]),
        ],
    }
    assert facts_kept(role, stitched, split)
    assert not facts_kept(role, stitched, case)  # a held ID leaves only by a split
    added = {**case, "challenges": [challenge(case, comparison_ids=["cls_c"])]}
    assert not facts_kept(role, stitched, added)
    unstitched = guard.role_case_guard(prosecution=True, held=held(case, "cls_b"))
    two = {**case, "challenges": [challenge(case, comparison_ids=[own])]}
    assert not facts_kept(unstitched, two, split)  # no split without a stitch


def test_judge_held_basis_and_nearest_comparison_are_fixed(packet):
    from novelty_harness.adjudication.counterfactual import CounterfactualLocalization

    _, finding, _ = judge_setup(packet)
    basis_id = finding.phase6_basis_ids[0]
    judged = guard.judge_guard(frozenset({"p7arg_valid"}), frozenset({basis_id, "cls_held"}))
    first = dumped(finding)
    assert not facts_kept(judged, first, first | {"phase6_basis_ids": [basis_id, "cls_held"]})
    counterfactual = CounterfactualLocalization(
        **scope(packet, finding.target_id),
        localization_id="p7cf_step",
        nearest_comparison_id=basis_id,
        removed_element="the feedback loop",
        substantial_equivalence_after_removal=True,
        reason="Without the loop the reference matches",
    )
    with_cf = dumped(finding.model_copy(update={"counterfactual": counterfactual}))
    moved = counterfactual.model_copy(update={"nearest_comparison_id": "cls_held"})
    assert not facts_kept(
        judged, with_cf, dumped(finding.model_copy(update={"counterfactual": moved}))
    )


def test_batch_retry_may_add_an_omitted_or_mistargeted_target(packet):
    case = dumped(valid_case(packet))
    target = case["target_id"]
    other = "mcu_other_target"
    batch = guard.batch_guard((target, other), prosecution=True, held=held(case))
    second = {**case, "target_id": other, "challenges": []}
    full = {"items": [case, second]}
    # "Batch must cover each exact selected target once": omitted, or a wrong target ID.
    assert facts_kept(batch, {"items": [case]}, full)
    assert facts_kept(batch, {"items": [case, {**second, "target_id": other + " "}]}, full)
    # A target the first answer gave correctly keeps exactly its facts.
    assert not facts_kept(batch, full, {"items": [{**case, "challenges": []}, second]})
    assert not facts_kept(batch, full, {"items": [second]})


# --- focused check of 48066b1: the stitched exception is per row ---


def direct(case, *ids, name="p7arg_valid"):
    return challenge(case, argument_id=name, comparison_ids=list(ids))


def rows(case, *challenges):
    return {**case, "challenges": list(challenges)}


@pytest.mark.parametrize("probe", [1, 2, 3, 4])
def test_stitch_probes_are_caught(packet, probe):
    case = dumped(valid_case(packet))
    a = case["challenges"][0]["comparison_ids"][0]
    role = guard.role_case_guard(prosecution=True, held=held(case, "cls_b", "cls_c"))
    first, retry = {
        1: (  # [A, junk] is not stitched: no extra uncited challenge
            rows(case, direct(case, a, "cls_junk")),
            rows(case, direct(case, a), direct(case, name="p7arg_u")),
        ),
        2: (  # [A, A] is not stitched
            rows(case, direct(case, a, a)),
            rows(case, direct(case, a), direct(case, a, name="p7arg_2")),
        ),
        3: (  # a split may not add an uncited challenge
            rows(case, direct(case, a, "cls_b")),
            rows(
                case,
                direct(case, a),
                direct(case, "cls_b", name="p7arg_b"),
                direct(case, name="p7arg_u"),
            ),
        ),
        4: (  # a non-stitched direct row keeps its held comparison
            rows(case, direct(case, a, "cls_b"), direct(case, "cls_c", name="p7arg_c")),
            rows(case, direct(case, a), direct(case, "cls_b", name="p7arg_b")),
        ),
    }[probe]
    assert not facts_kept(role, first, retry)


def test_legitimate_split_passes(packet):
    case = dumped(valid_case(packet))
    a = case["challenges"][0]["comparison_ids"][0]
    role = guard.role_case_guard(prosecution=True, held=held(case, "cls_b", "cls_c"))
    first = rows(case, direct(case, a, "cls_b"), direct(case, "cls_c", name="p7arg_c"))
    retry = rows(
        case,
        direct(case, a),
        direct(case, "cls_b", name="p7arg_b"),
        direct(case, "cls_c", name="p7arg_c"),
    )
    assert facts_kept(role, first, retry)
    overlapping = rows(
        case,
        direct(case, a, "cls_b"),
        direct(case, "cls_b", name="p7arg_b"),
        direct(case, "cls_c", name="p7arg_c"),
    )
    assert not facts_kept(role, first, overlapping)


# --- focused re-check of d76920c: the split search is bounded ---


def adversarial(n):
    stitched = [frozenset({"A", "B"})] * n
    pieces = [frozenset({"A"})] * n + [frozenset({"B"})] * (n - 1) + [frozenset({"C"})]
    return tuple(stitched), tuple(pieces)


@pytest.mark.parametrize("n", [7, 12])
def test_adversarial_split_is_rejected_quickly(n):
    import time

    first, retry = adversarial(n)
    started = time.perf_counter()
    with pytest.raises(reask.StepVerdictChanged):
        guard._keep_direct(first, retry)
    assert time.perf_counter() - started < 1.0


def test_valid_split_of_many_rows_is_still_accepted_up_to_the_bound():
    rows = tuple(frozenset({f"A{i}", f"B{i}"}) for i in range(8))
    pieces = tuple(frozenset({x}) for row in rows for x in sorted(row))
    guard._keep_direct(rows, pieces)
    many = (*rows, frozenset({"A8", "B8"}))  # nine stitched rows: no split exception
    with pytest.raises(reask.StepVerdictChanged):
        guard._keep_direct(many, (*pieces, frozenset({"A8"}), frozenset({"B8"})))
    guard._keep_direct(many, many)  # exact equality still allowed


# --- run 11: the batch guard names its first difference (store re-derives it) ---


def difference(step_guard, first, retry):
    with pytest.raises(guard.VerdictDifference) as caught:
        step_guard.keep(step_guard.facts(first), step_guard.facts(retry))
    error = caught.value
    assert isinstance(error, reask.StepVerdictChanged)
    assert str(error) == reask.STEP_VERDICT_CHANGED  # the journaled message is unchanged
    return (error.target_id, error.fact, error.before, error.after)


def test_batch_guard_names_the_first_difference_as_json(packet):
    case = dumped(valid_case(packet))
    target = case["target_id"]
    own = case["challenges"][0]["comparison_ids"][0]
    batch = guard.batch_guard((target,), prosecution=True, held=held(case))
    gap = {"target_id": target, "gap_type": "COVERAGE", "requesting_stage": "FIRST_PASS"}
    with_gap = {**case, "research_gaps": [gap]}
    unresolved = {**case, "challenges": [challenge(case, effect="UNRESOLVED_CHALLENGE")]}
    # needs are compared before findings (run 11: a COVERAGE gap dropped on retry)
    assert difference(batch, {"items": [with_gap]}, {"items": [unresolved]}) == (
        target,
        "needs",
        [["GAP", target, "COVERAGE", "FIRST_PASS"]],
        [],
    )
    assert difference(batch, {"items": [case]}, {"items": [unresolved]}) == (
        target,
        "UNRESOLVED_CHALLENGE count",
        0,
        1,
    )
    assert difference(batch, {"items": [case]}, {"items": [{**case, "challenges": []}]}) == (
        target,
        "DIRECT_CHALLENGE comparisons",
        [[own]],
        [],
    )
    assert difference(batch, {"items": [case]}, {"items": []}) == (
        target,
        "target case",
        "present",
        "missing",
    )


def test_first_difference_is_deterministic_across_kinds(packet):
    case = dumped(valid_case(packet))
    target = case["target_id"]
    batch = guard.batch_guard((target,), prosecution=True, held=held(case))
    first = {**case, "challenges": [challenge(case, effect="UNRESOLVED_CHALLENGE")]}
    retry = {**case, "challenges": [challenge(case, effect="NO_MATERIAL_CHALLENGE")]}
    # kinds are visited in sorted order, so NO_MATERIAL_CHALLENGE (0 -> 1) is first
    assert difference(batch, {"items": [first]}, {"items": [retry]})[1] == (
        "NO_MATERIAL_CHALLENGE count"
    )
