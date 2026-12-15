"""Build the run-11 replay fixture from the read-only live-smoke evidence (run once, by hand).

    python tests/fixtures/run11_replay/make_fixture.py <evidence job dir>

Reads the evidence without changing it and writes, next to this file:

- ``phase6.sqlite3.gz``: the run's evidence graph with every Phase 7 run row removed
  (runs, transitions, batch configurations, attempts, reservations, outcomes), so a
  replay can begin the same run again (same attempt token, same run ID).
- ``answers.json``: the three Phase 7 model answers in call order (task, exact raw
  text, provider request hash) and run 11's recorded identities and outcome.
- ``attempts-prefix.jsonl``: the 30 metadata-only wire-journal rows before Phase 7.

Tests never read the evidence directory; only this script does.
"""

import gzip
import json
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
PHASE7_RUN_TABLES = (  # children first
    "phase7_role_batch_items",
    "phase7_frozen_batch_dependencies",
    "phase7_role_batch_attempt_outcomes",
    "phase7_wire_reservations",
    "phase7_role_batch_attempts",
    "phase7_role_batch_configurations",
    "phase7_wire_checkpoint_rows",
    "phase7_wire_checkpoints",
    "phase7_frozen_dependencies",
    "phase7_frozen_manifests",
    "phase7_artifacts",
    "phase7_qualification_refs",
    "phase7_run_transitions",
    "phase7_runs",
)
FIRST_PHASE7_CALL = 31  # 1-based row of model-results.jsonl / model-attempts.jsonl


def _rows(path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def main(job: Path) -> None:
    (asm,) = sorted((job / "runs").iterdir())
    source = asm / "phase5" / "evidence_graph.sqlite3"
    results = _rows(job / "model-results.jsonl")[FIRST_PHASE7_CALL - 1 :]
    attempts = _rows(job / "model-attempts.jsonl")
    diagnostics = _rows(job / "model-diagnostics.jsonl")[FIRST_PHASE7_CALL - 1 :]
    recoveries = _rows(job / "step-recoveries.jsonl")
    with sqlite3.connect(f"file:{source}?mode=ro", uri=True) as original:
        run = json.loads(original.execute("select document_json from phase7_runs").fetchone()[0])
        configurations = {
            json.loads(d)["role"]: json.loads(d)
            for (d,) in original.execute(
                "select document_json from phase7_role_batch_configurations"
            )
        }
        stored_attempts = [
            json.loads(d)
            for (d,) in original.execute(
                "select a.document_json from phase7_role_batch_attempts a "
                "join phase7_wire_reservations r using (invocation_id) order by r.ordinal"
            )
        ]
        with tempfile.TemporaryDirectory() as scratch:
            copy = Path(scratch) / "phase6.sqlite3"
            with sqlite3.connect(copy) as destination:
                original.backup(destination)
                for table in PHASE7_RUN_TABLES:
                    destination.execute(f"delete from {table}")  # noqa: S608 - fixed names
                destination.commit()
                destination.execute("vacuum")
            with copy.open("rb") as raw, gzip.open(HERE / "phase6.sqlite3.gz", "wb", 9) as packed:
                shutil.copyfileobj(raw, packed)
    answers = []
    for row, diagnostic, attempt, stored in zip(
        results, diagnostics, attempts[FIRST_PHASE7_CALL - 1 :], stored_attempts, strict=True
    ):
        result = row["result"]
        assert isinstance(result, dict)
        raw = result["raw_text"]
        assert isinstance(raw, str) and json.loads(raw) == result["data"]
        call = result["call"]
        assert isinstance(call, dict) and diagnostic["request_hash"] == call["request_hash"]
        answers.append(
            {
                "task": row["task"],
                "raw_text": raw,
                "provider_version": call["provider_version"],
                "finish_reason": diagnostic["finish_reason"],
                "request_hash": call["request_hash"],
                "wire_request_digest": attempt["wire_request_digest"],
                "semantic_request_hash": stored["semantic_request_hash"],
                "configuration_id": stored["configuration_id"],
                "attempt_number": stored["attempt_number"],
                "recovery_rule": stored.get("recovery_rule"),
            }
        )
    document = {
        "source": "live smoke run 11 (20261215/live-smoke-01), model calls 31-33",
        "attempt_token": run["attempt_token"],
        "run_id": run["run_id"],
        "assessment_id": run["assessment_id"],
        "assessment_context_id": run["assessment_context_id"],
        "packet_digest": configurations["PROSECUTION"]["packet_digest"],
        "configuration": configurations["PROSECUTION"]["configuration"],
        "partition": configurations["PROSECUTION"]["partition"],
        "step_recoveries": recoveries,
        "answers": answers,
    }
    (HERE / "answers.json").write_text(json.dumps(document, indent=1, sort_keys=True) + "\n")
    prefix = attempts[: FIRST_PHASE7_CALL - 1]
    assert all(set(r) == {"attempt", "category", "reserved_at", "host", "outcome"} for r in prefix)
    (HERE / "attempts-prefix.jsonl").write_text("".join(json.dumps(r) + "\n" for r in prefix))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
