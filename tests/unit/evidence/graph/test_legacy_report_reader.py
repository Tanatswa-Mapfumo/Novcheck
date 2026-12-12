"""Explicit read-only report replay must not migrate a saved schema10 database."""

import hashlib
import sqlite3

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from novelty_harness.evidence.graph.migrations import schema_version
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from tests.unit.evidence.graph.test_phase7_batches import BATCH_TABLES


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def schema10(path):
    repository = SqlAlchemyEvidenceGraphRepository(path)
    try:
        with repository.engine.begin() as connection:
            for name in BATCH_TABLES:
                connection.exec_driver_sql(f'DROP TABLE "{name}"')
            connection.execute(text("UPDATE schema_version SET version=10"))
    finally:
        repository.close()


def test_explicit_read_only_schema10_open_preserves_all_bytes_and_rejects_writes(tmp_path):
    database = tmp_path / "saved report #10.sqlite3"
    schema10(database)
    before = fingerprint(database)
    repository = SqlAlchemyEvidenceGraphRepository(database, read_only=True)
    try:
        assert schema_version(repository.engine) == 10
        with repository.engine.begin() as connection:
            with pytest.raises(OperationalError, match="readonly"):
                connection.execute(text("UPDATE schema_version SET version=11"))
    finally:
        repository.close()
    assert fingerprint(database) == before
    assert not any(
        database.with_name(database.name + suffix).exists()
        for suffix in ("-wal", "-shm", "-journal")
    )


def test_read_only_open_cannot_create_a_missing_database_or_follow_a_symlink(tmp_path):
    missing = tmp_path / "missing.sqlite3"
    with pytest.raises(ValueError):
        SqlAlchemyEvidenceGraphRepository(missing, read_only=True)
    assert not missing.exists()
    original = tmp_path / "original.sqlite3"
    schema10(original)
    link = tmp_path / "link.sqlite3"
    link.symlink_to(original)
    before = fingerprint(original)
    with pytest.raises(ValueError):
        SqlAlchemyEvidenceGraphRepository(link, read_only=True)
    assert link.is_symlink() and fingerprint(original) == before


def test_read_only_open_refuses_future_schema_without_changing_it(tmp_path):
    database = tmp_path / "future.sqlite3"
    schema10(database)
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE schema_version SET version=12")
    before = fingerprint(database)
    with pytest.raises(ValueError, match="schema"):
        SqlAlchemyEvidenceGraphRepository(database, read_only=True)
    assert fingerprint(database) == before


def test_schema10_native_frozen_and_report_bundle_reload_never_query_batch_tables(tmp_path):
    from tests.fixtures.phase8 import make_report_scenario

    (tmp_path / "source").mkdir()
    case = make_report_scenario(tmp_path / "source", "POTENTIAL")
    frozen = case.frozen
    database = tmp_path / "saved-native.sqlite3"
    try:
        with (
            sqlite3.connect(case.repository.engine.url.database) as source,
            sqlite3.connect(database) as destination,
        ):
            source.backup(destination)
    finally:
        case.repository.close()
    with sqlite3.connect(database) as connection:
        for name in BATCH_TABLES:
            connection.execute(f'DROP TABLE "{name}"')
        connection.execute("UPDATE schema_version SET version=10")
    before = fingerprint(database)
    repository = SqlAlchemyEvidenceGraphRepository(database, read_only=True)
    try:
        assert (
            repository.load_frozen_adjudication(
                frozen.assessment_id, adjudication_id=frozen.adjudication_id
            )
            == frozen
        )
        bundle = repository.load_report_input_bundle(
            frozen.assessment_id, adjudication_id=frozen.adjudication_id
        )
        assert bundle.frozen_adjudication == frozen and bundle.bundle_version == "p8-bundle-v2"
    finally:
        repository.close()
    assert fingerprint(database) == before
