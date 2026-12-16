"""Additive schema and native batch publication, never a live provider trial."""

import hashlib
import importlib
import importlib.util
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import event, inspect, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from novelty_harness.adjudication.models import Phase7RunState
from novelty_harness.adjudication.repository import Phase7AuthorityError
from novelty_harness.adjudication.roles import DefenseCase, ProsecutionCase
from novelty_harness.application.execution_budget import partition_targets
from novelty_harness.domain.base import utc_now
from novelty_harness.domain.enums import TraceStatus
from novelty_harness.evidence.graph.migrations import ensure_schema, schema_version
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.ports.models import LLMCallConfig, ProviderCallMetadata
from novelty_harness.runtime.semantic.structured import SemanticCallAudit
from novelty_harness.runtime.tracing.hashing import canonical_hash, canonical_json
from tests.integration.test_phase6_evidence_pipeline import graph_database
from tests.unit.adjudication.test_roles import build_packet, scope, valid_case

BATCH_TABLES = {
    "phase7_role_batch_configurations",
    "phase7_role_batch_attempts",
    "phase7_role_batch_attempt_outcomes",
    "phase7_role_batch_items",
    "phase7_wire_reservations",
    "phase7_wire_checkpoints",
    "phase7_wire_checkpoint_rows",
    "phase7_frozen_batch_dependencies",
}


def batch_api():
    name = "novelty_harness.evidence.graph.phase7_batch_store"
    assert importlib.util.find_spec(name) is not None, "native batch repository is missing"
    return importlib.import_module(name)


@pytest.mark.parametrize("failure", [None, "ddl", "metadata"])
def test_schema10_to11_additive_reopen_and_failure_rollback(tmp_path, failure):
    repository = SqlAlchemyEvidenceGraphRepository(tmp_path / "migration.db")
    try:
        with repository.engine.begin() as connection:
            # A real v10 database has no new tables or parent-scope index.
            for name in (
                "phase7_frozen_batch_dependencies",
                "phase7_wire_checkpoint_rows",
                "phase7_role_batch_items",
                "phase7_role_batch_attempt_outcomes",
                "phase7_wire_reservations",
                "phase7_wire_checkpoints",
                "phase7_role_batch_attempts",
                "phase7_role_batch_configurations",
            ):
                connection.exec_driver_sql(f'DROP TABLE IF EXISTS "{name}"')
            connection.exec_driver_sql("DROP INDEX IF EXISTS uq_phase7_run_scope")
            connection.exec_driver_sql("DROP INDEX IF EXISTS uq_phase7_frozen_scope")
            connection.execute(text("UPDATE schema_version SET version=10"))
            connection.exec_driver_sql("CREATE TABLE legacy_bytes (value BLOB NOT NULL)")
            connection.exec_driver_sql("INSERT INTO legacy_bytes VALUES (X'00FF80')")
        old_names = set(inspect(repository.engine).get_table_names()) - {"schema_version"}

        def snapshot():
            with repository.engine.connect() as connection:
                return {
                    name: tuple(
                        tuple(row) for row in connection.exec_driver_sql(f'SELECT * FROM "{name}"')
                    )
                    for name in sorted(old_names)
                }

        before = snapshot()

        def fail(_connection, _cursor, statement, _parameters, _context, _many):
            if (failure == "ddl" and "CREATE TABLE phase7_role_batch_attempts" in statement) or (
                failure == "metadata" and statement.startswith("UPDATE schema_version")
            ):
                raise RuntimeError("injected schema11 failure")

        if failure is not None:
            event.listen(repository.engine, "before_cursor_execute", fail)
            try:
                with pytest.raises(RuntimeError, match="injected schema11"):
                    ensure_schema(repository.engine)
            finally:
                event.remove(repository.engine, "before_cursor_execute", fail)
            assert schema_version(repository.engine) == 10
            assert not BATCH_TABLES & set(inspect(repository.engine).get_table_names())
            assert snapshot() == before
        assert ensure_schema(repository.engine) == 11
        assert BATCH_TABLES <= set(inspect(repository.engine).get_table_names())
        assert snapshot() == before
        assert ensure_schema(repository.engine) == 11
    finally:
        repository.close()
    reopened = SqlAlchemyEvidenceGraphRepository(tmp_path / "migration.db")
    try:
        assert schema_version(reopened.engine) == 11
        with reopened.engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
            assert connection.exec_driver_sql(
                "SELECT value FROM legacy_bytes"
            ).scalar_one() == bytes([0, 255, 128])
    finally:
        reopened.close()


def test_future_schema_refuses_before_any_additive_mutation(tmp_path):
    repository = SqlAlchemyEvidenceGraphRepository(tmp_path / "future.db")
    with repository.engine.begin() as connection:
        connection.execute(text("UPDATE schema_version SET version=12"))
    before = set(inspect(repository.engine).get_table_names())
    with pytest.raises(ValueError, match="newer than supported"):
        ensure_schema(repository.engine)
    assert set(inspect(repository.engine).get_table_names()) == before
    repository.close()


def test_original_schema10_reader_refuses11_without_mutation(tmp_path):
    # Exact trusted local reader source at pre-T4 commit 9c3dc1d, not a rewritten mock.
    source = Path("tests/fixtures/schema10_migrations.py.txt").read_text()
    assert (
        hashlib.sha256(source.encode()).hexdigest()
        == "17a15ea7f79078ff4293bc04c03183a151ce5a0682a1692c78ea2175133de372"
    )
    namespace = {}
    exec(compile(source, "schema10_migrations.py.txt", "exec"), namespace)
    assert namespace["SCHEMA_VERSION"] == 10
    repository = SqlAlchemyEvidenceGraphRepository(tmp_path / "old-reader.db")
    try:
        assert schema_version(repository.engine) == 11
        before = set(inspect(repository.engine).get_table_names())
        with pytest.raises(ValueError, match="11 is newer than supported 10"):
            namespace["ensure_schema"](repository.engine)
        assert schema_version(repository.engine) == 11
        assert set(inspect(repository.engine).get_table_names()) == before
    finally:
        repository.close()


