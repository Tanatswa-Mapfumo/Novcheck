"""ADR-114: the kit selects part scope by default, carries it through the overlay and
checks it against the owner's approval record. No job, no network, no call."""

import pytest

from novelty_harness.intake.pipeline import UnderstandingComponents
from novelty_harness.web.config import AlphaSettings, read_private_settings
from scripts import live_smoke
from tests.unit.web.test_live_smoke_kit import BASE_TEXT, approval, private


def test_the_kit_selects_part_scope_by_default() -> None:
    assert live_smoke.parse(["--dry-run"]).decomposition_scope == "part-scope-v1"
    args = live_smoke.parse(["--dry-run", "--decomposition-scope", "original"])
    assert args.decomposition_scope == "original"
    with pytest.raises(SystemExit):
        live_smoke.parse(["--dry-run", "--decomposition-scope", "other"])


def test_the_overlay_carries_the_scope(tmp_path) -> None:
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    overlay = tmp_path / "overlay.env"
    values = live_smoke.overrides(33, 5400, max_targets=8, decomposition_scope="part-scope-v1")
    live_smoke.write_smoke_overlay(base, overlay, values)
    assert read_private_settings(overlay).decomposition_scope == "part-scope-v1"
    # ADR-115 follow-up: the part-scope counts are written with the finish check, so
    # part scope without its maximum is refused (the kit always passes it).
    alone = tmp_path / "alone.env"
    live_smoke.write_smoke_overlay(
        base, alone, live_smoke.overrides(33, 5400, decomposition_scope="part-scope-v1")
    )
    with pytest.raises(ValueError, match="settings:value_error"):
        read_private_settings(alone)
    plain = tmp_path / "plain.env"
    live_smoke.write_smoke_overlay(base, plain, live_smoke.overrides(33, 5400))
    assert "DECOMPOSITION_SCOPE" not in plain.read_text()
    assert read_private_settings(plain).decomposition_scope == "original"
    with pytest.raises(ValueError, match="decomposition scope"):
        live_smoke.overrides(33, 5400, decomposition_scope="part-scope-v9")
    # ADR-118: part-scope-v2 is part scope plus pairing by mutual best match.
    second = tmp_path / "second.env"
    live_smoke.write_smoke_overlay(
        base,
        second,
        live_smoke.overrides(33, 5400, max_targets=8, decomposition_scope="part-scope-v2"),
    )
    assert read_private_settings(second).decomposition_scope == "part-scope-v2"
    third = tmp_path / "third.env"
    live_smoke.write_smoke_overlay(
        base,
        third,
        live_smoke.overrides(33, 5400, max_targets=8, decomposition_scope="part-scope-v3"),
    )
    assert read_private_settings(third).decomposition_scope == "part-scope-v3"


def test_only_a_marked_reference_live_smoke_run_may_select_it(tmp_path) -> None:
    text = BASE_TEXT + "\nNOVCHECK_ALPHA_DECOMPOSITION_SCOPE=part-scope-v1\n"
    with pytest.raises(ValueError, match="server configuration is invalid"):
        read_private_settings(private(tmp_path / "alpha.env", text))
    assert "decomposition_scope" in AlphaSettings.model_fields


def test_the_record_names_the_original_scope() -> None:
    check = live_smoke.validate_approval
    run = {"cap": 33, "deadline": 5400, "prior_calls": 136}
    assert check(approval(), **run, decomposition_scope="part-scope-v1") == []
    assert check(approval(), **run, decomposition_scope="original")  # must be named
    assert (
        check(approval(decomposition_scope="original"), **run, decomposition_scope="original") == []
    )
    assert check(
        approval(decomposition_scope="original"), **run, decomposition_scope="part-scope-v1"
    )
    assert check(approval(), **run) == []  # a caller that does not check it


def test_the_understanding_session_needs_the_reference_profile() -> None:
    from types import SimpleNamespace

    runner = SimpleNamespace(audits=[])
    with pytest.raises(ValueError, match="part scope requires"):
        UnderstandingComponents(runner, part_scope=True)  # type: ignore[arg-type]
    session = UnderstandingComponents(
        runner,  # type: ignore[arg-type]
        reconciliation_profile="mcu-reference-plan-v1",
        part_scope=True,
    )
    assert session.part_scope is True


def test_the_job_summary_shows_the_scope_and_the_finish_check(tmp_path) -> None:
    import json

    job = tmp_path / "job"
    job.mkdir()
    (job / "status.json").write_text(json.dumps({"state": "failed"}))
    summary = live_smoke.summarize_job(job)
    assert "decomposition_scope" not in summary and "finish_check" not in summary
    (job / "run-settings.json").write_text(
        json.dumps({"max_targets": 8, "decomposition_scope": "part-scope-v1"})
    )
    (job / "finish-check-v1.json").write_text(
        json.dumps(
            {
                "contract_kind": "finish-check-v1",
                "parts": 24,
                "targets": 27,
                "finish_floor": 126,
                "remaining_calls": 66,
                "refusals": ["TARGETS_ABOVE_MAXIMUM"],
            }
        )
    )
    summary = live_smoke.summarize_job(job)
    assert summary["decomposition_scope"] == "part-scope-v1" and summary["max_targets"] == 8
    assert summary["finish_check"]["refusals"] == ["TARGETS_ABOVE_MAXIMUM"]
    assert summary["finish_check"]["finish_floor"] == 126
    assert "decomposition_disagreements" not in summary["finish_check"]  # only when recorded
    checked = json.loads((job / "finish-check-v1.json").read_text())
    checked["decomposition_disagreements"] = {"unresolved": 2, "combination_links": 1}
    (job / "finish-check-v1.json").write_text(json.dumps(checked))
    shown = live_smoke.summarize_job(job)["finish_check"]["decomposition_disagreements"]
    assert shown == {"unresolved": 2, "combination_links": 1}  # ADR-116
    (job / "finish-check-v1.json").write_text("not json")
    assert live_smoke.summarize_job(job)["finish_check"] == "unreadable"


