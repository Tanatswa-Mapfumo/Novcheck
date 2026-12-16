"""The reference profile journals the full re-ask note of every retry request.

Run 13 recovered from one named re-ask, but only its category was saved. The note is
application-authored by design; the rejected proposal is never journaled.
"""

import json

import pytest

from novelty_harness.mcu.alignment import align_decompositions
from novelty_harness.web.assessment import (  # pyright: ignore[reportPrivateUsage]
    REASK_NOTE_CAP,
    _AuditedModelProvider,
)
from novelty_harness.web.semantic import AlphaSemanticRunner
from tests.unit.mcu.test_alignment_prompt_v2 import EQUIVALENT_PAIR, decompositions, live_answer
from tests.unit.web.test_semantic_recovery import SequentialProvider


def answers():
    bad = live_answer()
    good = live_answer()
    good["mappings"] = [
        m for m in good["mappings"] if (m["left_mcu_id"], m["right_mcu_id"]) != EQUIVALENT_PAIR
    ]
    return bad, good


async def run(tmp_path, journal):
    tmp_path.mkdir(parents=True, exist_ok=True)
    provider = SequentialProvider(list(answers()))
    audited = _AuditedModelProvider(
        provider, tmp_path / "model-results.jsonl", journal_notes=journal
    )  # type: ignore[arg-type]
    runner = AlphaSemanticRunner(audited, recovery_dir=tmp_path, step_guards=True)
    await align_decompositions(*decompositions(), runner=runner)
    return provider


@pytest.mark.asyncio
async def test_the_retry_note_is_journaled_whole_and_holds_no_model_text(tmp_path):
    provider = await run(tmp_path, True)
    rows = [json.loads(x) for x in (tmp_path / "reask-notes.jsonl").read_text().splitlines()]
    assert len(rows) == 1 and len(provider.requests) == 2
    [row] = rows
    retry = "\n".join(b.text for b in provider.requests[1]["context"] if b.trusted_instruction)
    assert row["note"] and retry.endswith(row["note"])
    assert row["note"].startswith("\nRecovery policy ") and not row["truncated"]
    assert row["note_characters"] == len(row["note"]) <= REASK_NOTE_CAP
    assert row["task"] == "align_mcus" and row["request_hash"]
    bad, _ = answers()
    for mapping in bad["mappings"]:
        for pair in mapping["feature_pairs"]:
            assert pair["left_feature_id"] not in row["note"]


@pytest.mark.asyncio
async def test_journal_changes_no_request_or_result_bytes(tmp_path):
    on = await run(tmp_path / "on", True)
    off = await run(tmp_path / "off", False)
    assert repr(on.requests) == repr(off.requests)
    assert not (tmp_path / "off" / "reask-notes.jsonl").exists()
    results = [(tmp_path / d / "model-results.jsonl").read_text() for d in ("on", "off")]
    assert results[0] == results[1]
