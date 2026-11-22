"""Actual reservation accounting and exact outstanding-work admission, offline."""

import importlib
import importlib.util
import json
from copy import deepcopy
from types import SimpleNamespace

import httpx
import pytest

from novelty_harness.domain.mcu import MCUGraph
from novelty_harness.runtime.tracing.hashing import canonical_hash
from novelty_harness.web import assessment
from novelty_harness.web.config import AlphaSettings
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase2 import RecordedLLM, understanding_responses
from tests.fixtures.reference_batch import reference_inputs


def budget_api():
    assert importlib.util.find_spec("novelty_harness.application.execution_budget"), (
        "Budget planner is missing"
    )
    return (
        importlib.import_module("novelty_harness.application.execution_budget"),
        importlib.import_module("novelty_harness.ports.execution_budget"),
    )


def graph_with_targets(n):
    idea, left, _ = reference_inputs()
    return MCUGraph(
        idea_id=idea.idea_id,
        mcus=tuple(
            left.candidates[0].mcu.model_copy(update={"mcu_id": f"mcu_cost_{i:03d}"})
            for i in range(n)
        ),
        provenance=idea.provenance,
    )


def snapshot(contracts, *, limit=33, used=0):
    return contracts.WireCallSnapshotV1(
        journal_id="fixture_journal",
        prefix_digest="a" * 64,
        last_ordinal=used,
        limit=limit,
        reserved_count=used,
        remaining=max(0, limit - used),
    )


def planning(n=27, *, profile="phase7-role-batch-v1", max_targets=8, tail=()):
    api, contracts = budget_api()
    graph = graph_with_targets(n)
    partition = api.partition_targets(
        api.graph_target_ids(graph), profile=profile, max_targets=max_targets
    )
    pending = api.initial_pending_work(graph, partition, known_tail=tail)
    return api, contracts, graph, partition, pending


@pytest.mark.parametrize("count,floor", [(27, 8), (36, 10), (64, 16)])
def test_first_pass_floor_counts_batches_not_items(count, floor):
    api, contracts, graph, partition, pending = planning(count)
    result = api.plan_execution_budget(
        graph=graph, snapshot=snapshot(contracts), partition=partition, pending=pending
    )
    assert result.first_pass_calls == result.known_mandatory_calls == floor
    assert result.disposition == "CAPABILITY_UNCONFIRMED"
    assert result.unknown_contingencies
    assert result.graph_digest == canonical_hash(graph)
    assert {t for group in partition.groups for t in group} == set(api.graph_target_ids(graph))


@pytest.mark.parametrize("kind", ["empty", "duplicate", "foreign", "oversized"])
def test_partition_requires_exact_complete_target_universe(kind):
    api, contracts, graph, partition, pending = planning(9)
    if kind == "empty":
        with pytest.raises(ValueError):
            api.partition_targets(())
        return
    groups = [list(group) for group in partition.groups]
    if kind == "duplicate":
        groups[-1].append(groups[0][0])
    elif kind == "foreign":
        groups[-1][0] = "mcu_foreign"
    else:
        groups = [list(partition.target_ids)]
    with pytest.raises(ValueError):
        malformed = contracts.BatchPartitionPolicyV1.model_validate(
            {**partition.model_dump(), "groups": groups}
        )
        api.plan_execution_budget(
            graph=graph, snapshot=snapshot(contracts), partition=malformed, pending=pending
        )


def test_protocol_splitting_recomputes_floor_without_clipping_packet():
    api, contracts = budget_api()
    targets = tuple(f"mcu_{i:02d}" for i in range(9))
    capacity = contracts.ProtocolCapacityV1(
        status="REVIEWED",
        unit="BYTES",
        max_input=300,
        max_output=100,
        qualification_ref="recorded-local-protocol-only",
    )
    seen = []

    def measure(group):
        seen.append(group)
        return contracts.ProtocolMeasurementV1(
            target_ids=group,
            request_digest=canonical_hash(list(group)),
            input_units=200 + len(group) * 10,
            output_units=len(group) * 50,
            measurement_ref="full-packet-plus-real-role-schema-fixture",
        )

    partition = api.partition_targets(targets, capacity=capacity, measure=measure)
    assert [len(g) for g in partition.groups] == [2, 2, 2, 2, 1]
    assert all(m.input_units >= 200 for m in partition.measurements)
    assert seen and partition.target_ids == targets
    with pytest.raises(ValueError, match="single|fit"):
        api.partition_targets(
            targets,
            capacity=capacity,
            measure=lambda group: contracts.ProtocolMeasurementV1(
                target_ids=group,
                request_digest="b" * 64,
                input_units=301,
                output_units=1,
                measurement_ref="complete-oversized-packet",
            ),
        )