def test_part_scope_and_the_finish_check_maximum_go_together() -> None:
    """ADR-115 follow-up (Mac review m-b): the counts the report list checks are written
    with the finish check, so part scope without its maximum is refused."""
    from novelty_harness.web.config import AlphaSettings

    base = {
        "DEEPSEEK_API_KEY": "recorded-only-key",
        "password": "recorded-only-owner-password",
        "execution_profile": "private-alpha-reference-batch-v1",
        "live_smoke_run": True,
        "decomposition_scope": "part-scope-v1",
    }
    with pytest.raises(ValueError, match="part scope needs the finish check's maximum"):
        AlphaSettings.model_validate(base)
    assert AlphaSettings.model_validate(base | {"max_targets": 8}).max_targets == 8


def test_the_scoped_disagreement_rule_is_named_and_needs_part_scope_v3(tmp_path) -> None:
    # ADR-121: default every-target, nothing written; scoped-v1 only with v3 and the
    # finish check, and the record must name it.
    assert live_smoke.parse(["--dry-run"]).disagreement_scope == "every-target"
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    plain = tmp_path / "plain.env"
    live_smoke.write_smoke_overlay(
        base,
        plain,
        live_smoke.overrides(33, 5400, max_targets=8, decomposition_scope="part-scope-v3"),
    )
    assert "DISAGREEMENT_SCOPE" not in plain.read_text()
    assert read_private_settings(plain).disagreement_scope == "every-target"
    scoped = tmp_path / "scoped.env"
    live_smoke.write_smoke_overlay(
        base,
        scoped,
        live_smoke.overrides(
            33,
            5400,
            max_targets=8,
            decomposition_scope="part-scope-v3",
            disagreement_scope="scoped-v1",
        ),
    )
    assert read_private_settings(scoped).disagreement_scope == "scoped-v1"
    for scope in ("part-scope-v1", "part-scope-v2"):
        with pytest.raises(ValueError, match="part-scope-v3"):
            live_smoke.overrides(
                33, 5400, max_targets=8, decomposition_scope=scope, disagreement_scope="scoped-v1"
            )
    with pytest.raises(ValueError, match="disagreement scope"):
        live_smoke.overrides(33, 5400, disagreement_scope="scoped-v9")
    hand = BASE_TEXT + (
        "\nNOVCHECK_ALPHA_LIVE_SMOKE_RUN=true\nNOVCHECK_ALPHA_MAX_TARGETS=8\n"
        "NOVCHECK_ALPHA_DECOMPOSITION_SCOPE=part-scope-v1\n"
        "NOVCHECK_ALPHA_DISAGREEMENT_SCOPE=scoped-v1\n"
    )
    with pytest.raises(ValueError):
        read_private_settings(private(tmp_path / "hand.env", hand))
    check = live_smoke.validate_approval
    run = {"cap": 33, "deadline": 5400, "prior_calls": 136}
    assert check(approval(), **run) == []
    assert check(approval(), **run, disagreement_scope="scoped-v1")  # must be named
    named = approval(disagreement_scope="scoped-v1")
    assert check(named, **run, disagreement_scope="scoped-v1") == []
    assert check(named, **run)  # a record naming it cannot run without it


def test_stem_compared_combination_links_are_named_and_need_part_scope_v3(tmp_path) -> None:
    # ADR-122: default exact-v1, nothing written; stem-v1 only with v3, named in the record.
    assert live_smoke.parse(["--dry-run"]).combination_links == "exact-v1"
    base = private(tmp_path / "alpha.env", BASE_TEXT)
    stem = tmp_path / "stem.env"
    live_smoke.write_smoke_overlay(
        base,
        stem,
        live_smoke.overrides(
            33,
            5400,
            max_targets=8,
            decomposition_scope="part-scope-v3",
            combination_links="stem-v1",
        ),
    )
    assert read_private_settings(stem).combination_links == "stem-v1"
    with pytest.raises(ValueError, match="part-scope-v3"):
        live_smoke.overrides(
            33,
            5400,
            max_targets=8,
            decomposition_scope="part-scope-v1",
            combination_links="stem-v1",
        )
    with pytest.raises(ValueError, match="combination links rule"):
        live_smoke.overrides(33, 5400, combination_links="loose")
    check = live_smoke.validate_approval
    run = {"cap": 33, "deadline": 5400, "prior_calls": 136}
    assert check(approval(), **run, combination_links="stem-v1")
    assert check(approval(combination_links="stem-v1"), **run, combination_links="stem-v1") == []
    assert check(approval(combination_links="stem-v1"), **run)
