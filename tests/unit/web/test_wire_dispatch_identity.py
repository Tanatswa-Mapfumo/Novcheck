"""Task-local dispatch binding only; pure controls grant no native authority."""

import asyncio
import hashlib
import importlib
import importlib.util
import json
import os
from contextlib import closing
from pathlib import Path

import httpx
import pytest
from sqlalchemy import event, text

from novelty_harness.adjudication.batch_models import RoleBatchAttemptOutcomeV1, RoleBatchAttemptV1
from novelty_harness.adjudication.models import Phase7RunState
from novelty_harness.domain.base import utc_now
from novelty_harness.domain.enums import TraceStatus
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.ports.models import ProviderCallMetadata
from novelty_harness.runtime.semantic.structured import SemanticCallAudit
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json
from novelty_harness.web.assessment import WireBudget
from tests.unit.evidence.graph import test_phase7_batches as native

native_source = native.native_source
world = native.world


def dispatch_api():
    name = "novelty_harness.runtime.dispatch_identity"
    assert importlib.util.find_spec(name) is not None, "task-local native dispatch binding missing"
    return importlib.import_module(name)


def test_wire_record_is_provider_neutral_without_authorizing_an_endpoint():
    from novelty_harness.adjudication.batch_models import WireReservationV2

    record = WireReservationV2(
        assessment_id="asm_record",
        assessment_context_id="ctx_record",
        phase6_snapshot_id="snapshot_record",
        run_id="run_record",
        journal_id="journal_record",
        journal_scope="model",
        attempt=1,
        reservation_id="reservation_record",
        invocation_id="invocation_record",
        configuration_id="configuration_record",
        reserved_at=utc_now(),
        wire_request_digest="e" * 64,
        host="other-model.example.invalid",
    )
    assert record.host == "other-model.example.invalid"


def intent_for(api, suffix):
    attempt = RoleBatchAttemptV1(
        assessment_id="asm_" + suffix,
        assessment_context_id="ctx_" + suffix,
        phase6_snapshot_id="snapshot_" + suffix,
        run_id="run_" + suffix,
        case_id="case_" + suffix,
        invocation_id="invocation_" + suffix,
        configuration_id="configuration_" + suffix,
        attempt_number=1,
        semantic_request_hash="a" * 64,
        created_at=utc_now(),
    )
    return api.ModelDispatchIntentV1.from_attempt(attempt)


def test_nested_dispatch_binding_restores_prior_intent_and_exception_state():
    api = dispatch_api()
    first, second = intent_for(api, "one"), intent_for(api, "two")
    # This sentinel is never dispatched; native journal validation is a separate control.
    journal = object()
    assert api.current_dispatch_intent() is None
    with api.bind_dispatch_intent(first, journal=journal):
        assert api.current_dispatch_intent() == first
        with pytest.raises(ValueError, match="stop"):
            with api.bind_dispatch_intent(second, journal=journal):
                assert api.current_dispatch_intent() == second
                raise ValueError("stop")
        assert api.current_dispatch_intent() == first
    assert api.current_dispatch_intent() is None


@pytest.mark.asyncio
async def test_concurrent_role_contexts_cannot_overwrite_dispatch_identity():
    api = dispatch_api()
    first, second = intent_for(api, "prosecution"), intent_for(api, "defense")
    ready = 0
    both_ready = asyncio.Event()

    async def observe(intent):
        nonlocal ready
        with api.bind_dispatch_intent(intent, journal=object()):
            ready += 1
            if ready == 2:
                both_ready.set()
            await asyncio.wait_for(both_ready.wait(), timeout=2)
            await asyncio.sleep(0)
            return api.current_dispatch_intent()

    results = await asyncio.gather(observe(first), observe(second))
    assert results == [first, second]
    assert api.current_dispatch_intent() is None