def receipt(contracts, obligation, *, outcome="COMMITTED"):
    return contracts.ExecutionWorkReceiptV1(
        native_id="native_" + obligation.operation_key,
        digest="b" * 64,
        scope=obligation.scope,
        stage=obligation.stage,
        operation_key=obligation.operation_key,
        role=obligation.role,
        group_index=obligation.group_index,
        target_ids=obligation.target_ids,
        attempt_number=obligation.attempt_number,
        outcome=outcome,
    )


def test_replan_counts_only_outstanding_role_and_tail_work():
    api, contracts, graph, partition, pending = planning(8)
    completed = tuple(
        o.model_copy(update={"status": "COMPLETED", "receipt_refs": (receipt(contracts, o),)})
        for o in pending.obligations
    )
    pending = pending.model_copy(update={"obligations": completed})
    done = api.plan_execution_budget(
        graph=graph,
        snapshot=snapshot(contracts, limit=3, used=2),
        partition=partition,
        pending=pending,
    )
    assert done.first_pass_calls == done.known_mandatory_calls == 0
    judge = api.make_call_obligation(
        pending.scope,
        stage="JUDGE",
        operation_key="judge_scope_1",
        target_ids=(partition.target_ids[0],),
    )
    pending = pending.model_copy(update={"obligations": (*completed, judge)})
    result = api.plan_execution_budget(
        graph=graph,
        snapshot=snapshot(contracts, limit=3, used=2),
        partition=partition,
        pending=pending,
    )
    assert result.known_mandatory_calls == result.snapshot.remaining == 1
    api.require_budget_feasible(result)
    failed = completed[0]
    retry = api.make_call_obligation(
        pending.scope,
        stage=failed.stage,
        operation_key=failed.operation_key,
        target_ids=failed.target_ids,
        role=failed.role,
        group_index=failed.group_index,
        attempt_number=2,
        receipt_refs=(receipt(contracts, failed, outcome="REJECTED"),),
    )
    retry_pending = pending.model_copy(update={"obligations": (retry, completed[1])})
    retry_plan = api.plan_execution_budget(
        graph=graph,
        snapshot=snapshot(contracts, limit=4, used=3),
        partition=partition,
        pending=retry_pending,
    )
    assert retry_plan.first_pass_calls == retry_plan.known_mandatory_calls == 1


@pytest.mark.parametrize(
    "change",
    [
        "missing",
        "duplicate_tail",
        "foreign_receipt",
        "stale_context",
        "unknown",
        "false_completion",
    ],
)
def test_scope_receipts_and_required_work_cannot_be_omitted(change):
    api, contracts, graph, partition, pending = planning(8, tail=(("JUDGE", "judge_one"),))
    items = list(pending.obligations)
    if change == "missing":
        items.pop(0)
    elif change == "duplicate_tail":
        items.append(items[-1])
    elif change == "unknown":
        items[0] = items[0].model_copy(update={"status": "UNKNOWN_OUTCOME"})
    elif change == "false_completion":
        items[0] = items[0].model_copy(update={"status": "COMPLETED"})
    else:
        proof = receipt(contracts, items[0])
        if change == "foreign_receipt":
            proof = proof.model_copy(update={"operation_key": "foreign"})
        else:
            proof = proof.model_copy(
                update={
                    "scope": proof.scope.model_copy(
                        update={"context_id": "old_context", "case_id": "old_case"}
                    )
                }
            )
        items[0] = items[0].model_copy(update={"status": "COMPLETED", "receipt_refs": (proof,)})
    with pytest.raises(ValueError):
        api.plan_execution_budget(
            graph=graph,
            snapshot=snapshot(contracts),
            partition=partition,
            pending=pending.model_copy(update={"obligations": tuple(items)}),
        )


def test_known_floor_exceeding_remaining_is_an_operational_failure():
    api, contracts, graph, partition, pending = planning(
        16, profile="legacy-v1", tail=(("JUDGE", "judge_one"), ("REBUTTAL", "rebuttal_one"))
    )
    result = api.plan_execution_budget(
        graph=graph, snapshot=snapshot(contracts), partition=partition, pending=pending
    )
    assert result.known_mandatory_calls == 34
    assert result.disposition == "KNOWN_INFEASIBLE"
    with pytest.raises(api.AssessmentBudgetInfeasible) as error:
        api.require_budget_feasible(result)
    assert error.value.code == "ASSESSMENT_BUDGET_INFEASIBLE"
    assert not hasattr(error.value, "verdict")


