"""ADR-136 (Proposed): the kit's --model option. Offline; no network, no key."""

import pytest

from scripts import live_smoke
from tests.unit.web.test_live_smoke_kit import approval, namespace


def test_the_default_model_is_unchanged() -> None:
    assert live_smoke.parse(["--dry-run"]).model == live_smoke.MODEL == "deepseek-v4-pro"
    assert live_smoke.overrides(33, 5400) == live_smoke.overrides(33, 5400, model=live_smoke.MODEL)
    assert live_smoke.overrides(33, 5400)["NOVCHECK_ALPHA_MODEL"] == "deepseek-v4-pro"


def test_the_default_model_keeps_its_price_arguments(tmp_path) -> None:
    given = namespace(
        tmp_path, model="deepseek-v4-pro", price_input_per_mtok=0.66, price_output_per_mtok=1.98
    )
    assert live_smoke.resolve_model_prices(given) is None
    assert (given.price_input_per_mtok, given.price_output_per_mtok) == (0.66, 1.98)
    none = namespace(tmp_path, model="deepseek-v4-pro")
    assert live_smoke.resolve_model_prices(none) is None
    assert none.price_input_per_mtok is None  # still refused later for --max-spend, as before
    _, facts = live_smoke.preflight(given)
    assert "model" not in facts and "model_prices_per_mtok" not in facts


def test_an_unknown_model_is_refused(tmp_path) -> None:
    refusal = live_smoke.resolve_model_prices(namespace(tmp_path, model="deepseek-chat"))
    assert refusal is not None and "price table" in refusal
    with pytest.raises(ValueError, match="price table"):
        live_smoke.overrides(33, 5400, model="deepseek-chat")
    assert live_smoke.main(["--model", "deepseek-chat", "--dry-run"]) == 2


def test_flash_takes_its_prices_from_the_table_only(tmp_path) -> None:
    passed = namespace(
        tmp_path, model="deepseek-flash", price_input_per_mtok=0.01, price_output_per_mtok=0.01
    )
    assert "no price arguments" in (live_smoke.resolve_model_prices(passed) or "")
    one = namespace(tmp_path, model="deepseek-flash", price_output_per_mtok=0.6)
    assert live_smoke.resolve_model_prices(one) is not None
    off = namespace(tmp_path, model="deepseek-flash")
    assert live_smoke.resolve_model_prices(off) is None
    assert (off.price_input_per_mtok, off.price_output_per_mtok) == (0.15, 0.60)
    peak = namespace(tmp_path, model="deepseek-flash", peak_hours_permission="permit")
    assert live_smoke.resolve_model_prices(peak) is None
    assert (peak.price_input_per_mtok, peak.price_output_per_mtok) == (0.30, 1.20)
    _, facts = live_smoke.preflight(off)
    assert facts["model"] == "deepseek-flash"
    assert facts["model_prices_per_mtok"] == [0.15, 0.60]
    assert facts["effective_overlay"]["NOVCHECK_ALPHA_MODEL"] == "deepseek-flash"


def test_the_record_must_name_the_run_model() -> None:
    check = live_smoke.validate_approval
    flash = approval(model="deepseek-flash")
    assert check(approval(), cap=33, deadline=5400, prior_calls=136) == []
    assert check(flash, cap=33, deadline=5400, prior_calls=136, model="deepseek-flash") == []
    assert check(approval(), cap=33, deadline=5400, prior_calls=136, model="deepseek-flash")
    assert check(flash, cap=33, deadline=5400, prior_calls=136)


def test_the_flash_overlay_reaches_the_settings(tmp_path) -> None:
    from novelty_harness.web.config import AlphaSettings

    values = live_smoke.overrides(33, 5400, model="deepseek-flash")
    assert AlphaSettings.model_fields["model"].default == "deepseek-flash"
    assert values["NOVCHECK_ALPHA_MODEL"] in {"deepseek-flash", "deepseek-v4-pro"}


def test_pro_only_tools_refuse_a_job_another_model_ran(tmp_path) -> None:
    import json

    # Mac m2: no journal means the model cannot be shown, so the job is refused.
    assert "unknown" in (live_smoke.other_model_refusal(tmp_path) or "")
    observed = tmp_path / "model-observations.jsonl"
    observed.write_text(json.dumps({"actual_model": "deepseek-v4-pro"}) + "\n")
    assert live_smoke.other_model_refusal(tmp_path) is None
    observed.write_text(json.dumps({"tokens": 3}) + "\n")  # a row without a model
    assert "unknown" in (live_smoke.other_model_refusal(tmp_path) or "")
    observed.unlink()
    journal = tmp_path / "model-usage-live.jsonl"
    journal.write_text(json.dumps({"actual_model": "deepseek-v4-pro"}) + "\n")
    assert live_smoke.other_model_refusal(tmp_path) is None
    journal.write_text(journal.read_text() + json.dumps({"actual_model": "deepseek-flash"}) + "\n")
    assert "deepseek-flash" in (live_smoke.other_model_refusal(tmp_path) or "")
    journal.write_text("not json\n")
    assert "unknown" in (live_smoke.other_model_refusal(tmp_path) or "")


def test_the_paid_run_compares_the_effective_model_with_the_run_model() -> None:
    import inspect

    source = inspect.getsource(live_smoke.paid_run)
    wanted = source.split("wanted = (", 1)[1].split("    )", 1)[0]
    assert 'getattr(args, "model", MODEL)' in wanted


def test_pro_price_arguments_are_never_below_the_table(tmp_path) -> None:
    """Mac m1: a low Pro price would under-count spend against the run's limit."""
    low = namespace(
        tmp_path, model="deepseek-v4-pro", price_input_per_mtok=0.10, price_output_per_mtok=1.98
    )
    assert "below" in (live_smoke.resolve_model_prices(low) or "")
    high = namespace(
        tmp_path, model="deepseek-v4-pro", price_input_per_mtok=0.70, price_output_per_mtok=2.50
    )
    assert live_smoke.resolve_model_prices(high) is None
    assert (high.price_input_per_mtok, high.price_output_per_mtok) == (0.70, 2.50)
    peak_low = namespace(
        tmp_path,
        model="deepseek-v4-pro",
        price_input_per_mtok=0.66,
        price_output_per_mtok=1.98,
        peak_hours_permission="owner card",
    )
    assert "peak" in (live_smoke.resolve_model_prices(peak_low) or "")