def test_native_batch_methods_are_explicit_and_default_legacy_models_unchanged():
    batch_api()
    for name in (
        "register_role_batch_configuration",
        "begin_role_batch_attempt",
        "record_role_batch_outcome",
        "record_batch_role_pair",
        "load_role_batch_closure",
    ):
        assert hasattr(SqlAlchemyEvidenceGraphRepository, name), name


@pytest.fixture(scope="module")
def native_source(tmp_path_factory):
    batch_api()
    directory = tmp_path_factory.mktemp("batch-native-source")
    packet = build_packet(directory)
    return packet, graph_database(directory)


@pytest.fixture
def world(tmp_path, native_source):
    packet, original = native_source
    database = tmp_path / "batch.db"
    with sqlite3.connect(original) as source, sqlite3.connect(database) as destination:
        source.backup(destination)
    repository = SqlAlchemyEvidenceGraphRepository(database)
    run = repository.begin_phase7_run(packet.assessment_context_id, attempt_token="batch-test")
    try:
        yield repository, run, packet
    finally:
        repository.close()


def config_for(world, role="PROSECUTION", *, max_targets=8, group=0):
    _, run, packet = world
    partition = partition_targets(tuple(sorted(packet.target_ids)), max_targets=max_targets)
    return batch_api().make_role_batch_configuration(
        run,
        packet,
        role=role,
        target_ids=partition.groups[group],
        partition=partition,
        configuration={
            "provider": "recorded",
            "config": LLMCallConfig(model="recorded-model").model_dump(mode="json"),
        },
    )


def response_for(world, configuration):
    _, _, packet = world
    models = importlib.import_module("novelty_harness.adjudication.batch_models")
    if configuration.role == "PROSECUTION":
        return models.BatchProsecutionResponseV1(
            items=tuple(
                ProsecutionCase(**scope(packet, target), case_id="pro_" + target, challenges=())
                for target in configuration.target_ids
            )
        ).model_dump(mode="json")
    return models.BatchDefenseResponseV1(
        items=tuple(
            DefenseCase(**scope(packet, target), case_id="def_" + target, points=())
            for target in configuration.target_ids
        )
    ).model_dump(mode="json")


def begin(world, configuration):
    repository, run, _ = world
    config_id = repository.register_role_batch_configuration(run.run_id, configuration)
    return repository.begin_role_batch_attempt(run.run_id, config_id)


def staged_outcome(world, configuration, attempt, *, response=None, mirror=True, status="ACCEPTED"):
    """Staged offline wire metadata, not proof of the later T5 dispatch protocol."""
    models = importlib.import_module("novelty_harness.adjudication.batch_models")
    rows = importlib.import_module("novelty_harness.evidence.graph.phase7_batch_models")
    repository, run, packet = world
    value = response_for(world, configuration) if response is None else response
    reservation_id = "reservation_" + attempt.invocation_id
    request = batch_api().role_batch_request(configuration, packet, attempt.attempt_number)
    wire_digest = canonical_hash({"offline-physical-request": request})
    if mirror:
        with Session(repository.engine) as session, session.begin():
            ordinal = session.query(rows.Phase7WireReservationRow).count() + 1
            reservation = models.WireReservationV2(
                **{
                    k: getattr(run, k)
                    for k in (
                        "assessment_id",
                        "assessment_context_id",
                        "phase6_snapshot_id",
                        "run_id",
                    )
                },
                journal_id="offline_journal",
                journal_scope="offline_fixture",
                attempt=ordinal,
                reservation_id=reservation_id,
                invocation_id=attempt.invocation_id,
                configuration_id=configuration.configuration_id,
                reserved_at=utc_now(),
                wire_request_digest=wire_digest,
            )
            session.add(
                rows.Phase7WireReservationRow(
                    **batch_api().scope_columns(run),
                    reservation_id=reservation_id,
                    invocation_id=attempt.invocation_id,
                    configuration_id=configuration.configuration_id,
                    journal_id=reservation.journal_id,
                    journal_scope=reservation.journal_scope,
                    ordinal=ordinal,
                    document_json=canonical_json(reservation),
                )
            )
    now = utc_now()
    audit = SemanticCallAudit(
        task_name=request["task"],
        prompt_version=configuration.prompt_version,
        request_hash=canonical_hash(request),
        response_hash=canonical_hash(value),
        validation_state="VALIDATED",
        call=ProviderCallMetadata(
            provider_name="recorded",
            started_at=now,
            finished_at=now,
            request_hash="provider-request-encoding-is-distinct",
            status=TraceStatus.SUCCESS,
        ),
    )
    return models.RoleBatchAttemptOutcomeV1(
        invocation_id=attempt.invocation_id,
        status=status,
        reservation_id=reservation_id,
        semantic_request_hash=canonical_hash(request),
        wire_request_digest=wire_digest,
        response=value,
        response_hash=canonical_hash(value),
        audit=audit,
        failure_code="NATIVE_REJECTED" if status == "REJECTED" else None,
    )


def accepted(world, role, *, max_targets=8, group=0):
    repository, run, _ = world
    configuration = config_for(world, role, max_targets=max_targets, group=group)
    attempt = begin(world, configuration)
    repository.record_role_batch_outcome(run.run_id, staged_outcome(world, configuration, attempt))
    return attempt


@pytest.mark.parametrize(
    "field,value",
    [
        ("assessment_id", "asm_foreign"),
        ("assessment_context_id", "ctx_foreign"),
        ("phase6_snapshot_id", "snapshot_foreign"),
        ("run_id", "run_foreign"),
        ("case_id", "case_foreign"),
        ("packet_digest", "e" * 64),
        ("target_ids", ("mcu_foreign",)),
        ("prompt_hash", "f" * 64),
        ("output_schema_hash", "d" * 64),
    ],
)
def test_native_configuration_rejects_foreign_or_coherently_rehashed_scope(world, field, value):
    repository, run, _ = world
    configuration = config_for(world).model_copy(
        update={field: value, "configuration_id": "pending"}
    )
    with pytest.raises(
        Phase7AuthorityError, match="scope|packet|target|prompt|schema|configuration|partition"
    ):
        repository.register_role_batch_configuration(run.run_id, configuration)


