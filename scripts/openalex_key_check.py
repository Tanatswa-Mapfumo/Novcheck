"""ADR-157: does OpenAlex take the key? One free request, before a run relies on it.

    python scripts/openalex_key_check.py KEY_FILE

Asks OpenAlex for the limits of the key. It prints the status and the numbers of the answer
(the daily allowance among them), never its text and never the key. Exit 0: not refused. That the
key counts shows in the daily allowance: 1 dollar with a free key, 0.10 without one.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from novelty_harness.web.openalex_key import BadKeyFile, read_openalex_key  # noqa: E402

LIMITS = "https://api.openalex.org/rate-limit"


def numbers(data: Any, name: str = "", depth: int = 3) -> dict[str, float]:
    """The numbers of the answer by name; a name that is no plain word is left out."""
    if isinstance(data, int | float) and not isinstance(data, bool):
        return {name: data} if name else {}
    found: dict[str, float] = {}
    if isinstance(data, dict) and depth:
        for key, value in data.items():
            if re.fullmatch(r"[a-z_]{1,40}", key):
                found |= numbers(value, f"{name}.{key}" if name else key, depth - 1)
    return found


def check(path: Path, client: httpx.Client) -> tuple[bool, str]:
    key = read_openalex_key(path)
    if key is None:
        return False, "there is no key file there"
    try:
        answer = client.get(LIMITS, headers={"Authorization": f"Bearer {key.resolve()}"})
        found = numbers(answer.json()) if answer.status_code == 200 else {}
    except (httpx.HTTPError, ValueError, RecursionError) as error:
        return False, f"no readable answer ({type(error).__name__})"
    lines = [f"status {answer.status_code}", *(f"{k}: {v}" for k, v in found.items())]
    lines = [line for line in lines if key.resolve() not in line]
    return answer.status_code == 200 and bool(found), "\n".join(lines)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    try:
        with httpx.Client(timeout=30, follow_redirects=False) as client:
            accepted, said = check(Path(argv[0]), client)
    except BadKeyFile as error:
        accepted, said = False, str(error)
    print(said + ("\nnot refused" if accepted else "\nREFUSED or no answer"))
    return 0 if accepted else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
