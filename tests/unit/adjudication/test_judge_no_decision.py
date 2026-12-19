"""ADR-099: a judge answer still refused after its one retry is recorded (record-v1).

Adapter level: which refusals carry a recordable refusal, under which selector, and
that the default configuration attaches nothing and sends the same bytes.
"""

import pytest

from novelty_harness.adjudication import reask_guard as guard
from novelty_harness.adjudication.batch_prompts import SCHEMA_RULE
from novelty_harness.adjudication.frozen import TargetFinding
from novelty_harness.adjudication.judge_no_decision import (
    JUDGE_NO_DECISION_KEY,
    RECORD_NOTE,
    STEP_PATCH_REJECTED,
    JudgeNoDecisionRejected,
    JudgeRefusal,
    RefusedAttempt,
    judge_no_decision_selected,
    no_decision_code,
    parse_no_decision_code,
    with_no_judge_decisions,
)
from novelty_harness.adjudication.prompts import JUDGE_RUBRIC_VERSION
from novelty_harness.application import phase7_model_adapter
from novelty_harness.application.phase7_model_adapter import (
    EvidenceJudgeModelAdapter,
    Phase7ModelOutputError,
)
from novelty_harness.domain.enums import TraceStatus, VerdictState
from novelty_harness.ports.models import LLMCallConfig
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.step_reask import QueuedLLM
from tests.unit.adjudication.test_roles import build_packet
from tests.unit.adjudication.test_step_reask_phase7 import dumped, judge_setup

RECORD = {JUDGE_NO_DECISION_KEY: RECORD_NOTE}


@pytest.fixture(scope="module")
def packet(tmp_path_factory):
    return build_packet(tmp_path_factory.mktemp("phase7-judge-no-decision"))


class FailingLLM(QueuedLLM):
    """A transport failure: the provider call itself failed (PROVIDER_FAILURE)."""

    def result(self, data):
        result = super().result(data)
        return result.model_copy(
            update={"call": result.call.model_copy(update={"status": TraceStatus.FAILURE})}
        )


async def run_judge(packet, queued, *, metadata=None, provider_type=QueuedLLM):
    arguments, finding, _ = judge_setup(packet)
    provider = provider_type({"phase7_judge": dumped(finding)}, {"phase7_judge": list(queued)})
    runner = SemanticRunner(provider, LLMCallConfig(metadata=metadata or {}))
    adapter = EvidenceJudgeModelAdapter(runner, reask=reask.StepReask())
    try:
        result = await adapter.judge(
            packet, arguments, order=("A", "B"), rubric_version=JUDGE_RUBRIC_VERSION
        )
    except Phase7ModelOutputError as error:
        return error, provider, runner
    return result, provider, runner


def live_shape(packet):
    """19 Dec: a schema-invalid value, then a retry that changes the decision."""
    _, finding, _ = judge_setup(packet)
    schema_fault = dumped(finding) | {"reason": 5}
    flipped = dumped(finding) | {"proposed_gate_c": "NO_DIRECT_IN_REVIEWED_SCOPE"}
    return [schema_fault, flipped]


async def test_live_shape_carries_a_recordable_refusal_under_record_v1(packet):
    error, provider, runner = await run_judge(packet, live_shape(packet), metadata=RECORD)
    assert isinstance(error, Phase7ModelOutputError)
    assert str(error) == "Phase 7 re-ask changed a verdict or finding"
    refusal = error.refusal
    assert refusal is not None
    assert refusal.kind == "GUARD"
    assert refusal.first_rule == SCHEMA_RULE
    assert refusal.final_rule == reask.STEP_VERDICT_CHANGED
    assert len(provider.requests) == 2
    assert [(a.request_hash, a.response_hash, a.validation_state) for a in refusal.attempts] == [
        (a.request_hash, a.response_hash, a.validation_state) for a in runner.audits
    ]
    assert [a.validation_state for a in refusal.attempts] == ["INVALID", "VALIDATED"]


async def test_default_selector_attaches_nothing_and_sends_the_same_bytes(packet):
    recorded, recorded_provider, _ = await run_judge(packet, live_shape(packet), metadata=RECORD)
    default, default_provider, _ = await run_judge(packet, live_shape(packet))
    assert isinstance(default, Phase7ModelOutputError) and default.refusal is None
    assert str(default) == str(recorded)
    # The instruction and context blocks are the same; only the selector differs.
    assert [r[2] for r in default_provider.requests] == [r[2] for r in recorded_provider.requests]
    assert all(JUDGE_NO_DECISION_KEY not in r[3].metadata for r in default_provider.requests)


async def test_an_accepted_answer_is_unchanged_by_the_selector(packet):
    _, finding, bad = judge_setup(packet)
    recorded, _, _ = await run_judge(packet, [bad], metadata=RECORD)
    default, _, _ = await run_judge(packet, [bad])
    assert recorded == default == finding


