"""Strict metadata-only legacy/v2 wire parsing, without endpoint authorization."""

import json
from datetime import datetime

from pydantic import JsonValue

from novelty_harness.adjudication.batch_models import WireReservationV2

RESERVED = "DISPATCH_RESERVED_RESPONSE_NOT_YET_OBSERVED"
LEGACY_KEYS = {"attempt", "category", "reserved_at", "host", "outcome"}


def validate_wire_rows(
    rows: tuple[dict[str, JsonValue], ...],
    *,
    category: str,
    journal_id: str | None = None,
    journal_scope: str | None = None,
    allowed_hosts: frozenset[str] | None = None,
) -> None:
    for ordinal, row in enumerate(rows, 1):
        if "contract_kind" in row:
            if set(row) != set(WireReservationV2.model_fields):
                raise ValueError("wire reservation row has an unsupported shape/version")
            reservation = WireReservationV2.model_validate_json(json.dumps(row), strict=True)
            if (journal_id is not None and reservation.journal_id != journal_id) or (
                journal_scope is not None and reservation.journal_scope != journal_scope
            ):
                raise ValueError("wire reservation belongs to a foreign journal scope")
        elif set(row) != LEGACY_KEYS:
            raise ValueError("wire reservation row has an unsupported shape")
        number, host, timestamp = row.get("attempt"), row.get("host"), row.get("reserved_at")
        if (
            type(number) is not int
            or number != ordinal
            or row.get("category") != category
            or row.get("outcome") != RESERVED
            or not isinstance(host, str)
            or not host.strip()
            or (allowed_hosts is not None and host not in allowed_hosts)
        ):
            raise ValueError("wire reservation ordinal/scope/outcome differs")
        if not isinstance(timestamp, str) or datetime.fromisoformat(timestamp).utcoffset() is None:
            raise ValueError("wire reservation timestamp is not timezone-aware")


def parse_wire_rows(
    text: str,
    *,
    category: str,
    journal_id: str | None = None,
    journal_scope: str | None = None,
    allowed_hosts: frozenset[str] | None = None,
) -> tuple[dict[str, JsonValue], ...]:
    if text and not text.endswith("\n"):
        raise ValueError("wire accounting has an incomplete journal tail")
    rows: list[dict[str, JsonValue]] = []
    for line in text.splitlines():
        value: JsonValue = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError("wire reservation row has an unsupported shape")
        rows.append(value)
    result = tuple(rows)
    validate_wire_rows(
        result,
        category=category,
        journal_id=journal_id,
        journal_scope=journal_scope,
        allowed_hosts=allowed_hosts,
    )
    return result