@pytest.mark.asyncio
async def test_cancelled_dispatch_scope_does_not_leak_into_parent_or_later_work():
    api = dispatch_api()
    intent = intent_for(api, "cancelled")
    entered = asyncio.Event()
    never = asyncio.Event()

    async def waiting():
        with api.bind_dispatch_intent(intent, journal=object()):
            entered.set()
            await never.wait()

    task = asyncio.create_task(waiting())
    await asyncio.wait_for(entered.wait(), timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert api.current_dispatch_intent() is None


@pytest.fixture
def boundary(world, tmp_path):
    repository, run, _ = world
    assert hasattr(repository, "role_batch_dispatch_journal"), (
        "native dispatch journal port missing"
    )
    journal = repository.role_batch_dispatch_journal(run.run_id)
    return journal, WireBudget(tmp_path / "wire.jsonl", limit=8, category="model")


def native_intent(world, role="PROSECUTION"):
    api = dispatch_api()
    configuration = native.config_for(world, role)
    attempt = native.begin(world, configuration)
    return api.ModelDispatchIntentV1.from_attempt(attempt)


def durable_closure(world):
    repository, run, _ = world
    with closing(
        SqlAlchemyEvidenceGraphRepository(Path(repository.engine.url.database))
    ) as reopened:
        return reopened.load_role_batch_closure(run.run_id)


async def recorded_post(budget, *, extra_hooks=(), body=b"non-confidential-wire-marker"):
    calls = []

    def transport(request):
        calls.append(request)
        return httpx.Response(200, json={"recorded": True})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(transport),
        event_hooks={"request": [budget.before_request, *extra_hooks]},
    ) as client:
        await client.post("https://api.deepseek.com/chat/completions", content=body)
    return calls


@pytest.mark.asyncio
async def test_native_intent_and_exact_mirror_are_committed_before_transport(world, boundary):
    api = dispatch_api()
    journal, budget = boundary
    intent = native_intent(world)
    calls = []

    def transport(request):
        snapshot = WireBudget(budget.path, limit=8, category="model").snapshot()
        closure = durable_closure(world)
        assert snapshot.reserved_count == 1
        assert len(closure.attempts) == len(closure.reservations) == 1
        reservation = closure.reservations[0]
        assert reservation.invocation_id == intent.attempt.invocation_id
        assert reservation.configuration_id == intent.attempt.configuration_id
        assert closure.outcomes == closure.items == ()
        calls.append(request)
        return httpx.Response(200, json={"recorded": True})

    with api.bind_dispatch_intent(intent, journal=journal):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(transport),
            event_hooks={"request": [budget.before_request]},
        ) as client:
            await client.post("https://api.deepseek.com/chat/completions", content=b"wire-body")
    assert len(calls) == 1
    rows = [json.loads(line) for line in budget.path.read_text().splitlines()]
    assert rows[0]["contract_kind"] == "wire-reservation-v2"
    assert rows[0]["attempt"] == 1
    assert rows[0]["invocation_id"] == intent.attempt.invocation_id


@pytest.mark.asyncio
async def test_death_before_reservation_is_not_dispatch(world, boundary, monkeypatch):
    api = dispatch_api()
    journal, budget = boundary
    intent = native_intent(world)
    calls = []
    original = os.open

    def fail_open(path, flags, *args, **kwargs):
        if Path(path) == budget.path and flags & os.O_CREAT:
            raise OSError("injected before append")
        return original(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", fail_open)
    with api.bind_dispatch_intent(intent, journal=journal):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: calls.append(request) or httpx.Response(200)
            ),
            event_hooks={"request": [budget.before_request]},
        ) as client:
            with pytest.raises(OSError, match="before append"):
                await client.post("https://api.deepseek.com/chat/completions", content=b"body")
    assert calls == []
    assert budget.snapshot().reserved_count == 0
    closure = durable_closure(world)
    assert len(closure.attempts) == 1
    assert closure.reservations == closure.outcomes == closure.items == ()