def test_missing_and_foreign_configuration_ids_cannot_begin_attempt(world):
    repository, run, _ = world
    with pytest.raises(Phase7AuthorityError, match="configuration"):
        repository.begin_role_batch_attempt(run.run_id, "missing")
    configuration = config_for(world)
    configuration_id = repository.register_role_batch_configuration(run.run_id, configuration)
    with pytest.raises(Phase7AuthorityError, match="run|scope"):
        repository.begin_role_batch_attempt("missing-run", configuration_id)


@pytest.mark.parametrize(
    "attack",
    ["duplicate", "missing", "extra", "foreign_context", "model_execution", "foreign_evidence"],
)
def test_whole_response_rejects_any_invalid_item_before_publication(world, attack):
    repository, run, packet = world
    configuration = config_for(world)
    attempt = begin(world, configuration)
    response = response_for(world, configuration)
    if attack == "duplicate":
        response["items"].append(response["items"][0])
    elif attack == "missing":
        response["items"].pop()
    elif attack == "extra":
        response["items"].append({**response["items"][0], "target_id": "mcu_foreign"})
    elif attack == "foreign_context":
        response["items"][0]["assessment_context_id"] = "ctx_foreign"
    elif attack == "model_execution":
        response["items"][0]["execution"] = {"invocation_id": attempt.invocation_id}
    else:
        case = valid_case(packet).model_dump(mode="json")
        case["challenges"][0]["passage_ids"] = ["passage_not_in_packet"]
        response["items"] = [
            case if item["target_id"] == case["target_id"] else item for item in response["items"]
        ]
    with pytest.raises(
        Phase7AuthorityError, match="item|response|packet|target|scope|passage|field"
    ):
        repository.record_role_batch_outcome(
            run.run_id, staged_outcome(world, configuration, attempt, response=response)
        )
    assert repository.load_role_batch_closure(run.run_id).items == ()


def test_missing_predispatch_mirror_cannot_be_backfilled_by_response(world):
    repository, run, _ = world
    configuration = config_for(world)
    attempt = begin(world, configuration)
    with pytest.raises(Phase7AuthorityError, match="reservation|mirror"):
        repository.record_role_batch_outcome(
            run.run_id, staged_outcome(world, configuration, attempt, mirror=False)
        )
    assert repository.load_role_batch_closure(run.run_id).items == ()


def test_identical_response_hashes_keep_distinct_actual_attempts_and_rejections(world):
    repository, run, _ = world
    configuration = config_for(world)
    first = begin(world, configuration)
    rejected = staged_outcome(
        world, configuration, first, status="REJECTED", response={"items": []}
    )
    repository.record_role_batch_outcome(run.run_id, rejected)
    second = repository.begin_role_batch_attempt(run.run_id, configuration.configuration_id)
    complete = staged_outcome(
        world, configuration, second, status="REJECTED", response={"items": []}
    )
    repository.record_role_batch_outcome(run.run_id, complete)
    closure = repository.load_role_batch_closure(run.run_id)
    assert (
        first.invocation_id != second.invocation_id
        and first.attempt_number == 1
        and second.attempt_number == 2
    )
    assert rejected.response_hash == complete.response_hash
    assert all(o.status == "REJECTED" for o in closure.outcomes)
    assert len(closure.attempts) == len(closure.outcomes) == len(closure.reservations) == 2
    assert closure.items == ()
    with pytest.raises(Phase7AuthorityError, match="retry|attempt|complete"):
        repository.begin_role_batch_attempt(run.run_id, configuration.configuration_id)


