"""ADR-157 (Proposed): the owner's free OpenAlex key, from its own private file."""

import os
import re
import stat
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Final

from pydantic import SecretStr

KEY_FILE: Final = "openalex.env"  # beside the owner's protected file, never in it
MAX_BYTES: Final = 4096
REFUSED_FILE: Final = "openalex-key-refused.json"  # in the job, only if it happened
KEY_NAME: Final = "OPENALEX_API_KEY"


class BadKeyFile(ValueError):
    """Its text is one of the fixed ones below, so it can be printed."""


class OpenAlexKey:
    """What a provider asks for a token; printing it shows no value. Once refused it is
    not sent again, and ``on_refused`` is told the kind of refusal, never the answer."""

    def __init__(self, value: SecretStr) -> None:
        self._value: SecretStr | None = value
        self.on_refused: Callable[[int, str], None] = lambda status, category: None

    def resolve(self) -> str | None:
        return self._value.get_secret_value() if self._value else None

    def refuse(self, status: int, category: str) -> None:
        if self._value is not None:
            self._value = None
            with suppress(OSError):  # a note that cannot be written ends no run
                self.on_refused(status, category)


def through_a_link(path: Path) -> bool:
    """Whether links on the way lead to another place than the path as written, also where
    a ".." hides the link. The same place without a link on it is no fault."""
    return os.path.realpath(path) != os.path.abspath(path)


def read_openalex_key(path: Path) -> OpenAlexKey | None:
    """The key, or None where there is no file. No message holds a part of the file."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError:
        raise BadKeyFile("the OpenAlex key file is not a plain file you can read") from None
    try:
        if through_a_link(path):
            raise BadKeyFile("the OpenAlex key file must not be reached through a link")
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or stat.S_IMODE(info.st_mode) & 0o077
            or info.st_uid != os.getuid()
        ):
            raise BadKeyFile(
                "the OpenAlex key file must be your own plain file, readable by you alone"
            )
        data = os.read(descriptor, MAX_BYTES + 1)
    finally:
        os.close(descriptor)
    text = data.decode("utf-8", errors="replace") if len(data) <= MAX_BYTES else ""
    rows = [r for r in text.splitlines() if r.strip() and not r.lstrip().startswith("#")]
    name, _, value = (rows[0] if len(rows) == 1 else "").partition("=")
    value = value.strip().strip("\"'")
    # The key is cut out of every answer as text, so it may not be a number, a short word
    # or something that is written differently in an address.
    if name.strip() != KEY_NAME or not re.fullmatch(r"(?=.*[A-Za-z])[A-Za-z0-9_-]{12,200}", value):
        raise BadKeyFile(f"the OpenAlex key file must hold exactly one line, {KEY_NAME}=...")
    return OpenAlexKey(SecretStr(value))
