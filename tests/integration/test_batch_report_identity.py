"""Real bundle-v3 accepted reports retain identity across distinct seeded processes."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys

_NATIVE_BUILD = """
import asyncio,json,sys
from pathlib import Path
from pytest_socket import disable_socket
from novelty_harness.application.phase8 import compile_assessment_report
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.reporting.models import ReportOptions

disable_socket(allow_unix_socket=True)
repository=SqlAlchemyEvidenceGraphRepository(Path(sys.argv[1]))
try:
    accepted=asyncio.run(compile_assessment_report(
        sys.argv[2],adjudication_id=sys.argv[3],repository=repository,
        options=ReportOptions(),bundle_version='p8-bundle-v3',attempt_token='native-batch-identity',
    ))
    assert [s.question_id for s in accepted.ir.sections]==list(range(1,10))
    print(json.dumps({'report_id':accepted.report_id,'compilation_id':accepted.compilation_id}))
finally:
    repository.close()
"""

_NATIVE_RELOAD = """
import hashlib,json,sys
from pathlib import Path
from pytest_socket import disable_socket
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.reporting.rendering import render_compiled_report
from novelty_harness.runtime.tracing.hashing import canonical_hash

disable_socket(allow_unix_socket=True)
repository=SqlAlchemyEvidenceGraphRepository(Path(sys.argv[1]),read_only=True)
try:
    accepted=repository.load_compiled_report(sys.argv[2],report_id=sys.argv[3])
    frozen=repository.load_frozen_adjudication(sys.argv[2],adjudication_id=sys.argv[4])
    bundle=repository.load_report_input_bundle(sys.argv[2],adjudication_id=sys.argv[4],bundle_version='p8-bundle-v3')
    assert bundle.frozen_adjudication==frozen
    assert accepted.ir.target_findings==frozen.target_findings
    assert accepted.ir.overall_finding==frozen.overall_finding
    assert accepted.ir.source_dependency_manifest==bundle.dependency_manifest
    assert [s.question_id for s in accepted.ir.sections]==list(range(1,10))
    rendered=render_compiled_report(accepted)
    exports={}
    for name,text in (('json',rendered.json),('yaml',rendered.yaml),('markdown',rendered.markdown)):
        raw=text.encode('utf-8')
        exports[name]={'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
    print(json.dumps({
        'report_id':accepted.report_id,'compilation_id':accepted.compilation_id,
        'bundle_digest':bundle.bundle_digest,'native_projection':canonical_hash(bundle),
        'frozen_digest':canonical_hash(frozen),'accepted_ir':canonical_hash(accepted.ir),
        'exports':exports,'batch_attempt_ids':list(frozen.batch_attempt_ids),
        'shared_generations':len(bundle.judge_resolutions_and_limitations.shared_generations),
    }))
finally:
    repository.close()
"""


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def test_native_v3_accepted_report_reloads_across_distinct_hash_seeds_without_mutation(tmp_path):
    from novelty_harness.adjudication.batch_prompts import packet_projection
    from novelty_harness.research.query_taxonomy import QueryFamily
    from tests.fixtures.phase7_batch_freeze import build_frozen_batch_case

    source_directory = tmp_path / "source"
    source_directory.mkdir()
    data = build_frozen_batch_case(source_directory, projection_version="canonical-typed-v2")
    families = data["packet"].manifest.coverage_cells[0].planned_query_families
    assert families == frozenset(QueryFamily)
    assert len(families) > 1
    assert data["closure"].configurations
    assert all(
        packet_projection(configuration.configuration) == "canonical-typed-v2"
        for configuration in data["closure"].configurations
    )
    frozen = data["frozen"]
    database = tmp_path / "native-batch-report.sqlite3"
    with sqlite3.connect(data["database"]) as source, sqlite3.connect(database) as destination:
        source.backup(destination)
    built = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            _NATIVE_BUILD,
            str(database),
            frozen.assessment_id,
            frozen.adjudication_id,
        ],
        env={**os.environ, "PYTHONHASHSEED": "1"},
        capture_output=True,
        text=True,
        check=True,
        timeout=900,
    )
    metadata = json.loads(built.stdout)
    before = file_digest(database)
    sidecars = tuple(
        database.with_name(database.name + suffix) for suffix in ("-wal", "-shm", "-journal")
    )
    assert not any(path.exists() for path in sidecars)
    observations = []
    for seed in ("1", "2"):
        child = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                _NATIVE_RELOAD,
                str(database),
                frozen.assessment_id,
                metadata["report_id"],
                frozen.adjudication_id,
            ],
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=True,
            timeout=180,
        )
        observations.append(json.loads(child.stdout))
        assert file_digest(database) == before
        assert not any(path.exists() for path in sidecars)
    assert observations[0] == observations[1]
    assert observations[0]["report_id"] == metadata["report_id"]
    assert observations[0]["compilation_id"] == metadata["compilation_id"]
    assert set(observations[0]["batch_attempt_ids"]) == set(frozen.batch_attempt_ids)
    assert observations[0]["shared_generations"] == len(frozen.batch_attempt_ids)
    assert set(observations[0]["exports"]) == {"json", "yaml", "markdown"}
    assert all(value["bytes"] > 0 for value in observations[0]["exports"].values())