@pytest.mark.parametrize(
    "failure_table", ["phase7_artifacts", "phase7_role_batch_items", "phase7_run_transitions"]
)
def test_pair_publication_rolls_back_every_child_and_transition_preserving_parents(
    world, failure_table
):
    repository, run, _ = world
    prosecution = accepted(world, "PROSECUTION")
    defense = accepted(world, "DEFENSE")
    before = repository.load_role_batch_closure(run.run_id)

    def fail(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("INSERT INTO " + failure_table):
            raise RuntimeError("injected pair publication failure")

    event.listen(repository.engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(RuntimeError, match="injected pair"):
            repository.record_batch_role_pair(
                run.run_id, prosecution.invocation_id, defense.invocation_id
            )
    finally:
        event.remove(repository.engine, "before_cursor_execute", fail)
    assert repository.load_role_batch_closure(run.run_id) == before
    assert repository.load_phase7_run(run.run_id).state == Phase7RunState.CASE_BUILT
    with repository.engine.connect() as connection:
        assert (
            connection.exec_driver_sql(
                "SELECT COUNT(*) FROM phase7_artifacts "
                "WHERE kind IN ('PROSECUTION_CASE','DEFENSE_CASE')"
            ).scalar_one()
            == 0
        )


def test_pair_derives_exact_item_selectors_and_keeps_no_half_group(world):
    repository, run, packet = world
    prosecution = accepted(world, "PROSECUTION")
    with pytest.raises(Phase7AuthorityError, match="attempt|missing"):
        repository.record_batch_role_pair(run.run_id, prosecution.invocation_id, "missing-defense")
    assert repository.load_role_batch_closure(run.run_id).items == ()
    defense = accepted(world, "DEFENSE")
    identifiers = repository.record_batch_role_pair(
        run.run_id, prosecution.invocation_id, defense.invocation_id
    )
    closure = repository.load_role_batch_closure(run.run_id)
    assert len(identifiers) == len(closure.items) == 2 * len(packet.target_ids)
    assert repository.load_phase7_run(run.run_id).state == Phase7RunState.FIRST_PASSES_COMPLETE
    for item in closure.items:
        execution = item.execution
        parent = next(p for p in closure.outcomes if p.invocation_id == execution.invocation_id)
        selected = parent.response["items"][execution.item_index]
        assert execution.item_hash == canonical_hash(selected)
        assert item.document_json == canonical_json(selected)
        assert execution.response_hash == parent.response_hash
    with pytest.raises(Phase7AuthorityError, match="state|complete|already"):
        repository.record_batch_role_pair(
            run.run_id, prosecution.invocation_id, defense.invocation_id
        )


def test_partial_group_pair_cannot_complete_all_target_first_passes(world):
    repository, run, packet = world
    assert len(packet.target_ids) > 1
    prosecution = accepted(world, "PROSECUTION", max_targets=1)
    defense = accepted(world, "DEFENSE", max_targets=1)
    repository.record_batch_role_pair(run.run_id, prosecution.invocation_id, defense.invocation_id)
    assert repository.load_phase7_run(run.run_id).state == Phase7RunState.CASE_BUILT
    with pytest.raises(Phase7AuthorityError, match="every target|first passes"):
        repository.transition_phase7_run(
            run.run_id,
            expected_state=Phase7RunState.CASE_BUILT,
            next_state=Phase7RunState.FIRST_PASSES_COMPLETE,
        )


def test_item_selector_retains_actual_json_when_model_omits_default_fields(world):
    repository, run, _ = world
    configuration = config_for(world)
    attempt = begin(world, configuration)
    response = response_for(world, configuration)
    for item in response["items"]:
        item.pop("schema_version")
        item.pop("prompt_version")
        item.pop("limitations")
    repository.record_role_batch_outcome(
        run.run_id, staged_outcome(world, configuration, attempt, response=response)
    )
    defense = accepted(world, "DEFENSE")
    repository.record_batch_role_pair(run.run_id, attempt.invocation_id, defense.invocation_id)
    for item in repository.load_role_batch_closure(run.run_id).items:
        if item.kind == "PROSECUTION_CASE":
            selected = response["items"][item.execution.item_index]
            assert item.document_json == canonical_json(selected)
            assert item.execution.item_hash == canonical_hash(selected)


@pytest.mark.parametrize("attack", ["indexed_artifact_target", "indexed_item_role"])
def test_native_closure_rejects_changed_child_indexed_scope(world, attack):
    repository, run, _ = world
    prosecution = accepted(world, "PROSECUTION")
    defense = accepted(world, "DEFENSE")
    ids = repository.record_batch_role_pair(
        run.run_id, prosecution.invocation_id, defense.invocation_id
    )
    with repository.engine.begin() as connection:
        if attack == "indexed_artifact_target":
            statement = (
                "UPDATE phase7_artifacts SET target_id='foreign_target' "
                "WHERE artifact_id=:identifier"
            )
        else:
            statement = (
                "UPDATE phase7_role_batch_items SET role='FOREIGN' WHERE artifact_id=:identifier"
            )
        connection.execute(text(statement), {"identifier": ids[0]})
    with pytest.raises(Phase7AuthorityError, match="scope|identity|item|role"):
        repository.load_role_batch_closure(run.run_id)


def test_frozen_dependency_composite_fk_cannot_join_a_configuration_from_another_run(world):
    from novelty_harness.evidence.graph.phase7_batch_models import FrozenBatchDependencyRow
    from novelty_harness.evidence.graph.phase7_models import Phase7FrozenManifestRow

    repository, run, packet = world
    configuration = config_for(world)
    repository.register_role_batch_configuration(run.run_id, configuration)
    other = repository.begin_phase7_run(packet.assessment_context_id, attempt_token="other-run")
    with Session(repository.engine) as session, session.begin():
        # Inert raw rows test the DB foreign key, not scientific freeze authority.
        session.add(
            Phase7FrozenManifestRow(
                adjudication_id="inert_header",
                **batch_api().scope_columns(other),
                document_json="{}",
            )
        )
    with pytest.raises(IntegrityError, match="FOREIGN KEY"):
        with Session(repository.engine) as session, session.begin():
            session.add(
                FrozenBatchDependencyRow(
                    adjudication_id="inert_header",
                    dependency_id=configuration.configuration_id,
                    configuration_id=configuration.configuration_id,
                    **batch_api().scope_columns(other),
                    digest=canonical_hash(configuration),
                )
            )


def test_provider_failure_cannot_masquerade_as_observed_rejection_and_authorize_retry(world):
    repository, run, _ = world
    configuration = config_for(world)
    attempt = begin(world, configuration)
    outcome = staged_outcome(world, configuration, attempt, status="REJECTED")
    failed_audit = outcome.audit.model_copy(
        update={
            "validation_state": "PROVIDER_FAILURE",
            "call": outcome.audit.call.model_copy(update={"status": TraceStatus.FAILURE}),
        }
    )
    with pytest.raises(Phase7AuthorityError, match="provider|complete|rejection|audit"):
        repository.record_role_batch_outcome(
            run.run_id, outcome.model_copy(update={"audit": failed_audit})
        )
    closure = repository.load_role_batch_closure(run.run_id)
    assert closure.outcomes == closure.items == ()
    assert len(closure.reservations) == 1
    with pytest.raises(Phase7AuthorityError, match="unobserved|unknown"):
        repository.begin_role_batch_attempt(run.run_id, configuration.configuration_id)


def test_complete_observed_schema_rejection_keeps_its_one_bounded_retry(world):
    repository, run, _ = world
    configuration = config_for(world)
    attempt = begin(world, configuration)
    outcome = staged_outcome(
        world, configuration, attempt, status="REJECTED", response={"items": "invalid"}
    )
    outcome = outcome.model_copy(
        update={
            "failure_code": "SCHEMA_REJECTED",
            "audit": outcome.audit.model_copy(update={"validation_state": "INVALID"}),
        }
    )
    repository.record_role_batch_outcome(run.run_id, outcome)
    retry = repository.begin_role_batch_attempt(run.run_id, configuration.configuration_id)
    assert retry.attempt_number == 2
    assert retry.invocation_id != attempt.invocation_id
    assert repository.load_role_batch_closure(run.run_id).items == ()


@pytest.mark.parametrize("kind", ["SCHEMA_REJECTED", "NATIVE_REJECTED"])
def test_valid_response_cannot_fabricate_observed_rejection_to_authorize_retry(world, kind):
    repository, run, _ = world
    configuration = config_for(world)
    attempt = begin(world, configuration)
    outcome = staged_outcome(world, configuration, attempt, status="REJECTED")
    outcome = outcome.model_copy(
        update={
            "failure_code": kind,
            "audit": outcome.audit.model_copy(
                update={"validation_state": "INVALID" if kind == "SCHEMA_REJECTED" else "VALIDATED"}
            ),
        }
    )
    with pytest.raises(Phase7AuthorityError, match="reject|valid|failure"):
        repository.record_role_batch_outcome(run.run_id, outcome)
    with pytest.raises(Phase7AuthorityError, match="unobserved"):
        repository.begin_role_batch_attempt(run.run_id, configuration.configuration_id)


@pytest.fixture(scope="module")
def frozen_batch_source(tmp_path_factory):
    from tests.fixtures.phase7_batch_freeze import build_frozen_batch_case

    saved = {}

    def load():
        if not saved:
            saved.update(build_frozen_batch_case(tmp_path_factory.mktemp("frozen-batch-native")))
        return saved

    return load


@pytest.fixture
def frozen_batch_world(tmp_path, frozen_batch_source):
    data = frozen_batch_source()
    database = tmp_path / "restored.db"
    with sqlite3.connect(data["database"]) as source, sqlite3.connect(database) as destination:
        source.backup(destination)
    repository = SqlAlchemyEvidenceGraphRepository(database)
    try:
        yield repository, data, database
    finally:
        repository.close()


def test_recorded_batch_run_freezes_and_reopens_without_external_journal(frozen_batch_source):
    data = frozen_batch_source()
    frozen = data["frozen"]
    assert frozen.contract_kind == "phase7-frozen-adjudication-v2"
    assert frozen.method_version == "phase7-adjudication-v2"
    parents = [e for e in data["events"] if e.reason_code == "PHASE7_BATCH_CALL_AUDITED"]
    assert len(parents) == 3
    assert {e.data["invocation_id"] for e in parents} == set(frozen.batch_attempt_ids)
    assert len(
        [e for e in data["events"] if e.reason_code == "PHASE7_BATCH_ITEM_COMMITTED"]
    ) == 2 * len(data["packet"].target_ids)
    assert (
        len(frozen.batch_attempt_ids)
        == len(frozen.batch_outcome_ids)
        == len(frozen.wire_reservation_ids)
        == 3
    )
    assert len(frozen.role_case_ids) == 2 * len(data["packet"].target_ids)
    assert not data["journal"].exists()
    before = data["database"].read_bytes()
    reopened = SqlAlchemyEvidenceGraphRepository(data["database"])
    try:
        assert (
            reopened.load_frozen_adjudication(
                frozen.assessment_id, adjudication_id=frozen.adjudication_id
            )
            == frozen
        )
    finally:
        reopened.close()
    assert data["database"].read_bytes() == before
    assert not data["journal"].exists()
    assert data["before"].reserved_count == 3 and data["after"].reserved_count == 4
    assert data["closure"].checkpoints[0].reserved_count == 3


@pytest.mark.parametrize(
    "field",
    [
        "batch_configuration_ids",
        "batch_attempt_ids",
        "batch_outcome_ids",
        "wire_reservation_ids",
        "wire_ledger_checkpoint_id",
    ],
)
def test_batch_freeze_rejects_coherently_rehashed_foreign_parent_claim(frozen_batch_world, field):
    from novelty_harness.adjudication.batch_frozen import phase7_batch_frozen_id

    repository, data, _ = frozen_batch_world
    frozen = data["frozen"]
    foreign = frozen.model_copy(
        update={
            field: "foreign_checkpoint"
            if field == "wire_ledger_checkpoint_id"
            else ("foreign_parent",)
        }
    )
    foreign = foreign.model_copy(update={"adjudication_id": phase7_batch_frozen_id(foreign)})
    with pytest.raises(Phase7AuthorityError, match="batch|parent|depend|checkpoint|scope"):
        repository.freeze_phase7_adjudication(frozen.run_id, foreign)


@pytest.mark.parametrize(
    "attack",
    [
        "outcome_missing",
        "configuration_schema",
        "item_selector",
        "prefix_missing",
        "frozen_parent_missing",
        "unknown_outcome",
        "raw_response",
    ],
)
def test_batch_frozen_reload_rejects_parent_and_checkpoint_corruption(frozen_batch_world, attack):
    import json

    repository, data, database = frozen_batch_world
    frozen = data["frozen"]
    with sqlite3.connect(database) as connection:
        if attack == "outcome_missing":
            connection.execute(
                "DELETE FROM phase7_role_batch_attempt_outcomes WHERE outcome_id=?",
                (frozen.batch_outcome_ids[0],),
            )
        elif attack == "configuration_schema":
            row = connection.execute(
                "SELECT configuration_id,document_json FROM "
                "phase7_role_batch_configurations LIMIT 1"
            ).fetchone()
            document = json.loads(row[1])
            document["output_schema_hash"] = "f" * 64
            connection.execute(
                "UPDATE phase7_role_batch_configurations SET document_json=? WHERE "
                "configuration_id=?",
                (canonical_json(document), row[0]),
            )
        elif attack == "item_selector":
            connection.execute("UPDATE phase7_role_batch_items SET item_index=item_index+99")
        elif attack == "prefix_missing":
            connection.execute(
                "DELETE FROM phase7_wire_checkpoint_rows WHERE checkpoint_id=? AND ordinal=1",
                (frozen.wire_ledger_checkpoint_id,),
            )
        elif attack == "frozen_parent_missing":
            connection.execute(
                "DELETE FROM phase7_frozen_batch_dependencies WHERE adjudication_id=? "
                "AND dependency_id=(SELECT dependency_id FROM "
                "phase7_frozen_batch_dependencies WHERE adjudication_id=? LIMIT 1)",
                (frozen.adjudication_id, frozen.adjudication_id),
            )
        else:
            row = connection.execute(
                "SELECT outcome_id,document_json FROM phase7_role_batch_attempt_outcomes LIMIT 1"
            ).fetchone()
            document = json.loads(row[1])
            if attack == "unknown_outcome":
                document["status"] = "UNKNOWN"
                document["failure_code"] = "UNOBSERVED"
            else:
                document["response"]["items"][0]["target_id"] = "mcu_foreign"
                document["response_hash"] = canonical_hash(document["response"])
                document["audit"]["response_hash"] = document["response_hash"]
            connection.execute(
                "UPDATE phase7_role_batch_attempt_outcomes SET document_json=? WHERE outcome_id=?",
                (canonical_json(document), row[0]),
            )
    with pytest.raises(ValueError):
        repository.load_frozen_adjudication(
            frozen.assessment_id, adjudication_id=frozen.adjudication_id
        )


@pytest.mark.parametrize("when", ["freeze", "reload"])
def test_revoked_phase6_authority_fails_batch_freeze_and_reload(frozen_batch_world, when):
    repository, data, _ = frozen_batch_world
    frozen = data["frozen"]
    with repository.engine.begin() as connection:
        connection.execute(
            text("DELETE FROM phase6_graph_edge_memberships WHERE edge_id=:id"),
            {"id": data["packet"].authorized_relations[0].edge.edge_id},
        )
    with pytest.raises(ValueError):
        if when == "freeze":
            repository.freeze_phase7_adjudication(frozen.run_id, frozen)
        else:
            repository.load_frozen_adjudication(
                frozen.assessment_id, adjudication_id=frozen.adjudication_id
            )


def test_old_method_qualification_cannot_implicitly_authorize_batch_method(frozen_batch_world):
    from novelty_harness.adjudication.qualifications import RobustnessQualification

    repository, data, _ = frozen_batch_world
    frozen = data["frozen"]
    artifacts = repository.load_phase7_artifacts(frozen.run_id)
    for artifact in artifacts:
        if artifact.kind == "ROBUSTNESS_QUALIFICATION":
            qualification = RobustnessQualification.model_validate_json(artifact.document_json)
            assert qualification.status == "NOT_YET_QUALIFIED"
            assert qualification.method_version == "phase7-adjudication-v2"
    with repository.engine.begin() as connection:
        row = next(a for a in artifacts if a.kind == "ROBUSTNESS_QUALIFICATION")
        qualification = RobustnessQualification.model_validate_json(row.document_json).model_copy(
            update={
                "status": "QUALIFIED",
                "method_version": "phase7-adjudication-v1",
                "issuer": "untrusted_old_method",
            }
        )
        altered = row.model_copy(update={"document_json": canonical_json(qualification)})
        connection.execute(
            text("UPDATE phase7_artifacts SET document_json=:value WHERE artifact_id=:id"),
            {"value": canonical_json(altered), "id": row.artifact_id},
        )
    with pytest.raises(ValueError):
        repository.load_frozen_adjudication(
            frozen.assessment_id, adjudication_id=frozen.adjudication_id
        )


def test_legacy_report_bundle_refuses_new_frozen_contract(frozen_batch_world):
    repository, data, _ = frozen_batch_world
    with pytest.raises(ValueError, match="bundle.*v3|Batch"):
        repository.load_report_input_bundle(
            data["frozen"].assessment_id, adjudication_id=data["frozen"].adjudication_id
        )


def test_coherently_rehashed_checkpoint_cannot_replace_native_wire_mirror(frozen_batch_world):
    from novelty_harness.adjudication.batch_frozen import phase7_batch_frozen_id
    from novelty_harness.adjudication.batch_models import WireLedgerCheckpointV1

    repository, data, database = frozen_batch_world
    frozen = data["frozen"]
    checkpoint = next(
        c
        for c in data["closure"].checkpoints
        if c.checkpoint_id == frozen.wire_ledger_checkpoint_id
    )
    rows = [dict(r) for r in checkpoint.rows]
    rows[0]["host"] = "foreign-model.example.invalid"
    changed = checkpoint.model_copy(
        update={"rows": tuple(rows), "prefix_digest": canonical_hash(rows)}
    )
    changed = changed.model_copy(
        update={
            "checkpoint_id": "wirecheckpoint_"
            + canonical_hash(changed.model_dump(mode="json", exclude={"checkpoint_id"}))
        }
    )
    # Shape/hash coherence is real; the authoritative native mirror remains unchanged.
    WireLedgerCheckpointV1.model_validate_json(changed.model_dump_json(), strict=True)
    altered = frozen.model_copy(update={"wire_ledger_checkpoint_id": changed.checkpoint_id})
    altered = altered.model_copy(update={"adjudication_id": phase7_batch_frozen_id(altered)})
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE phase7_wire_checkpoints SET checkpoint_id=?, document_json=? "
            "WHERE checkpoint_id=?",
            (changed.checkpoint_id, canonical_json(changed), checkpoint.checkpoint_id),
        )
        connection.execute(
            "UPDATE phase7_wire_checkpoint_rows SET checkpoint_id=? WHERE checkpoint_id=?",
            (changed.checkpoint_id, checkpoint.checkpoint_id),
        )
        connection.execute(
            "UPDATE phase7_wire_checkpoint_rows SET document_json=? WHERE "
            "checkpoint_id=? AND ordinal=1",
            (canonical_json(rows[0]), changed.checkpoint_id),
        )
        connection.execute(
            "UPDATE phase7_frozen_manifests SET adjudication_id=?, document_json=? "
            "WHERE adjudication_id=?",
            (altered.adjudication_id, canonical_json(altered), frozen.adjudication_id),
        )
        connection.execute(
            "UPDATE phase7_frozen_dependencies SET adjudication_id=? WHERE adjudication_id=?",
            (altered.adjudication_id, frozen.adjudication_id),
        )
        connection.execute(
            "UPDATE phase7_frozen_batch_dependencies SET adjudication_id=? WHERE adjudication_id=?",
            (altered.adjudication_id, frozen.adjudication_id),
        )
        old = connection.execute(
            "SELECT dependency_id FROM phase7_frozen_batch_dependencies WHERE "
            "adjudication_id=? AND checkpoint_id=?",
            (altered.adjudication_id, checkpoint.checkpoint_id),
        ).fetchone()
        assert old is not None
        connection.execute(
            "UPDATE phase7_frozen_batch_dependencies SET checkpoint_id=?, "
            "dependency_id=?, digest=? WHERE adjudication_id=? AND checkpoint_id=?",
            (
                changed.checkpoint_id,
                old[0].replace(checkpoint.checkpoint_id, changed.checkpoint_id),
                canonical_hash(changed),
                altered.adjudication_id,
                checkpoint.checkpoint_id,
            ),
        )
    with pytest.raises(Phase7AuthorityError, match="wire|Wire|prefix|mirror"):
        repository.load_frozen_adjudication(
            altered.assessment_id, adjudication_id=altered.adjudication_id
        )


@pytest.mark.parametrize("failure", ["manifest", "batch_dependencies", "terminal"])
def test_batch_frozen_publication_is_atomic_under_native_write_failure(frozen_batch_world, failure):
    repository, data, database = frozen_batch_world
    frozen = data["frozen"]
    # Remove publication only from this copied native case. Its actual generated
    # first passes, ordinary gates and parent history remain unchanged.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "DELETE FROM phase7_frozen_batch_dependencies WHERE adjudication_id=?",
            (frozen.adjudication_id,),
        )
        connection.execute(
            "DELETE FROM phase7_frozen_dependencies WHERE adjudication_id=?",
            (frozen.adjudication_id,),
        )
        connection.execute(
            "DELETE FROM phase7_frozen_manifests WHERE adjudication_id=?", (frozen.adjudication_id,)
        )
        connection.execute(
            "DELETE FROM phase7_run_transitions WHERE run_id=? AND state IN ('FROZEN','ABSTAINED')",
            (frozen.run_id,),
        )
    assert repository.load_phase7_run(frozen.run_id).state == Phase7RunState.JUDGING

    def fail(_connection, _cursor, statement, _parameters, _context, _many):
        table = {
            "manifest": "phase7_frozen_manifests",
            "batch_dependencies": "phase7_frozen_batch_dependencies",
            "terminal": "phase7_run_transitions",
        }[failure]
        if statement.startswith("INSERT INTO " + table):
            raise sqlite3.OperationalError("injected SQLite publication failure")

    event.listen(repository.engine, "before_cursor_execute", fail)
    try:
        with pytest.raises(OperationalError, match="publication failure") as caught:
            repository.freeze_phase7_adjudication(frozen.run_id, frozen)
        assert isinstance(caught.value.orig, sqlite3.OperationalError)
    finally:
        event.remove(repository.engine, "before_cursor_execute", fail)
    with repository.engine.connect() as connection:
        for table in (
            "phase7_frozen_manifests",
            "phase7_frozen_dependencies",
            "phase7_frozen_batch_dependencies",
        ):
            assert connection.exec_driver_sql("SELECT count(*) FROM " + table).scalar_one() == 0
    assert repository.load_phase7_run(frozen.run_id).state == Phase7RunState.JUDGING
    closure = repository.load_role_batch_closure(frozen.run_id)
    assert len(closure.attempts) == len(closure.outcomes) == len(closure.reservations) == 3


