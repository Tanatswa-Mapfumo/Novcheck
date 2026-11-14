"""Credential setup never echoes values or overwrites existing secrets."""

import importlib.util
import stat

import pytest


def configure():
    assert importlib.util.find_spec("novelty_harness.web.configure") is not None, (
        "The approved secure owner credential setup is not implemented"
    )
    from novelty_harness.web.configure import configure_credentials

    return configure_credentials


def test_private_file_roundtrip_without_echo_or_overwrite(tmp_path, capsys):
    from novelty_harness.web.config import AlphaSettings

    destination = tmp_path / "private" / "alpha.env"
    values = iter(
        ["test-deepseek-private-key", 'owner-café-password-"safe"', 'owner-café-password-"safe"']
    )
    configure()(destination, reader=lambda prompt: next(values))
    assert stat.S_IMODE(destination.stat().st_mode) == 0o600
    settings = AlphaSettings(_env_file=destination)
    assert settings.api_key.get_secret_value() == "test-deepseek-private-key"
    assert settings.password.get_secret_value() == 'owner-café-password-"safe"'
    assert "test-deepseek-private-key" not in capsys.readouterr().out
    original = destination.read_bytes()
    with pytest.raises(FileExistsError):
        configure()(destination, reader=lambda prompt: "must-not-write")
    assert destination.read_bytes() == original


@pytest.mark.parametrize(
    "values",
    [
        ["", "owner-password-1234", "owner-password-1234"],
        ["key", "short", "short"],
        ["key", "owner-password-1234", "mismatched-password"],
    ],
)
def test_invalid_credentials_never_create_a_partial_file(tmp_path, values):
    answers = iter(values)
    destination = tmp_path / "alpha.env"
    with pytest.raises(ValueError):
        configure()(destination, reader=lambda prompt: next(answers))
    assert not destination.exists()
