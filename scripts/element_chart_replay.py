"""element-chart-v1 replay (ADR-143, Proposed): the reader report of a frozen run, with
and without the element chart, at 0 calls.

Usage:
    PYTHONPATH=src python scripts/element_chart_replay.py <frozen store.sqlite3> <out dir>

The store is only read: it is copied (SQLite online backup) into a temporary folder. No
credential is read and no network is reached. The script writes, into <out dir>:

- summary.md / evidence.md: the reader report rendered from the compiled report alone
  (no idea text, background, direct-match or reuse notes; not the exported files), no chart;
- summary-chart.md / evidence-chart.md: the same with the element chart selected;
- chart.json: ids, kinds, states and counts only (no text).

It prints chart.json and checks that (1) the render without the chart is the same bytes
as ``render_reader_report`` called without the new argument, and (2) the render with the
chart differs only by added lines (no existing line moves or changes).
"""

import difflib
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

from novelty_harness.evidence.element_chart import element_chart_from_view
from novelty_harness.evidence.graph.sqlalchemy_repository import (
    SqlAlchemyEvidenceGraphRepository,
)
from novelty_harness.reporting.element_chart import chart_counts
from novelty_harness.reporting.reader import render_reader_report


def _only_added(before: str, after: str) -> bool:
    ops = difflib.SequenceMatcher(None, before.splitlines(), after.splitlines(), autojunk=False)
    return all(tag in {"equal", "insert"} for tag, *_ in ops.get_opcodes())


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    store, out = Path(argv[0]), Path(argv[1])
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "store.sqlite3"
        with sqlite3.connect(f"file:{store}?mode=ro", uri=True) as src, sqlite3.connect(db) as dst:
            src.backup(dst)
        with sqlite3.connect(db) as con:
            rows = con.execute(
                "select report_id, assessment_id, snapshot_id from compiled_reports"
            ).fetchall()
        if len(rows) != 1:
            print(f"REFUSED: the store holds {len(rows)} compiled reports, not exactly one")
            return 2
        report_id, assessment_id, snapshot_id = rows[0]
        repo = SqlAlchemyEvidenceGraphRepository(db)
        report = repo.load_compiled_report(assessment_id, report_id=report_id)
        view = repo.load_phase6_assessment(report.scope.assessment_id, snapshot_id=snapshot_id)
        context = repo.load_phase7_context(
            report.scope.assessment_id, context_id=report.scope.assessment_context_id
        )
        chart = element_chart_from_view(view, context.manifest.mcu_graph)
        plain = render_reader_report(report)
        selected_none = render_reader_report(report, element_chart=None)
        with_chart = render_reader_report(report, element_chart=chart)
    counts = chart_counts(chart) if chart is not None else []
    (out / "summary.md").write_text(plain.summary)
    (out / "evidence.md").write_text(plain.evidence)
    (out / "summary-chart.md").write_text(with_chart.summary)
    (out / "evidence-chart.md").write_text(with_chart.evidence)
    (out / "chart.json").write_text(json.dumps(counts, indent=1, sort_keys=True) + "\n")
    checks = {
        "unselected_identical": plain == selected_none,
        "summary_only_added": _only_added(plain.summary, with_chart.summary),
        "evidence_only_added": _only_added(plain.evidence, with_chart.evidence),
        "report_id": report_id,
        "targets": len(counts),
    }
    print(json.dumps({"checks": checks, "chart": counts}, indent=1, sort_keys=True))
    return 0 if all(v for k, v in checks.items() if k.endswith(("identical", "added"))) else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