@pytest.mark.parametrize(
    "table,column",
    [
        ("phase7_role_batch_attempts", "invocation_id"),
        ("phase7_role_batch_attempt_outcomes", "outcome_id"),
    ],
)
def test_rejected_attempt_history_cannot_disappear_from_batch_frozen_closure(
    frozen_batch_world, table, column
):
    repository, data, database = frozen_batch_world
    rejected = next(o for o in data["closure"].outcomes if o.status == "REJECTED")
    identifier = rejected.invocation_id if column == "invocation_id" else rejected.outcome_id
    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM " + table + " WHERE " + column + "=?", (identifier,))
    with pytest.raises(ValueError):
        repository.load_frozen_adjudication(
            data["frozen"].assessment_id, adjudication_id=data["frozen"].adjudication_id
        )


def test_new_sealed_context_cannot_reuse_old_batch_intents_or_configuration(frozen_batch_world):
    from novelty_harness.runtime.dispatch_identity import ModelDispatchIntentV1

    repository, data, _ = frozen_batch_world
    original = data["frozen"]
    context = repository.load_phase7_context(
        original.assessment_id, context_id=original.assessment_context_id
    )
    changed = context.manifest.model_copy(
        update={
            "remaining_gaps": (*context.manifest.remaining_gaps, "Additional reviewed research gap")
        }
    )
    successor = repository.seal_phase7_context(
        original.assessment_id,
        snapshot_id=context.snapshot_id,
        manifest=changed,
        parent_context_id=context.context_id,
    )
    assert successor.context_id != context.context_id
    new_run = repository.begin_phase7_run(successor.context_id)
    with pytest.raises(Phase7AuthorityError, match="scope|run|case|foreign"):
        repository.register_role_batch_configuration(
            new_run.run_id, data["closure"].configurations[0]
        )
    with pytest.raises(Phase7AuthorityError, match="scope|run|case|foreign"):
        repository.role_batch_dispatch_journal(new_run.run_id).verify_intent(
            ModelDispatchIntentV1.from_attempt(data["closure"].attempts[0])
        )