@pytest.mark.parametrize("failpoint", ["after_fsync", "mirror_write"])
@pytest.mark.asyncio
async def test_death_after_fsync_keeps_unknown_charged_attempt(
    world, boundary, monkeypatch, failpoint
):
    api = dispatch_api()
    repository, _, _ = world
    journal, budget = boundary
    intent = native_intent(world)
    calls = []
    original = os.fsync

    def fail_after_sync(descriptor):
        original(descriptor)
        if os.fstat(descriptor).st_ino == budget.path.stat().st_ino:
            raise RuntimeError("injected after fsync")

    def fail_mirror(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("INSERT INTO phase7_wire_reservations"):
            raise RuntimeError("injected mirror write")

    if failpoint == "after_fsync":
        monkeypatch.setattr(os, "fsync", fail_after_sync)
    else:
        event.listen(repository.engine, "before_cursor_execute", fail_mirror)
    try:
        with api.bind_dispatch_intent(intent, journal=journal):
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(
                    lambda request: calls.append(request) or httpx.Response(200)
                ),
                event_hooks={"request": [budget.before_request]},
            ) as client:
                with pytest.raises(RuntimeError, match="injected"):
                    await client.post("https://api.deepseek.com/chat/completions", content=b"body")
    finally:
        if failpoint == "after_fsync":
            monkeypatch.setattr(os, "fsync", original)
        else:
            event.remove(repository.engine, "before_cursor_execute", fail_mirror)
    before = budget.path.read_bytes()
    assert budget.snapshot().reserved_count == 1
    closure = durable_closure(world)
    assert closure.reservations == closure.items == ()
    assert calls == []
    other = native_intent(world, "DEFENSE")
    with api.bind_dispatch_intent(other, journal=journal):
        with pytest.raises(ValueError, match="mirror|accounting|prefix"):
            await recorded_post(budget)
    assert budget.path.read_bytes() == before
    assert budget.snapshot().reserved_count == 1


@pytest.mark.asyncio
async def test_after_mirror_before_transport_preserves_charge_without_dispatch(world, boundary):
    api = dispatch_api()
    journal, budget = boundary
    intent = native_intent(world)
    calls = []

    async def fail_after_mirror(_request):
        raise RuntimeError("injected before transport")

    with api.bind_dispatch_intent(intent, journal=journal):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: calls.append(request) or httpx.Response(200)
            ),
            event_hooks={"request": [budget.before_request, fail_after_mirror]},
        ) as client:
            with pytest.raises(RuntimeError, match="before transport"):
                await client.post("https://api.deepseek.com/chat/completions", content=b"body")
    assert calls == []
    assert budget.snapshot().reserved_count == 1
    closure = durable_closure(world)
    assert len(closure.reservations) == 1
    assert closure.outcomes == closure.items == ()


@pytest.mark.asyncio
async def test_after_transport_before_response_is_unknown_and_cannot_redispatch(world, boundary):
    api = dispatch_api()
    journal, budget = boundary
    intent = native_intent(world)
    calls = []

    def fail_response(request):
        calls.append(request)
        raise httpx.ReadError("recorded response lost", request=request)

    with api.bind_dispatch_intent(intent, journal=journal):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(fail_response),
            event_hooks={"request": [budget.before_request]},
        ) as client:
            with pytest.raises(httpx.ReadError):
                await client.post("https://api.deepseek.com/chat/completions", content=b"body")
        with pytest.raises(ValueError, match="dispatch|reservation|once|already"):
            await recorded_post(budget)
    assert len(calls) == 1
    assert budget.snapshot().reserved_count == 1
    assert len(durable_closure(world).reservations) == 1
    assert durable_closure(world).items == ()


