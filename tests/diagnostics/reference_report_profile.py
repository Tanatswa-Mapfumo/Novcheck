"""Explicit-only local diagnostic; not a workflow or scientific acceptance test."""

import hashlib
import json
import sys
import time
from collections import defaultdict
from pathlib import Path


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def monitoring_control(value):
    return value + 1


def test_retained_native_report_reload_stage_profile(tmp_path):
    from novelty_harness.evidence.graph import report_store, report_validation
    from novelty_harness.evidence.graph.sqlalchemy_repository import (
        SqlAlchemyEvidenceGraphRepository,
    )
    from novelty_harness.reporting import (
        fallback,
        ir,
        obligations,
        rendering,
        verification,
        yaml_io,
    )
    from novelty_harness.runtime.tracing import hashing

    root = Path.cwd()
    directory = (
        root
        / ".novelty-harness/alpha-evidence/20261115/workflow-correction-execution/T9"
        / "native-report-profile-20261202-01"
    ).resolve()
    inputs = json.loads((directory / "input.json").read_text())
    database = Path(inputs["database"])
    assert not database.is_symlink()
    assert database.resolve().is_relative_to(directory)
    assert file_digest(database) == inputs["database_sha256"]
    assert not any(
        database.with_name(database.name + s).exists() for s in ("-wal", "-shm", "-journal")
    )

    functions = [
        monitoring_control,
        report_store._load_report_document,
        report_store.load_compiled_report_in_session,
        report_store.load_report_compilation_in_session,
        report_store.revalidate_report_bundle_in_session,
        report_store._read_report_artifact_documents,
        report_store._validate_artifact_bindings,
        report_validation.validate_compiled_report_in_session,
        report_validation._revalidate_proposal,
        fallback.validate_fallback_section,
        fallback.validate_fallback_content,
        fallback._render_fallback_for_run,
        ir.snapshot_compiled_report,
        ir._revalidate_report_ir,
        ir.validate_report_ir,
        ir.build_report_ir,
        rendering.render_compiled_report,
        rendering.validate_rendition_parity,
        rendering._yaml_text,
        yaml_io.dump_report_yaml,
        yaml_io.load_report_yaml,
        yaml_io.report_yaml_matches,
        obligations.check_report_coverage,
        verification.section_extraction,
        hashing.canonical_json,
    ]
    labels = {f.__code__: f.__module__ + "." + f.__qualname__ for f in functions}
    started = time.monotonic()
    stacks = defaultdict(list)
    totals = defaultdict(float)
    counts = defaultdict(int)
    delivery_errors = []
    tool = next((i for i in (2, 3, 4, 5, 0, 1) if sys.monitoring.get_tool(i) is None), None)
    assert tool is not None, "no unused local monitoring tool identifier"
    output = tmp_path / "native-report-stage-events.jsonl"

    with output.open("x") as stream:

        def record(event):
            try:
                stream.write(json.dumps(event) + "\n")
                stream.flush()
            except OSError as error:
                delivery_errors.append(type(error).__name__)

        def enter(code, _offset):
            elapsed = time.monotonic() - started
            stacks[code].append(elapsed)
            record({"event": "start", "function": labels[code], "elapsed_seconds": elapsed})

        def leave(code, _offset, _value):
            elapsed = time.monotonic() - started
            duration = elapsed - stacks[code].pop()
            totals[labels[code]] += duration
            counts[labels[code]] += 1
            record(
                {
                    "event": "return",
                    "function": labels[code],
                    "elapsed_seconds": elapsed,
                    "duration_seconds": duration,
                }
            )

        record({"event": "diagnostic_start", "not_a_workflow_acceptance_receipt": True})
        sys.monitoring.use_tool_id(tool, "novcheck-owned-report-reload-diagnostic")
        repository = None
        try:
            sys.monitoring.register_callback(tool, sys.monitoring.events.PY_START, enter)
            sys.monitoring.register_callback(tool, sys.monitoring.events.PY_RETURN, leave)
            for code in labels:
                sys.monitoring.set_local_events(
                    tool, code, sys.monitoring.events.PY_START | sys.monitoring.events.PY_RETURN
                )
            assert monitoring_control(41) == 42
            assert counts[labels[monitoring_control.__code__]] == 1
            record({"event": "native_monitoring_control_passed"})
            repository = SqlAlchemyEvidenceGraphRepository(database, read_only=True)
            accepted = repository.load_compiled_report(
                inputs["assessment_id"], report_id=inputs["report_id"]
            )
            assert accepted.report_id == inputs["report_id"]
            assert tuple(s.question_id for s in accepted.ir.sections) == tuple(range(1, 10))
            record({"event": "authoritative_reload_returned", "report_id": accepted.report_id})
            del accepted
        finally:
            for code in labels:
                sys.monitoring.set_local_events(tool, code, 0)
            sys.monitoring.register_callback(tool, sys.monitoring.events.PY_START, None)
            sys.monitoring.register_callback(tool, sys.monitoring.events.PY_RETURN, None)
            sys.monitoring.free_tool_id(tool)
            if repository is not None:
                repository.close()
            record(
                {
                    "event": "diagnostic_exit",
                    "elapsed_seconds": time.monotonic() - started,
                    "nested_durations_are_not_additive": True,
                    "durations": dict(totals),
                    "counts": dict(counts),
                    "unreturned_functions": [labels[c] for c, values in stacks.items() if values],
                    "delivery_errors": delivery_errors,
                }
            )
    assert not delivery_errors
    assert file_digest(database) == inputs["database_sha256"]
    assert not any(
        database.with_name(database.name + s).exists() for s in ("-wal", "-shm", "-journal")
    )