async def test_actual_reservations_include_lost_replies_and_snapshot_is_read_only(tmp_path):
    budget = assessment.WireBudget(tmp_path / "attempts.jsonl", limit=3, category="model")
    assert hasattr(budget, "snapshot"), "actual durable snapshot is missing"
    empty = budget.snapshot()
    assert empty.reserved_count == 0 and not budget.path.exists()
    request = httpx.Request("POST", "https://api.deepseek.com/chat/completions")
    await budget.before_request(request)
    await budget.before_request(request)
    before = budget.path.read_bytes()
    snap = assessment.WireBudget(budget.path, limit=3, category="model").snapshot()
    assert snap.reserved_count == snap.last_ordinal == 2 and snap.remaining == 1
    assert budget.path.read_bytes() == before
    assert budget.snapshot() == snap


@pytest.mark.parametrize("change", ["tail", "ordinal", "bool", "extra", "host", "time"])
def test_uncertain_journal_cannot_create_a_snapshot(tmp_path, change):
    budget = assessment.WireBudget(tmp_path / "attempts.jsonl", limit=3, category="model")
    assert hasattr(budget, "snapshot"), "actual durable snapshot is missing"
    row = {
        "attempt": 1,
        "category": "model",
        "reserved_at": "2026-11-22T00:00:00+00:00",
        "host": "api.deepseek.com",
        "outcome": "DISPATCH_RESERVED_RESPONSE_NOT_YET_OBSERVED",
    }
    if change == "ordinal":
        row["attempt"] = 2
    elif change == "bool":
        row["attempt"] = True
    elif change == "extra":
        row["invented"] = "value"
    elif change == "host":
        row["host"] = "foreign.example"
    elif change == "time":
        row["reserved_at"] = "2026-11-22T00:00:00"
    budget.path.write_text(json.dumps(row) + ("" if change == "tail" else "\n"))
    before = budget.path.read_bytes()
    with pytest.raises(ValueError):
        budget.snapshot()
    assert budget.path.read_bytes() == before


async def test_corrupt_complete_json_tail_blocks_dispatch_without_repair(tmp_path):
    budget = assessment.WireBudget(tmp_path / "attempts.jsonl", limit=3, category="model")
    budget.path.write_text(
        json.dumps(
            {
                "attempt": 1,
                "category": "model",
                "reserved_at": "2026-11-22T00:00:00+00:00",
                "host": "api.deepseek.com",
                "outcome": "DISPATCH_RESERVED_RESPONSE_NOT_YET_OBSERVED",
            }
        )
    )
    before = budget.path.read_bytes()
    with pytest.raises(ValueError):
        await budget.before_request(
            httpx.Request("POST", "https://api.deepseek.com/chat/completions")
        )
    assert budget.path.read_bytes() == before


async def test_known_infeasible_floor_stops_before_research_dispatch(tmp_path, monkeypatch):
    api, _ = budget_api()

    class RecordedDeepSeek(RecordedLLM):
        observations = ()
        diagnostics = ()

    provider = RecordedDeepSeek(understanding_responses())
    monkeypatch.setattr(assessment, "DeepSeekProvider", lambda *a, **k: provider)

    async def prepared(*a, **k):
        return SimpleNamespace(graph=graph_with_targets(17))

    monkeypatch.setattr(assessment.PreparedUnderstanding, "prepare", prepared)

    def forbidden(*a, **k):
        pytest.fail("research/pipeline must not start for known infeasible work")

    monkeypatch.setattr(assessment, "run_vertical_slice", forbidden)
    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded",
            "password": "private-test-password",
            "max_model_calls": 33,
            "max_report_calls": 0,
        }
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("dispatch"))
    ) as client:
        with pytest.raises(api.AssessmentBudgetInfeasible):
            await assessment._run_with_clients(
                make_fixture().request,
                settings=settings,
                data_dir=tmp_path,
                progress=lambda _: None,
                model_client=client,
                research_client=client,
            )
    plan = json.loads((tmp_path / "execution-budget-plan-v1.json").read_text())
    assert plan["first_pass_calls"] == 34 and plan["known_mandatory_calls"] == 37
    assert provider.requests == []
    assert not (tmp_path / "runs").exists()