@pytest.mark.asyncio
async def test_two_role_contexts_bind_distinct_exact_reservations(world, boundary):
    api = dispatch_api()
    journal, budget = boundary
    first, second = native_intent(world), native_intent(world, "DEFENSE")

    async def dispatch(intent):
        with api.bind_dispatch_intent(intent, journal=journal):
            await asyncio.sleep(0)
            calls = await recorded_post(budget, body=intent.attempt.invocation_id.encode())
            assert len(calls) == 1

    await asyncio.gather(dispatch(first), dispatch(second))
    closure = durable_closure(world)
    assert {row.invocation_id for row in closure.reservations} == {
        first.attempt.invocation_id,
        second.attempt.invocation_id,
    }
    assert {row.attempt for row in closure.reservations} == {1, 2}
    assert budget.snapshot().reserved_count == 2
    assert api.current_dispatch_intent() is None


@pytest.mark.asyncio
async def test_mixed_legacy_and_v2_snapshot_counts_without_rewriting(world, boundary):
    api = dispatch_api()
    journal, budget = boundary
    assert len(await recorded_post(budget)) == 1
    legacy_bytes = budget.path.read_bytes()
    intent = native_intent(world)
    with api.bind_dispatch_intent(intent, journal=journal):
        assert len(await recorded_post(budget)) == 1
    before = budget.path.read_bytes()
    assert before.startswith(legacy_bytes)
    restored = WireBudget(budget.path, limit=8, category="model")
    assert restored.snapshot().reserved_count == 2
    assert restored.snapshot().remaining == 6
    assert budget.path.read_bytes() == before
    assert len(durable_closure(world).reservations) == 1


@pytest.mark.asyncio
async def test_corrupt_tail_blocks_dispatch_without_repair(world, boundary):
    api = dispatch_api()
    journal, budget = boundary
    await recorded_post(budget)
    budget.path.write_bytes(budget.path.read_bytes().rstrip(b"\n"))
    before = budget.path.read_bytes()
    with api.bind_dispatch_intent(native_intent(world), journal=journal):
        with pytest.raises(ValueError, match="tail|accounting|incomplete"):
            await recorded_post(budget)
    assert budget.path.read_bytes() == before
    assert durable_closure(world).reservations == ()


@pytest.mark.asyncio
async def test_identical_authorized_later_attempt_has_new_identity(world, boundary):
    api = dispatch_api()
    repository, run, packet = world
    journal, budget = boundary
    first = native_intent(world)
    with api.bind_dispatch_intent(first, journal=journal):
        await recorded_post(budget, body=b"identical non-secret body")
    repository.transition_phase7_run(
        run.run_id, expected_state=Phase7RunState.CASE_BUILT, next_state=Phase7RunState.FAILED
    )
    # A separate explicitly initiated offline operation; never automatic live resume.
    later = repository.begin_phase7_run(
        packet.assessment_context_id, attempt_token="later-explicit"
    )
    later_world = (repository, later, packet)
    second = native_intent(later_world)
    with api.bind_dispatch_intent(
        second, journal=repository.role_batch_dispatch_journal(later.run_id)
    ):
        await recorded_post(budget, body=b"identical non-secret body")
    old, new = durable_closure(world), durable_closure(later_world)
    assert first.attempt.invocation_id != second.attempt.invocation_id
    assert old.reservations[0].reservation_id != new.reservations[0].reservation_id
    assert old.reservations[0].wire_request_digest == new.reservations[0].wire_request_digest
    assert budget.snapshot().reserved_count == 2
    assert old.items == new.items == ()


@pytest.mark.asyncio
async def test_native_checkpoint_retains_complete_legacy_prefix_and_survives_later_append(
    world, boundary
):
    journal, budget = boundary
    await recorded_post(budget, body=b"legacy one")
    await recorded_post(budget, body=b"legacy two")
    before = budget.path.read_bytes()
    checkpoint = budget.checkpoint(journal)
    assert checkpoint.last_ordinal == checkpoint.reserved_count == len(checkpoint.rows) == 2
    assert [row["attempt"] for row in checkpoint.rows] == [1, 2]
    assert budget.path.read_bytes() == before
    assert durable_closure(world).checkpoints == (checkpoint,)
    await recorded_post(budget, body=b"report-stage append")
    assert budget.snapshot().reserved_count == 3
    assert durable_closure(world).checkpoints == (checkpoint,)


