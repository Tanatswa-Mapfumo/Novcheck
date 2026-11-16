"""Production startup fails closed before launching unsupported or unconfigured work."""

import importlib
import importlib.util

import pytest


def entry():
    assert importlib.util.find_spec("novelty_harness.web.__main__") is not None, (
        "service entry missing"
    )
    return importlib.import_module("novelty_harness.web.__main__")


def test_production_entry_explicitly_rejects_linux(monkeypatch, capsys):
    module = entry()
    monkeypatch.setattr(module.sys, "platform", "linux")
    assert module.main([]) != 0
    assert "Darwin" in capsys.readouterr().out


def test_missing_private_configuration_never_starts_a_server(tmp_path, monkeypatch, capsys):
    module = entry()
    monkeypatch.setattr(module.sys, "platform", "darwin")
    monkeypatch.setattr(
        module, "create_server", lambda *args, **kwargs: pytest.fail("server started")
    )
    assert module.main(["--config", str(tmp_path / "missing.env")]) != 0
    assert "configuration" in capsys.readouterr().out


def test_public_configuration_file_is_rejected_before_reading_secret_values(tmp_path):
    from novelty_harness.web.config import read_private_settings

    path = tmp_path / "alpha.env"
    path.write_text(
        'DEEPSEEK_API_KEY="private-value"\nNOVCHECK_ALPHA_PASSWORD="private-owner-password"\n'
    )
    path.chmod(0o644)
    with pytest.raises(ValueError, match="private regular"):
        read_private_settings(path)


def test_explicit_protected_config_binds_secrets_over_ambient_environment(tmp_path, monkeypatch):
    from novelty_harness.web.config import read_private_settings

    path = tmp_path / "alpha.env"
    path.write_text('DEEPSEEK_API_KEY="file-key"\nNOVCHECK_ALPHA_PASSWORD="file-owner-password"\n')
    path.chmod(0o600)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "different-ambient-key")
    monkeypatch.setenv("NOVCHECK_ALPHA_PASSWORD", "different-ambient-password")
    settings = read_private_settings(path)
    assert settings.api_key.get_secret_value() == "file-key"
    assert settings.password.get_secret_value() == "file-owner-password"
