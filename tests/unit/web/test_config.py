"""Private alpha configuration is separate from persisted scientific contracts."""

import importlib.util

import pytest


def settings_type():
    assert importlib.util.find_spec("novelty_harness.web") is not None, (
        "The approved private alpha configuration is not implemented"
    )
    from novelty_harness.web.config import AlphaSettings

    return AlphaSettings


def test_server_only_secrets_are_required_and_redacted(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "private-model-key")
    monkeypatch.setenv("NOVCHECK_ALPHA_PASSWORD", "owner-private-password")
    settings = settings_type()(_env_file=None)
    assert settings.model == "deepseek-flash"
    assert settings.host == "127.0.0.1" and settings.port == 8765
    assert settings.max_model_calls == 60
    assert settings.max_report_calls == 12
    assert settings.max_output_tokens == 8192
    assert settings.deadline_seconds == 1800
    assert "private-model-key" not in settings.model_dump_json()
    assert "owner-private-password" not in repr(settings)


def test_missing_credentials_and_public_bind_are_rejected(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("NOVCHECK_ALPHA_PASSWORD", raising=False)
    with pytest.raises(ValueError):
        settings_type()(_env_file=None)
    with pytest.raises(ValueError):
        settings_type()(
            DEEPSEEK_API_KEY="key", password="long-password", host="0.0.0.0", _env_file=None
        )


def test_larger_output_allowance_requires_explicit_private_configuration(tmp_path):
    from novelty_harness.web.config import read_private_settings

    default = settings_type()(
        DEEPSEEK_API_KEY="recorded-key", password="recorded-password", _env_file=None
    )
    assert default.max_output_tokens == 8192
    path = tmp_path / "alpha.env"
    path.write_text(
        "DEEPSEEK_API_KEY=recorded-key\nNOVCHECK_ALPHA_PASSWORD=recorded-password\n"
        "NOVCHECK_ALPHA_MAX_OUTPUT_TOKENS=32768\n"
    )
    path.chmod(0o600)
    opted_in = read_private_settings(path)
    assert opted_in.max_output_tokens == 32768
    assert opted_in.max_model_calls == 60
    assert opted_in.deadline_seconds == 1800


@pytest.mark.parametrize("limit", [255, 32769])
def test_output_allowance_rejects_values_outside_approved_bounds(limit):
    with pytest.raises(ValueError):
        settings_type()(
            DEEPSEEK_API_KEY="recorded-key",
            password="recorded-password",
            max_output_tokens=limit,
            _env_file=None,
        )


def test_reference_batch_profile_requires_explicit_selection():
    values = {"DEEPSEEK_API_KEY": "recorded-key", "password": "recorded-password"}
    default = settings_type()(**values, _env_file=None)
    assert default.execution_profile == "legacy-v1"
    selected = settings_type()(
        **values, execution_profile="private-alpha-reference-batch-v1", _env_file=None
    )
    assert selected.execution_profile == "private-alpha-reference-batch-v1"
    assert selected.max_model_calls == default.max_model_calls
    assert selected.deadline_seconds == default.deadline_seconds


@pytest.mark.parametrize("profile", ["unknown", "", "reference-v2"])
def test_unknown_execution_profile_is_rejected(profile):
    with pytest.raises(ValueError):
        settings_type()(
            DEEPSEEK_API_KEY="recorded-key",
            password="recorded-password",
            execution_profile=profile,
            _env_file=None,
        )