@pytest.mark.asyncio
async def test_unknown_charged_batch_attempt_cannot_publish_frozen_findings(world, tmp_path):
    from dataclasses import replace

    import httpx

    from novelty_harness.application.phase7 import run_phase7
    from novelty_harness.application.phase7_batch_model_adapter import (
        BatchDefenseModelAdapter,
        BatchProsecutionModelAdapter,
        RoleBatchModelOutputError,
    )
    from novelty_harness.ports.adjudication import Phase7BatchRoles
    from tests.fixtures.phase7_batch_transport import recorded_batch_transport
    from tests.integration.test_phase7_slice import _real_ports

    repository, _, packet = world

    def fail(value, seen, count):
        if count == 2:
            raise httpx.ReadTimeout("recorded lost reply")
        return value

    async with recorded_batch_transport(world, tmp_path, mutate=fail) as t:
        ports = replace(
            _real_ports(packet),
            batch_roles=Phase7BatchRoles(
                prosecutor=BatchProsecutionModelAdapter(t.runner, repository=repository),
                defender=BatchDefenseModelAdapter(t.runner, repository=repository),
                partition=partition_targets(tuple(packet.target_ids)),
                budget=t.budget,
            ),
        )
        with pytest.raises(RoleBatchModelOutputError):
            await run_phase7(
                packet.assessment_id,
                context_id=packet.assessment_context_id,
                repository=repository,
                ports=ports,
            )
        with repository.engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT count(*) FROM phase7_frozen_manifests")
                ).scalar_one()
                == 0
            )
            actual_run = connection.execute(
                text("SELECT DISTINCT run_id FROM phase7_role_batch_attempts")
            ).scalar_one()
        closure = repository.load_role_batch_closure(actual_run)
        assert sorted(o.status for o in closure.outcomes) == ["ACCEPTED", "UNKNOWN"]
        assert closure.items == ()
        assert t.budget.snapshot().reserved_count == 2
        with pytest.raises(Phase7AuthorityError, match="unknown|unobserved"):
            t.budget.checkpoint(repository.role_batch_dispatch_journal(actual_run))