async def test_composition_preserves_native_combination_target_identity(tmp_path, monkeypatch):
    from novelty_harness.evidence.mapping.dimensions import build_combination_comparison_profile
    from novelty_harness.intake.pipeline import UnderstandingComponents
    from novelty_harness.runtime.semantic.structured import SemanticRunner

    responses = understanding_responses()
    combo = {
        "combination": {
            "combination_id": "combo_exact",
            "label": "Whole configuration",
            "statement": make_fixture().request.input_text,
            "member_ids": ["mcu_control", "mcu_status"],
            "relationships": [],
            "provenance": make_fixture().idea.provenance.model_dump(),
        },
        "source_support": [make_fixture().request.input_text],
    }
    for task in ["decompose_a", "decompose_b", "criticize_mcus"]:
        responses[task]["combinations"] = [deepcopy(combo)]
    prepared = await assessment.PreparedUnderstanding.prepare(
        make_fixture().request,
        components=UnderstandingComponents(SemanticRunner(RecordedLLM(responses))),
        failure_dir=tmp_path / "native-preparation",
    )
    expected = {m.mcu_id for m in prepared.graph.mcus} | {
        build_combination_comparison_profile(c, prepared.graph.mcus).target_id
        for c in prepared.graph.combinations
    }

    async def replay(*a, **k):
        return prepared

    monkeypatch.setattr(assessment.PreparedUnderstanding, "prepare", replay)

    class RecordedDeepSeek(RecordedLLM):
        observations = ()
        diagnostics = ()

    monkeypatch.setattr(assessment, "DeepSeekProvider", lambda *a, **k: RecordedDeepSeek({}))

    class Captured(Exception):
        pass

    async def capture(**kwargs):
        assert set(kwargs["phase7"].target_roles) == expected
        raise Captured

    monkeypatch.setattr(assessment, "run_vertical_slice", capture)
    settings = AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded",
            "password": "private-test-password",
            "max_model_calls": 33,
            "max_report_calls": 0,
        }
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("dispatch"))
    ) as client:
        with pytest.raises(Captured):
            await assessment._run_with_clients(
                make_fixture().request,
                settings=settings,
                data_dir=tmp_path / "operation",
                progress=lambda _: None,
                model_client=client,
                research_client=client,
            )


def test_recorded_measurements_cannot_exceed_claimed_protocol_capacity():
    _, contracts = budget_api()
    capacity = contracts.ProtocolCapacityV1(
        status="REVIEWED",
        unit="BYTES",
        max_input=100,
        max_output=100,
        qualification_ref="local-fixture-protocol",
    )
    measurement = contracts.ProtocolMeasurementV1(
        target_ids=("mcu_one",),
        request_digest="c" * 64,
        input_units=101,
        output_units=1,
        measurement_ref="complete-request",
    )
    with pytest.raises(ValueError, match="protocol|capacity|fit"):
        contracts.BatchPartitionPolicyV1(
            profile="phase7-role-batch-v1",
            target_ids=("mcu_one",),
            groups=(("mcu_one",),),
            capacity=capacity,
            measurements=(measurement,),
        )


async def test_one_new_judge_with_one_remaining_reservation_dispatches_once(tmp_path):
    api, contracts, graph, partition, pending = planning(8)
    completed = tuple(
        o.model_copy(update={"status": "COMPLETED", "receipt_refs": (receipt(contracts, o),)})
        for o in pending.obligations
    )
    judge = api.make_call_obligation(
        pending.scope,
        stage="JUDGE",
        operation_key="last_judge",
        target_ids=(partition.target_ids[0],),
    )
    pending = pending.model_copy(update={"obligations": (*completed, judge)})
    budget = assessment.WireBudget(tmp_path / "attempts.jsonl", limit=3, category="model")
    observed = []

    def transport(request):
        observed.append(request)
        return httpx.Response(200, json={"recorded": True})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(transport), event_hooks={"request": [budget.before_request]}
    ) as client:
        for _ in range(2):
            await client.post(
                "https://api.deepseek.com/chat/completions", json={"recorded": "earlier"}
            )
        plan = api.plan_execution_budget(
            graph=graph, snapshot=budget.snapshot(), partition=partition, pending=pending
        )
        assert plan.first_pass_calls == 0 and plan.known_mandatory_calls == 1
        api.require_budget_feasible(plan)
        await client.post("https://api.deepseek.com/chat/completions", json={"recorded": "judge"})
        assert len(observed) == 3 and budget.snapshot().reserved_count == 3
        from novelty_harness.ports.retrieval_audit import BudgetExhausted

        with pytest.raises(BudgetExhausted):
            await client.post(
                "https://api.deepseek.com/chat/completions", json={"recorded": "denied"}
            )
    assert len(observed) == 3 and budget.snapshot().remaining == 0