@pytest.mark.asyncio
async def test_checkpoint_cannot_seal_a_charged_unobserved_attempt(world, boundary):
    api = dispatch_api()
    journal, budget = boundary
    with api.bind_dispatch_intent(native_intent(world), journal=journal):
        await recorded_post(budget)
    with pytest.raises(ValueError, match="unknown|outcome|active|quiesc"):
        budget.checkpoint(journal)
    assert budget.snapshot().reserved_count == 1
    assert durable_closure(world).checkpoints == ()


@pytest.mark.asyncio
async def test_checkpoint_replay_rejects_missing_prefix_metadata(world, boundary):
    repository, _, _ = world
    journal, budget = boundary
    await recorded_post(budget)
    checkpoint = budget.checkpoint(journal)
    with repository.engine.begin() as connection:
        connection.execute(
            text("DELETE FROM phase7_wire_checkpoint_rows WHERE checkpoint_id=:identifier"),
            {"identifier": checkpoint.checkpoint_id},
        )
    with pytest.raises(ValueError, match="checkpoint|prefix|metadata"):
        budget.checkpoint(journal)


@pytest.mark.asyncio
async def test_bound_intent_cannot_authorize_an_unconfigured_endpoint(world, boundary):
    api = dispatch_api()
    journal, budget = boundary
    calls = []
    with api.bind_dispatch_intent(native_intent(world), journal=journal):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: calls.append(request) or httpx.Response(200)
            ),
            event_hooks={"request": [budget.before_request]},
        ) as client:
            with pytest.raises(ValueError, match="endpoint|configured"):
                await client.post(
                    "https://other-model.example.invalid/chat/completions", content=b"body"
                )
    assert calls == []
    assert budget.snapshot().reserved_count == 0
    assert durable_closure(world).reservations == ()


async def recorded_role_outcome(world, boundary, role, calls):
    """Audit one actual recorded HTTP reply; no live model or invented extra call."""
    api = dispatch_api()
    repository, run, packet = world
    journal, budget = boundary
    configuration = native.config_for(world, role)
    attempt = native.begin(world, configuration)
    intent = api.ModelDispatchIntentV1.from_attempt(attempt)
    request = native.batch_api().role_batch_request(configuration, packet, attempt.attempt_number)

    def transport(actual):
        calls.append(actual)
        return httpx.Response(200, json=native.response_for(world, configuration))

    started = utc_now()
    with api.bind_dispatch_intent(intent, journal=journal):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(transport),
            event_hooks={"request": [budget.before_request]},
        ) as client:
            response = await client.post(
                "https://api.deepseek.com/chat/completions", content=canonical_json(request)
            )
    finished = utc_now()
    reservation = journal.reservation_for(intent)
    assert reservation is not None
    data = response.json()
    audit = SemanticCallAudit(
        task_name=request["task"],
        prompt_version=configuration.prompt_version,
        request_hash=canonical_hash(request),
        response_hash=canonical_hash(data),
        validation_state="VALIDATED",
        call=ProviderCallMetadata(
            provider_name=configuration.provider_name,
            started_at=started,
            finished_at=finished,
            request_hash=hashlib.sha256(calls[-1].content).hexdigest(),
            status=TraceStatus.SUCCESS,
        ),
    )
    repository.record_role_batch_outcome(
        run.run_id,
        RoleBatchAttemptOutcomeV1(
            invocation_id=attempt.invocation_id,
            status="ACCEPTED",
            reservation_id=reservation.reservation_id,
            semantic_request_hash=attempt.semantic_request_hash,
            wire_request_digest=reservation.wire_request_digest,
            response=data,
            response_hash=canonical_hash(data),
            audit=audit,
        ),
    )
    return attempt