def changed_projection(configuration, selection):
    import copy

    from novelty_harness.runtime.tracing.hashing import canonical_hash

    values = copy.deepcopy(configuration.configuration)
    values["config"]["metadata"]["batch_packet_projection"] = selection
    changed = configuration.model_copy(
        update={
            "configuration": values,
            "model_config_id": "p7batchmodel_" + canonical_hash(values),
        }
    )
    return changed.model_copy(
        update={
            "configuration_id": "p7batchconfig_"
            + canonical_hash(changed.model_dump(mode="json", exclude={"configuration_id"}))
        }
    )


def test_unknown_explicit_projection_cannot_register_natively(world):
    repository, run, _ = world
    original = config_for(world)
    changed = changed_projection(original, None)
    with pytest.raises(ValueError):
        repository.register_role_batch_configuration(run.run_id, changed)
    assert repository.load_role_batch_closure(run.run_id).configurations == ()


def test_unknown_projection_cannot_be_hidden_in_coherently_rehashed_stored_config(world):
    from novelty_harness.runtime.tracing.hashing import canonical_json

    repository, run, _ = world
    original = config_for(world)
    repository.register_role_batch_configuration(run.run_id, original)
    changed = changed_projection(original, "unreviewed")
    with repository.engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE phase7_role_batch_configurations "
                "SET configuration_id=:new, document_json=:body WHERE configuration_id=:old"
            ),
            {
                "new": changed.configuration_id,
                "body": canonical_json(changed),
                "old": original.configuration_id,
            },
        )
    with pytest.raises(ValueError):
        repository.load_role_batch_closure(run.run_id)


