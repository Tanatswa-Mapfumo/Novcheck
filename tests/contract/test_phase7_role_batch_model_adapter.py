"""A batch adapter has one actual recorded HTTP dispatch per native attempt."""

import importlib
import importlib.util

import pytest

from novelty_harness.application.execution_budget import partition_targets
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.fixtures.phase7_batch_transport import recorded_batch_transport
from tests.unit.evidence.graph import test_phase7_batches as native

native_source = native.native_source
world = native.world


def adapter_api():
    name = "novelty_harness.application.phase7_batch_model_adapter"
    assert importlib.util.find_spec(name) is not None, "single-attempt batch adapter missing"
    return importlib.import_module(name)


def configured(world, transport, role):
    repository, run, packet = world
    m = adapter_api()
    cls = m.BatchProsecutionModelAdapter if role == "PROSECUTION" else m.BatchDefenseModelAdapter
    port = cls(transport.runner, repository=repository)
    partition = partition_targets(tuple(packet.target_ids))
    config = native.batch_api().make_role_batch_configuration(
        run,
        packet,
        role=role,
        target_ids=partition.groups[0],
        partition=partition,
        configuration=port.execution_configuration,
    )
    attempt = native.begin(world, config)
    return port, config, attempt


@pytest.mark.parametrize("role", ["PROSECUTION", "DEFENSE"])
@pytest.mark.asyncio
async def test_one_semantic_attempt_binds_actual_response_reservation_and_full_packet(
    world, tmp_path, role
):
    adapter_api()
    async with recorded_batch_transport(world, tmp_path) as t:
        port, config, attempt = configured(world, t, role)
        completed = await port.propose(world[2], target_ids=config.target_ids, attempt=attempt)
        assert len(t.seen) == 1 and t.budget.snapshot().reserved_count == 1
        assert len(completed.response.items) == len(config.target_ids)
        assert completed.outcome.invocation_id == attempt.invocation_id
        assert completed.outcome.semantic_request_hash == attempt.semantic_request_hash
        assert completed.outcome.response_hash == canonical_hash(t.seen[0]["value"])
        assert completed.outcome.reservation_id is not None
        assert completed.outcome.audit.request_hash == attempt.semantic_request_hash
        world[0].record_role_batch_outcome(world[1].run_id, completed.outcome)
        assert len(world[0].load_role_batch_closure(world[1].run_id).outcomes) == 1


@pytest.mark.parametrize(
    "invalid",
    [
        "missing",
        "extra",
        "duplicate",
        "foreign_context",
        "foreign_target",
        "foreign_evidence",
        "authority",
        "schema",
    ],
)
@pytest.mark.asyncio
async def test_invalid_whole_response_is_observed_rejection_without_adapter_retry(
    world, tmp_path, invalid
):
    m = adapter_api()

    def mutate(value, seen, count):
        items = value["items"]
        if invalid == "missing":
            items.pop()
        elif invalid == "extra":
            items.append({**items[0], "target_id": "mcu_extra"})
        elif invalid == "duplicate":
            items.append(items[0])
        elif invalid == "foreign_context":
            items[0]["assessment_context_id"] = "ctx_foreign"
        elif invalid == "foreign_target":
            items[0]["target_id"] = "mcu_foreign"
        elif invalid == "foreign_evidence":
            from tests.unit.adjudication.test_roles import valid_case

            case = valid_case(world[2]).model_dump(mode="json")
            case["challenges"][0]["passage_ids"] = ["pass_fabricated"]
            index = next(
                i for i, item in enumerate(items) if item["target_id"] == case["target_id"]
            )
            items[index] = case
        elif invalid == "authority":
            value["execution"] = {"reservation_id": "forged"}
        else:
            items[0]["challenges"] = "invalid"
        return value

    async with recorded_batch_transport(world, tmp_path, mutate=mutate) as t:
        port, config, attempt = configured(world, t, "PROSECUTION")
        with pytest.raises(m.RoleBatchModelOutputError) as caught:
            await port.propose(world[2], target_ids=config.target_ids, attempt=attempt)
        assert len(t.seen) == 1
        outcome = caught.value.outcome
        assert outcome.status == "REJECTED"
        assert outcome.failure_code in {"SCHEMA_REJECTED", "NATIVE_REJECTED"}
        world[0].record_role_batch_outcome(world[1].run_id, outcome)
        assert world[0].load_role_batch_closure(world[1].run_id).items == ()


@pytest.mark.asyncio
async def test_response_from_wrong_semantic_configuration_never_dispatches(world, tmp_path):
    adapter_api()
    async with recorded_batch_transport(world, tmp_path) as t:
        port, config, attempt = configured(world, t, "PROSECUTION")
        with pytest.raises(ValueError):
            await port.propose(world[2], target_ids=("mcu_foreign",), attempt=attempt)
        assert t.seen == []


@pytest.mark.asyncio
async def test_gate_d_input_gap_is_clarified_while_actual_parent_json_is_preserved(world, tmp_path):
    adapter_api()
    from tests.unit.adjudication.test_gate_d_research_origin import disguised_gap

    def mutate(value, seen, count):
        item = value["items"][0]
        gap = disguised_gap(world[2], item["target_id"])
        item["research_gaps"] = [gap.model_dump(mode="json")]
        item["research_gap_ids"] = [gap.request_id]
        return value

    async with recorded_batch_transport(world, tmp_path, mutate=mutate) as t:
        port, config, attempt = configured(world, t, "PROSECUTION")
        completed = await port.propose(world[2], target_ids=config.target_ids, attempt=attempt)
        assert completed.response.items[0].input_need_ids
        assert completed.response.items[0].research_gap_ids == ()
        world[0].record_role_batch_outcome(world[1].run_id, completed.outcome)
        stored = world[0].load_role_batch_closure(world[1].run_id).outcomes[0]
        assert stored.response == t.seen[0]["value"]
        assert stored.response["items"][0]["research_gap_ids"] == ["p7gap_disguised_input"]


@pytest.mark.asyncio
async def test_provider_transport_failure_is_unknown_and_never_retried(world, tmp_path):
    import httpx

    m = adapter_api()

    def fail(value, seen, count):
        raise httpx.ReadTimeout("recorded transport interruption")

    async with recorded_batch_transport(world, tmp_path, mutate=fail) as t:
        port, config, attempt = configured(world, t, "PROSECUTION")
        with pytest.raises(m.RoleBatchModelOutputError) as caught:
            await port.propose(world[2], target_ids=config.target_ids, attempt=attempt)
        assert len(t.seen) == 1 and t.budget.snapshot().reserved_count == 1
        assert caught.value.outcome.status == "UNKNOWN"
        assert caught.value.outcome.failure_code == "PROVIDER_FAILURE"
        world[0].record_role_batch_outcome(world[1].run_id, caught.value.outcome)
        with pytest.raises(ValueError):
            world[0].begin_role_batch_attempt(world[1].run_id, config.configuration_id)
        assert world[0].load_role_batch_closure(world[1].run_id).items == ()
