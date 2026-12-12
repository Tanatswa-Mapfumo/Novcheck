"""Native closure reads work when SQLite cannot sort full serialized payloads."""

import sqlite3

from sqlalchemy import event

from tests.unit.evidence.graph.test_report_store import (
    _report_candidate,
)
from tests.unit.evidence.graph.test_report_store import (
    acceptance_case as acceptance_case,
)
from tests.unit.evidence.graph.test_report_store import (
    acceptance_source as acceptance_source,
)


def test_native_artifact_read_does_not_require_a_full_payload_sort(acceptance_case):
    compilation, _, _ = _report_candidate(acceptance_case)
    repository = acceptance_case.repository
    expected = repository.load_report_artifacts(compilation.compilation_id)
    assert expected
    statements = []

    def unavailable_payload_sort(_connection, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)
        # Reproduce the observed SQLiteFULL backend failure without filling the
        # host disk. ID-only sorting and individual native row reads remain usable.
        if (
            "report_artifacts.document_json" in statement
            and "ORDER BY report_artifacts.artifact_id" in statement
        ):
            raise sqlite3.OperationalError("recorded full-payload sorter storage unavailable")

    event.listen(repository.engine, "before_cursor_execute", unavailable_payload_sort)
    try:
        actual = repository.load_report_artifacts(compilation.compilation_id)
    finally:
        event.remove(repository.engine, "before_cursor_execute", unavailable_payload_sort)
    assert actual == expected
    assert len({a.artifact_id for a in actual}) == len(expected)
    assert statements
