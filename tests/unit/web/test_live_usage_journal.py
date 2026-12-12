"""Per-call usage is durable as each call finishes, never at job end only."""

import json

from novelty_harness.providers.deepseek import DeepSeekObservation
from novelty_harness.web.assessment import LiveUsageJournal


def test_each_observation_is_appended_privately_and_immediately(tmp_path):
    path = tmp_path / "model-usage-live.jsonl"
    journal = LiveUsageJournal(path)
    journal(DeepSeekObservation("h1", "deepseek-v4-pro", 10, 20, "SUCCESS"))
    assert json.loads(path.read_text()) == {
        "request_hash": "h1",
        "actual_model": "deepseek-v4-pro",
        "input_tokens": 10,
        "output_tokens": 20,
        "outcome": "SUCCESS",
    }
    journal(DeepSeekObservation("h2", None, None, None, "DEEPSEEK_CALL_BUDGET"))
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [r["request_hash"] for r in rows] == ["h1", "h2"]
    assert path.stat().st_mode & 0o777 == 0o600


def test_journal_refuses_a_symlinked_path(tmp_path):
    target = tmp_path / "elsewhere"
    target.write_text("")
    link = tmp_path / "model-usage-live.jsonl"
    link.symlink_to(target)
    journal = LiveUsageJournal(link)
    try:
        journal(DeepSeekObservation("h", None, 1, 1, "SUCCESS"))
    except OSError:
        pass
    else:
        raise AssertionError("symlinked usage journal must be refused")
    assert target.read_text() == ""
