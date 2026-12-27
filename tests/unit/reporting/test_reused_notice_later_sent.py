"""The "How this run was made" paragraph says no later step was needed when none was sent."""

import pytest

from novelty_harness.reporting.reused_first_pass_notice import (
    ReusedFirstPassNotice,
    statement_lines,
)

ASKED_SESSION = "every later step was asked afresh. [G]"
ASKED_FIRST = "every later step (rebuttals and judges) was asked afresh. [G]"
NONE_NEEDED = "no other model step was needed, so no model call was made in this run. [G]"


def _notice(scope: str, later_sent: int | None) -> ReusedFirstPassNotice:
    return ReusedFirstPassNotice(
        source="probe-01",
        source_started_at="2026-12-26T20:32:32+00:00",
        requests=(("01-phase7_batch_prosecution", "a" * 64),),
        answers=(("01-phase7_batch_prosecution", "b" * 64),),
        scope=scope,
        later_sent=later_sent,
    )


@pytest.mark.parametrize(
    ("scope", "asked"), [("session", ASKED_SESSION), ("first-passes", ASKED_FIRST)]
)
def test_unknown_count_keeps_the_earlier_bytes(scope: str, asked: str) -> None:
    default = ReusedFirstPassNotice(
        source="probe-01",
        source_started_at="2026-12-26T20:32:32+00:00",
        requests=(("01-phase7_batch_prosecution", "a" * 64),),
        answers=(("01-phase7_batch_prosecution", "b" * 64),),
        scope=scope,
    )
    assert statement_lines(default) == statement_lines(_notice(scope, None))
    assert statement_lines(default)[0].endswith("for them here; " + asked)


@pytest.mark.parametrize(
    ("scope", "asked"), [("session", ASKED_SESSION), ("first-passes", ASKED_FIRST)]
)
def test_later_calls_keep_asked_afresh(scope: str, asked: str) -> None:
    (line,) = statement_lines(_notice(scope, 3))
    assert line.endswith(asked)
    assert NONE_NEEDED not in line


@pytest.mark.parametrize("scope", ["session", "first-passes"])
def test_no_later_call_says_none_was_needed(scope: str) -> None:
    (line,) = statement_lines(_notice(scope, 0))
    assert line.endswith("for them here; " + NONE_NEEDED)
    assert "afresh" not in line