def test_explicit_projection_creates_new_native_configuration_identity(world):
    repository, run, _ = world
    original = config_for(world)
    legacy = changed_projection(original, "legacy-json-v1")
    corrected = changed_projection(original, "canonical-typed-v2")
    assert len({c.configuration_id for c in (original, legacy, corrected)}) == 3
    assert len({c.model_config_id for c in (original, legacy, corrected)}) == 3
    assert original.configuration["config"]["metadata"] == {}
    repository.register_role_batch_configuration(run.run_id, corrected)
    assert repository.load_role_batch_closure(run.run_id).configurations == (corrected,)


def _compact_config(world, role="PROSECUTION"):
    _, run, packet = world
    partition = partition_targets(tuple(sorted(packet.target_ids)), max_targets=8)
    config = LLMCallConfig(
        model="recorded-model", metadata={"batch_packet_projection": "compact-role-display-v1"}
    )
    return batch_api().make_role_batch_configuration(
        run,
        packet,
        role=role,
        target_ids=partition.groups[0],
        partition=partition,
        configuration={"provider": "recorded", "config": config.model_dump(mode="json")},
    )


def _with_version(configuration, version):
    from novelty_harness.adjudication.method_registry import require_registered_method
    from novelty_harness.runtime.tracing.hashing import canonical_hash

    role = "BATCH_PROSECUTION" if configuration.role == "PROSECUTION" else "BATCH_DEFENSE"
    method = require_registered_method(role, version)
    changed = configuration.model_copy(
        update={
            "prompt_version": version,
            "prompt_hash": method.instruction_hash,
            "output_schema_hash": method.output_schema_hash,
        }
    )
    return changed.model_copy(
        update={
            "configuration_id": "p7batchconfig_"
            + canonical_hash(changed.model_dump(mode="json", exclude={"configuration_id"}))
        }
    )


@pytest.mark.parametrize("role", ["PROSECUTION", "DEFENSE"])
def test_compact_projection_registers_only_with_the_adr065_batch_method(world, role):
    """ADR-065: the store pairs each projection with its own method set."""
    repository, run, _ = world
    compact = _compact_config(world, role)
    new = "p7-batch-prosecution-v3" if role == "PROSECUTION" else "p7-batch-defense-v3"
    old = "p7-batch-prosecution-v2" if role == "PROSECUTION" else "p7-batch-defense-v2"
    assert compact.prompt_version == new
    # Compact display with today's method, and today's projection with the new method.
    for mismatched in (
        _with_version(compact, old),
        _with_version(changed_projection(config_for(world, role), "canonical-typed-v2"), new),
        _with_version(config_for(world, role), new),
    ):
        with pytest.raises(ValueError, match="pinned method"):
            repository.register_role_batch_configuration(run.run_id, mismatched)
    assert repository.load_role_batch_closure(run.run_id).configurations == ()
    attempt = begin(world, compact)
    assert attempt.configuration_id == compact.configuration_id
