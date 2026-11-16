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
