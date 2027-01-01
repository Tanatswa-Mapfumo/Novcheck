"""ADR-157 (Proposed): the kit and the optional OpenAlex key file. Offline."""

import json

import pytest

from novelty_harness.web import config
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


def test_a_job_that_would_read_another_key_file_is_refused(tmp_path, monkeypatch, capsys) -> None:
    path = tmp_path / "openalex.env"
    path.write_text(f"OPENALEX_API_KEY={SECRET}\n")
    path.chmod(0o600)
    record = tmp_path / "approval.json"
    record.write_text("{}")
    read = config.read_private_settings
    (tmp_path / "alpha.env").write_text(
        "DEEPSEEK_API_KEY=recorded-only\nNOVCHECK_ALPHA_PASSWORD=recorded-owner-password\n"
    )
    (tmp_path / "alpha.env").chmod(0o600)
    elsewhere = tmp_path / "other" / "data"
    monkeypatch.setattr(
        config,
        "read_private_settings",
        lambda path: read(path).model_copy(update={"data_dir": elsewhere}),
    )
    args = namespace(tmp_path, approval_record=record)
    assert live_smoke.paid_run(args, [], {}) == 2
    printed = capsys.readouterr().out
    assert "another OpenAlex key file" in printed and SECRET not in printed
    (refused,) = (tmp_path / "evidence").rglob("refused.json")
    assert "another" in json.loads(refused.read_text())["reason"] and not elsewhere.exists()
