"""Opt-in native compatibility proof against an immutable local alpha archive."""

import cProfile
import hashlib
import io
import json
import os
import pstats
import sqlite3
import tarfile
import time
from pathlib import Path

import pytest

from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.reporting.rendering import render_compiled_report

ARCHIVE_SHA256 = "6889d68a296ae7b0f4ab2b0073c093567f1be55a910ca2b612a8a42c1af814d0"
DATABASE_SHA256 = "0aef53ccc5b5c02eeeea8fc1ca4fb34afc6d41fb408f50b83182fc8fd767a93a"


def text_fingerprint(value):
    digest, size = hashlib.sha256(), 0
    for offset in range(0, len(value), 65536):
        encoded = value[offset : offset + 65536].encode("utf-8")
        digest.update(encoded)
        size += len(encoded)
    return size, digest.hexdigest()


@pytest.mark.skipif(
    not os.environ.get("NOVCHECK_ALPHA_SAVED_REPORT_ARCHIVE"),
    reason="explicit local saved-report archive required; no network",
)
def test_saved_native_report_reloads_with_exact_original_exports(tmp_path):
    archive = Path(os.environ["NOVCHECK_ALPHA_SAVED_REPORT_ARCHIVE"])
    with archive.open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == ARCHIVE_SHA256
    with tarfile.open(archive) as bundle:
        members = [member for member in bundle.getmembers() if member.isfile()]
        assert len({member.name for member in members}) == len(members)
        (database,) = [m for m in members if m.name.endswith("/phase5/evidence_graph.sqlite3")]
        path = tmp_path / "copied-evidence.sqlite3"
        with bundle.extractfile(database) as source, path.open("wb") as target:
            while chunk := source.read(1048576):
                target.write(chunk)
        with path.open("rb") as stream:
            assert hashlib.file_digest(stream, "sha256").hexdigest() == DATABASE_SHA256
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as connection:
            report_id, assessment_id = connection.execute(
                "SELECT report_id, assessment_id FROM compiled_reports"
            ).fetchone()
        repository = SqlAlchemyEvidenceGraphRepository(path, read_only=True)
        try:
            profile = cProfile.Profile()
            started = time.perf_counter()
            accepted = profile.runcall(
                repository.load_compiled_report, assessment_id, report_id=report_id
            )
            elapsed = time.perf_counter() - started
            assert accepted.report_id == report_id
            assert [section.question_id for section in accepted.ir.sections] == list(range(1, 10))
            assert accepted.ir.overall_finding.verdict.value == "UNASSESSABLE"
            assert accepted.ir.report_limitations
            render_started = time.perf_counter()
            rendered = render_compiled_report(accepted)
            render_seconds = time.perf_counter() - render_started
            outputs = {}
            for extension, value in (
                ("json", rendered.json),
                ("yaml", rendered.yaml),
                ("md", rendered.markdown),
            ):
                suffix = f"/reports/{report_id}/report.{extension}"
                (member,) = [member for member in members if member.name.endswith(suffix)]
                with bundle.extractfile(member) as stream:
                    expected = member.size, hashlib.file_digest(stream, "sha256").hexdigest()
                assert text_fingerprint(value) == expected
                outputs[extension] = {"bytes": expected[0], "sha256": expected[1]}
            frozen = repository.load_frozen_adjudication(
                assessment_id, adjudication_id=accepted.scope.adjudication_id
            )
            assert frozen.overall_finding.verdict.value == "UNASSESSABLE"
            with path.open("rb") as stream:
                assert hashlib.file_digest(stream, "sha256").hexdigest() == DATABASE_SHA256
            proof_directory = os.environ.get("NOVCHECK_ALPHA_SAVED_REPORT_PROOF_DIRECTORY")
            if proof_directory:
                proof = Path(proof_directory)
                proof.mkdir(parents=True, exist_ok=True)
                profile.dump_stats(str(proof / "optimized-reload.prof"))
                buffer = io.StringIO()
                pstats.Stats(profile, stream=buffer).sort_stats("cumulative").print_stats(45)
                (proof / "optimized-reload-top.txt").write_text(buffer.getvalue())
                (proof / "optimized-native-proof.json").write_text(
                    json.dumps(
                        {
                            "operation": "actual authoritative saved native report reload",
                            "seconds_profiled": elapsed,
                            "additional_unprofiled_render_seconds": render_seconds,
                            "outputs": outputs,
                            "report_id": report_id,
                            "sections": 9,
                            "archive_sha256": ARCHIVE_SHA256,
                            "copied_database_sha256_unchanged": DATABASE_SHA256,
                            "native_reload_and_frozen_authority_passed": True,
                            "live_calls": 0,
                        },
                        indent=2,
                    )
                    + "\n"
                )
        finally:
            repository.close()
