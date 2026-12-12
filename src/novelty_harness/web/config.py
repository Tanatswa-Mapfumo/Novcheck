"""Server-only alpha configuration; no persisted scientific schema changes."""

import stat
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, DotEnvSettingsSource, SettingsConfigDict

ORDINARY_MAX_DEADLINE_SECONDS = 1800
LIVE_SMOKE_MAX_DEADLINE_SECONDS = 5400
LIVE_SMOKE_MAX_MODEL_CALLS = 33


class AlphaSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="NOVCHECK_ALPHA_", extra="forbid", frozen=True)

    api_key: SecretStr = Field(validation_alias="DEEPSEEK_API_KEY")
    password: SecretStr
    model: str = "deepseek-flash"
    host: Literal["127.0.0.1"] = "127.0.0.1"
    port: int = Field(default=8765, ge=1024, le=65535)
    data_dir: Path = Path.home() / ".local/share/novcheck-alpha"
    max_model_calls: int = Field(default=60, ge=1, le=60)
    max_output_tokens: int = Field(default=8192, ge=256, le=32768)
    max_report_calls: int = Field(default=12, ge=0, le=12)
    max_provider_calls: int = Field(default=24, ge=1, le=24)
    max_documents: int = Field(default=12, ge=1, le=12)
    max_deep_rounds: int = Field(default=1, ge=0, le=1)
    # Web default and ordinary ceiling stay 1800 s. Only an explicitly marked,
    # owner-approved single live smoke run may extend it (see live_smoke_run).
    deadline_seconds: int = Field(default=1800, ge=60, le=LIVE_SMOKE_MAX_DEADLINE_SECONDS)
    execution_profile: Literal["legacy-v1", "private-alpha-reference-batch-v1"] = "legacy-v1"
    live_smoke_run: bool = False

    @model_validator(mode="after")
    def bound_extended_deadline(self) -> "AlphaSettings":
        if self.deadline_seconds > ORDINARY_MAX_DEADLINE_SECONDS and not (
            self.live_smoke_run
            and self.execution_profile == "private-alpha-reference-batch-v1"
            and self.max_model_calls <= LIVE_SMOKE_MAX_MODEL_CALLS
        ):
            raise ValueError(
                "deadlines above 1800 s require a marked reference-profile live smoke run "
                "capped at 33 model calls"
            )
        return self

    @field_validator("api_key", "password")
    @classmethod
    def require_server_secret(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if not raw.strip() or "\n" in raw or "\r" in raw:
            raise ValueError("server credentials must be nonempty single-line values")
        return value

    @field_validator("password")
    @classmethod
    def require_owner_password(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 12:
            raise ValueError("owner password requires at least 12 characters")
        return value

    @field_validator("model")
    @classmethod
    def require_model(cls, value: str) -> str:
        if value not in {"deepseek-flash", "deepseek-v4-pro"}:
            raise ValueError("select an explicitly supported DeepSeek model")
        return value


def read_private_settings(path: Path) -> AlphaSettings:
    """Load only an existing owner-private server file; never create credentials."""
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
        raise ValueError("server configuration must be a private regular file")
    values = DotEnvSettingsSource(AlphaSettings, env_file=path)()
    values["data_dir"] = path.parent / "data"
    return AlphaSettings.model_validate(values)
