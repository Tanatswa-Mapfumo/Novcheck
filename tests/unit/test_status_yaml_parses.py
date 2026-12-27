"""The maintained development status file must stay valid YAML (it was not, from at
least ec5cde1 until 27 Dec 2026: unquoted ": " inside long values)."""

from pathlib import Path

import yaml

STATUS = Path(__file__).resolve().parents[2] / "docs" / "development" / "status.yaml"


def test_the_status_file_parses_as_a_mapping() -> None:
    data = yaml.safe_load(STATUS.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    assert "schema_version" in data
