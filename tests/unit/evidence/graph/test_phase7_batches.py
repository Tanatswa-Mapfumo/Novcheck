"""Additive schema and native batch publication, never a live provider trial."""

import hashlib
import importlib
import importlib.util
import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import event, inspect, text
from sqlalchemy.exc import IntegrityError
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
    rejected = staged_outcome(world, configuration, first, status="REJECTED")
    repository.record_role_batch_outcome(run.run_id, rejected)
    second = repository.begin_role_batch_attempt(run.run_id, configuration.configuration_id)
    complete = staged_outcome(world, configuration, second)
    repository.record_role_batch_outcome(run.run_id, complete)
    closure = repository.load_role_batch_closure(run.run_id)
    assert (
        first.invocation_id != second.invocation_id
        and first.attempt_number == 1
        and second.attempt_number == 2
    )
    assert rejected.response_hash == complete.response_hash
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
