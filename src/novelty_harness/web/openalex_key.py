"""ADR-157 (Proposed): the owner's free OpenAlex key, from its own private file."""

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from pydantic import SecretStr

KEY_FILE: Final = "openalex.env"  # beside the owner's protected file, never in it
KEY_NAME: Final = "OPENALEX_API_KEY"


class BadKeyFile(ValueError):
    """Its text is one of the fixed ones below, so it can be printed."""


@dataclass(frozen=True)
class OpenAlexKey:
    """What a provider asks for a token; printing it shows no value."""

    value: SecretStr

    def resolve(self) -> str:
        return self.value.get_secret_value()


def read_openalex_key(path: Path) -> OpenAlexKey | None:
    """The key, or None where there is no file. No message holds a part of the file."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError:
        raise BadKeyFile("the OpenAlex key file is not a plain file you can read") from None
    try:
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or stat.S_IMODE(info.st_mode) & 0o077
            or info.st_uid != os.getuid()
        ):
            raise BadKeyFile(
                "the OpenAlex key file must be your own plain file, readable by you alone"
            )
        text = os.read(descriptor, 4096).decode("utf-8", errors="replace")
    finally:
        os.close(descriptor)
    rows = [r for r in text.splitlines() if r.strip() and not r.lstrip().startswith("#")]
    name, _, value = (rows[0] if len(rows) == 1 else "").partition("=")
    value = value.strip().strip("\"'")
    # A short value would be cut out of every answer as if it were the key.
    if name.strip() != KEY_NAME or not re.fullmatch(r"[!-~]{12,200}", value):
        raise BadKeyFile(f"the OpenAlex key file must hold exactly one line, {KEY_NAME}=...")
    return OpenAlexKey(SecretStr(value))