@pytest.mark.asyncio
async def test_before_pair_publication_failure_retains_actual_wire_parents_without_children(
    world, boundary
):
    repository, run, _ = world
    _, budget = boundary
    calls = []
    prosecution = await recorded_role_outcome(world, boundary, "PROSECUTION", calls)
    defense = await recorded_role_outcome(world, boundary, "DEFENSE", calls)

    def fail_before_children(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("INSERT INTO phase7_artifacts"):
            raise RuntimeError("injected before pair publication")

    event.listen(repository.engine, "before_cursor_execute", fail_before_children)
    try:
        with pytest.raises(RuntimeError, match="before pair publication"):
            repository.record_batch_role_pair(
                run.run_id, prosecution.invocation_id, defense.invocation_id
            )
    finally:
        event.remove(repository.engine, "before_cursor_execute", fail_before_children)
    reopened = durable_closure(world)
    assert len(calls) == budget.snapshot().reserved_count == 2
    assert len(reopened.attempts) == len(reopened.reservations) == len(reopened.outcomes) == 2
    assert reopened.items == ()
    assert repository.load_phase7_run(run.run_id).state == Phase7RunState.CASE_BUILT


@pytest.mark.asyncio
async def test_missing_predispatch_mirror_cannot_be_backfilled_from_a_forged_response(
    world, boundary
):
    api = dispatch_api()
    repository, run, _ = world
    journal, budget = boundary
    configuration = native.config_for(world)
    attempt = native.begin(world, configuration)
    intent = api.ModelDispatchIntentV1.from_attempt(attempt)
    calls = []

    def fail_mirror(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("INSERT INTO phase7_wire_reservations"):
            raise RuntimeError("injected missing mirror")

    event.listen(repository.engine, "before_cursor_execute", fail_mirror)
    try:
        with api.bind_dispatch_intent(intent, journal=journal):
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(
                    lambda request: calls.append(request) or httpx.Response(200)
                ),
                event_hooks={"request": [budget.before_request]},
            ) as client:
                with pytest.raises(RuntimeError, match="missing mirror"):
                    await client.post("https://api.deepseek.com/chat/completions", content=b"body")
    finally:
        event.remove(repository.engine, "before_cursor_execute", fail_mirror)
    (row,) = [json.loads(line) for line in budget.path.read_text().splitlines()]
    forged = native.staged_outcome(world, configuration, attempt, mirror=False).model_copy(
        update={
            "reservation_id": row["reservation_id"],
            "wire_request_digest": row["wire_request_digest"],
        }
    )
    with pytest.raises(ValueError, match="mirror|reservation"):
        repository.record_role_batch_outcome(run.run_id, forged)
    assert calls == []
    assert budget.snapshot().reserved_count == 1
    assert durable_closure(world).outcomes == durable_closure(world).items == ()


@pytest.mark.asyncio
async def test_wire_journal_and_native_mirror_exclude_body_and_authorization_text(world, boundary):
    api = dispatch_api()
    journal, budget = boundary
    intent = native_intent(world)
    body_marker = "NONCONFIDENTIAL_BODY_SENTINEL_NOT_JOURNAL_DATA"
    header_marker = "TEST_AUTH_SENTINEL_NOT_A_REAL_KEY"
    with api.bind_dispatch_intent(intent, journal=journal):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: httpx.Response(200)),
            event_hooks={"request": [budget.before_request]},
        ) as client:
            await client.post(
                "https://api.deepseek.com/chat/completions",
                content=body_marker,
                headers={"Authorization": "Bearer " + header_marker},
            )
    for text_value in (
        budget.path.read_text(),
        canonical_json(durable_closure(world).reservations[0]),
    ):
        assert body_marker not in text_value and header_marker not in text_value
        assert "Authorization" not in text_value
