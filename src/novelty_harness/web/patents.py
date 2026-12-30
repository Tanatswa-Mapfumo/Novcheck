"""ADR-152 (Proposed): what a run needs to search patents: the EPO's key file, and calls
enough to compare what it finds."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Protocol

import httpx
from pydantic import JsonValue

from novelty_harness.application.execution_budget import (
    FinishCheck,
    expected_phase7_input_tokens,
)
from novelty_harness.research.follow_up import CALL_MARGIN, MAX_MODEL_CALLS

CREDENTIALS_FILE: Final = "epo-ops.env"  # beside the owner's protected file
HOST: Final = "ops.epo.org"
NAMES: Final = ("EPO_OPS_KEY", "EPO_OPS_SECRET")
# One more comparison (a mapping and a check) for at most this many targets.
MAX_PLACES: Final = 8
CALLS_PER_PLACE: Final = 2


class WireBudgetPort(Protocol):
    async def before_request(self, request: httpx.Request) -> None: ...


class BadFile(ValueError):
    """Its text is one of the fixed ones below, so it can be printed."""


class PrivateValue:
    def __init__(self, value: str) -> None:
        self._value = value

    def resolve(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "PrivateValue(hidden)"


@dataclass(frozen=True)
class PatentAccess:
    key: PrivateValue
    secret: PrivateValue
    budget: WireBudgetPort


def read_credentials(path: Path) -> tuple[PrivateValue, PrivateValue]:
    """Exactly the two names, in a private file. No message ever holds a value."""
    try:
        info = path.lstat()
    except OSError:
        raise BadFile("credentials file is not there or cannot be read") from None
    if (
        not stat.S_ISREG(info.st_mode)
        or stat.S_IMODE(info.st_mode) & 0o077
        or info.st_uid != os.getuid()
    ):
        raise BadFile("credentials file must be your own plain file, readable by you alone")
    found: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:  # its message would quote a byte of the file
        raise BadFile("credentials file must be plain UTF-8 text") from None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        name, _, value = line.partition("=")
        name, value = name.strip(), value.strip().strip("\"'")
        if name not in NAMES or name in found or not value:
            raise BadFile(f"credentials file must hold exactly {' and '.join(NAMES)}")
        found[name] = value
    if set(found) != set(NAMES):
        raise BadFile(f"credentials file must hold exactly {' and '.join(NAMES)}")
    return PrivateValue(found[NAMES[0]]), PrivateValue(found[NAMES[1]])


@dataclass(frozen=True, slots=True)
class PatentCheck:
    """The finish check's numbers with the extra comparisons added to them. The finish
    check itself is unchanged, and both must pass."""

    places: int
    extra_calls: int
    follow_up_calls: int
    combination_calls: int
    finish_floor: int
    remaining_calls: int
    expected_phase7_input_tokens: int
    refusals: tuple[str, ...]

    def as_json(self) -> dict[str, JsonValue]:
        return {
            "places": self.places,
            "extra_calls": self.extra_calls,
            "follow_up_calls": self.follow_up_calls,
            "combination_calls": self.combination_calls,
            "finish_floor": self.finish_floor,
            "remaining_calls": self.remaining_calls,
            "expected_phase7_input_tokens": self.expected_phase7_input_tokens,
            "refusals": list(self.refusals),
        }


def patent_check(
    check: FinishCheck,
    *,
    requests: int,
    sources_per_part: int,
    documents: int,
    follow_up: bool = False,
) -> PatentCheck:
    """Beside the extra comparisons the floor counts what a run may also spend and the
    finish check leaves out: the follow-up round's calls, since that round decides as if no
    patent were searched for, and the combinations' comparisons with papers."""
    places = min(MAX_PLACES, check.targets)
    extra = CALLS_PER_PLACE * places
    tokens = expected_phase7_input_tokens(
        check.targets, sources_per_part + 1, documents + check.parts
    )
    round_calls = CALL_MARGIN * MAX_MODEL_CALLS if follow_up else 0
    combinations = CALLS_PER_PLACE * sources_per_part * (check.targets - check.parts)
    floor = check.finish_floor + extra + round_calls + combinations
    refusals: list[str] = []
    if floor > check.remaining_calls:
        refusals.append("PATENT_COMPARISONS_ABOVE_CALLS_LEFT")
    if (
        check.assumed_input_tokens_per_call is not None
        and tokens > check.assumed_input_tokens_per_call
    ):
        refusals.append("PHASE7_REQUEST_WITH_PATENTS_ABOVE_ASSUMED_INPUT")
    if requests < check.parts + 1:  # the access token, then one search for every part
        refusals.append("PATENT_REQUESTS_BELOW_ONE_A_PART")
    return PatentCheck(
        places=places,
        extra_calls=extra,
        follow_up_calls=round_calls,
        combination_calls=combinations,
        finish_floor=floor,
        remaining_calls=check.remaining_calls,
        expected_phase7_input_tokens=tokens,
        refusals=tuple(refusals),
    )
