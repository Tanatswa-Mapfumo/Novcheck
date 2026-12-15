"""ADR-064: the worker records the one-run peak-hours permission and its prices in
run-settings.json; absent, the record's bytes are unchanged. Offline, no network."""

import json

import pytest

from novelty_harness.web.config import AlphaSettings
from tests.unit.web.test_reference_composition import _phase6_composition

PEAK = {
    "peak_hours_permission": "owner-peak-20261215",
    "peak_price_input_per_mtok": 1.32,
    "peak_price_output_per_mtok": 3.96,
}


def _settings(**extra):
    return AlphaSettings.model_validate(
        {
            "DEEPSEEK_API_KEY": "recorded-only",
            "password": "recorded-owner-password",
            "execution_profile": "private-alpha-reference-batch-v1",
            "live_smoke_run": True,
            "max_model_calls": 33,
            "max_report_calls": 0,
            **extra,
        }
    )


@pytest.mark.asyncio
async def test_worker_records_the_peak_permission_and_prices_exactly(tmp_path, monkeypatch):
    await _phase6_composition(tmp_path, monkeypatch, _settings(**PEAK))
    assert (tmp_path / "run-settings.json").read_text() == (
        json.dumps(
            {
                **PEAK,
                "peak_hours_permission_source": "live-smoke one-run owner permission (ADR-064)",
            }
        )
        + "\n"
    )


@pytest.mark.asyncio
async def test_without_the_peak_fields_run_settings_bytes_are_unchanged(tmp_path, monkeypatch):
    await _phase6_composition(tmp_path, monkeypatch, _settings())
    assert not (tmp_path / "run-settings.json").exists()
    other = tmp_path / "other"
    other.mkdir()
    await _phase6_composition(other, monkeypatch, _settings(phase6_max_sources_per_mcu=1))
    assert (other / "run-settings.json").read_bytes() == (
        b'{"phase6_max_sources_per_mcu": 1, "phase6_default_max_sources_per_mcu": 3, '
        b'"source": "live-smoke per-run setting (ADR-059, tightening only)"}\n'
    )
