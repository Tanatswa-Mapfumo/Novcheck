"""Security boundary errors contain machine identifiers, never raw payloads."""

import re


def _machine_identifier(value: object, pattern: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError("invalid security boundary identifier")
    return value


class SecurityBoundaryError(ValueError):
    def __init__(self, *, reason_code: str, boundary_id: str) -> None:
        self.reason_code = _machine_identifier(reason_code, r"[A-Z][A-Z0-9_]{0,127}")
        self.boundary_id = _machine_identifier(boundary_id, r"[A-Za-z][A-Za-z0-9_-]{0,127}")
        super().__init__(self.reason_code)