@pytest.mark.parametrize(
    ("shape", "kind", "first", "final", "attempts"),
    [
        # The validator refuses both answers (the same unheld basis ID twice).
        (
            "validator",
            "VALIDATOR",
            "Judge proposal cites Phase 6 ID absent from target packet",
            "Judge proposal cites Phase 6 ID absent from target packet",
            2,
        ),
        # Both answers break the schema.
        ("schema", "SCHEMA", SCHEMA_RULE, SCHEMA_RULE, 2),
        # The first answer's verdict facts cannot be read: no retry is made.
        ("unreadable", "UNREADABLE", SCHEMA_RULE, guard.UNREADABLE_MESSAGE, 1),
    ],
)
async def test_each_model_output_refusal_is_recordable(packet, shape, kind, first, final, attempts):
    _, finding, bad = judge_setup(packet)
    queued = {
        "validator": [bad, bad],
        "schema": [dumped(finding) | {"reason": 5}] * 2,
        "unreadable": [dumped(finding) | {"accepted_challenge_ids": "not-a-list"}],
    }[shape]
    error, provider, _ = await run_judge(packet, queued, metadata=RECORD)
    assert isinstance(error, Phase7ModelOutputError)
    assert error.refusal is not None
    assert (error.refusal.kind, error.refusal.first_rule, error.refusal.final_rule) == (
        kind,
        first,
        final,
    )
    assert len(error.refusal.attempts) == attempts == len(provider.requests)
    default, _, _ = await run_judge(packet, queued)
    assert isinstance(default, Phase7ModelOutputError) and default.refusal is None


async def test_a_transport_failure_is_never_recordable(packet):
    error, _, _ = await run_judge(packet, [], metadata=RECORD, provider_type=FailingLLM)
    assert isinstance(error, Phase7ModelOutputError)
    assert error.refusal is None


async def test_a_provider_value_error_is_never_recorded(packet, monkeypatch):
    """A ValueError raised by the provider (not the validator) still ends the run."""

    class Raising(QueuedLLM):
        async def generate_structured(self, **kwargs):
            raise ValueError("duplicate JSON field")

    error, _, _ = await run_judge(packet, [], metadata=RECORD, provider_type=Raising)
    assert isinstance(error, Phase7ModelOutputError)
    assert error.refusal is None


async def test_other_steps_never_record(packet):
    """The selector is read for the judge task only."""
    from novelty_harness.application.phase7_model_adapter import ProsecutionModelAdapter
    from tests.unit.adjudication.test_roles import valid_case

    case = dumped(valid_case(packet))
    bad = case | {"challenges": "not-a-list"}
    provider = QueuedLLM({"phase7_prosecutor": case}, {"phase7_prosecutor": [bad]})
    runner = SemanticRunner(provider, LLMCallConfig(metadata=RECORD))
    with pytest.raises(Phase7ModelOutputError) as caught:
        await ProsecutionModelAdapter(runner, reask=reask.StepReask()).propose(packet)
    assert caught.value.refusal is None


def test_selector_values():
    assert judge_no_decision_selected({}) is False
    assert judge_no_decision_selected(RECORD) is True
    with pytest.raises(JudgeNoDecisionRejected):
        judge_no_decision_selected({JUDGE_NO_DECISION_KEY: "record-v2"})


def test_refusal_rules_are_fixed_and_the_code_round_trips():
    attempt = RefusedAttempt(request_hash="r", response_hash="s", validation_state="INVALID")
    refusal = JudgeRefusal(
        kind="GUARD",
        first_rule=SCHEMA_RULE,
        final_rule=reask.STEP_VERDICT_CHANGED,
        attempts=(attempt, attempt),
    ).checked()
    assert parse_no_decision_code(no_decision_code(refusal)) == (
        SCHEMA_RULE,
        reask.STEP_VERDICT_CHANGED,
    )
    assert parse_no_decision_code("judge_contribution_unresolved") is None
    for bad in (
        refusal.model_copy(update={"first_rule": "model text"}),
        refusal.model_copy(update={"final_rule": SCHEMA_RULE}),  # a guard ends on its rule
        refusal.model_copy(update={"attempts": (attempt,)}),
    ):
        with pytest.raises(JudgeNoDecisionRejected):
            bad.checked()
    assert phase7_model_adapter.STEP_PATCH_REJECTED == STEP_PATCH_REJECTED


def test_a_finding_with_a_record_must_already_be_unassessable(packet):
    from tests.unit.adjudication.test_roles import scope

    finding = TargetFinding(
        **scope(packet, sorted(packet.target_ids)[0]),
        target_kind="MCU",
        claim_scope="A part",
        verdict=VerdictState.POTENTIALLY_NOVEL,
        gate_a_id="a",
        gate_b_id="b",
        gate_c_id="c",
        gate_d_id="d",
    )
    assert with_no_judge_decisions(finding, ()) == finding

    class Record:
        order = ("A", "B")
        model_config_id = "m"
        record_id = "r"
        refusal = JudgeRefusal(
            kind="UNREADABLE",
            first_rule=SCHEMA_RULE,
            final_rule=guard.UNREADABLE_MESSAGE,
            attempts=(
                RefusedAttempt(request_hash="r", response_hash="s", validation_state="INVALID"),
            ),
        )

    with pytest.raises(JudgeNoDecisionRejected):
        with_no_judge_decisions(finding, (Record(),))  # type: ignore[arg-type]
    unassessable = finding.model_copy(update={"verdict": VerdictState.UNASSESSABLE})
    stated = with_no_judge_decisions(unassessable, (Record(), Record()))  # type: ignore[arg-type]
    assert stated.limiting_factors == (no_decision_code(Record.refusal),)
