"""ADR-157 (Proposed): the kit and the optional OpenAlex key file. Offline."""

import pytest

from scripts import live_smoke
from tests.unit.web.test_live_smoke_kit import by_name, namespace

SECRET = "not-a-real-key-0123456789"


def test_preflight_names_the_file_only_where_there_is_one(tmp_path) -> None:
    path = tmp_path / "openalex.env"
    args = namespace(tmp_path)
    before, facts_before = live_smoke.preflight(args)
    assert "openalex_key_file" not in by_name(before)
    path.write_text(f"OPENALEX_API_KEY={SECRET}\n")
    for mode, ok in ((0o600, True), (0o644, False)):
        path.chmod(mode)
        after, facts = live_smoke.preflight(args)
        assert by_name(after)["openalex_key_file"].ok is ok
        assert [c for c in after if c.name != "openalex_key_file"] == before
        assert facts == facts_before and SECRET not in repr(after)


@pytest.mark.parametrize("text", ["OPENALEX_API_KEY=\n", f"{SECRET}\n"])
def test_a_paid_run_is_refused_before_anything_is_written(tmp_path, capsys, text) -> None:
    path = tmp_path / "openalex.env"
    path.write_text(text)
    path.chmod(0o600)
    args = namespace(tmp_path)
    before = sorted(tmp_path.rglob("*"))
    assert live_smoke.paid_run(args, [], {}) == 2
    printed = capsys.readouterr().out
    assert printed.startswith("REFUSED: the OpenAlex key file") and SECRET not in printed
    assert sorted(tmp_path.rglob("*")) == before
