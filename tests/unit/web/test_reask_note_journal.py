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


class _Raising:
    name = "raising"

    async def generate_structured(self, **kwargs):
        raise RuntimeError("provider failed")


def _block(text, trusted):
    from novelty_harness.ports.models import ContextBlock

    return ContextBlock(
        label="system_instruction" if trusted else "x", text=text, trusted_instruction=trusted
    )


@pytest.mark.asyncio
async def test_a_raising_call_is_journaled_and_keeps_its_error(tmp_path):
    audited = _AuditedModelProvider(
        _Raising(), tmp_path / "model-results.jsonl", journal_notes=True
    )  # type: ignore[arg-type]
    context = [_block("Task.\nRecovery policy p: fixed note.", True), _block("model text", False)]
    with pytest.raises(RuntimeError, match="provider failed"):
        await audited.generate_structured(task="t", schema={}, context=context, config=None)  # type: ignore[arg-type]
    [row] = [json.loads(x) for x in (tmp_path / "reask-notes.jsonl").read_text().splitlines()]
    assert row["request_hash"] is None and row["note"] == "\nRecovery policy p: fixed note."


@pytest.mark.asyncio
async def test_a_broken_journal_never_fails_the_call_or_loses_the_result(tmp_path):
    (tmp_path / "elsewhere").write_text("")
    (tmp_path / "reask-notes.jsonl").symlink_to(tmp_path / "elsewhere")  # O_NOFOLLOW refuses it
    provider = await run(tmp_path, True)
    assert len(provider.requests) == 2
    assert len((tmp_path / "model-results.jsonl").read_text().splitlines()) == 2
    assert (tmp_path / "elsewhere").read_text() == ""


@pytest.mark.asyncio
async def test_the_request_hash_matches_model_results(tmp_path):
    await run(tmp_path, True)
    [row] = [json.loads(x) for x in (tmp_path / "reask-notes.jsonl").read_text().splitlines()]
    results = [json.loads(x) for x in (tmp_path / "model-results.jsonl").read_text().splitlines()]
    assert row["request_hash"] == results[1]["result"]["call"]["request_hash"]


@pytest.mark.parametrize(
    "marker",
    [
        "\nRecovery policy alpha-step-reask-v1: fixed.",
        "\nThe previous response failed strict validation. Return one exact schema "
        "object using only the same supplied packet references.\nRejected rule: R.",
        "\nRejected rule: R.\nYour previous answer was rejected only for the lists named.",
        "\nReturn a schema-valid proposal for the same task using only the unchanged "
        "authority context. Do not expand permissions or evidence. This is the single "
        "schema recovery invocation.",
    ],
)
def test_every_reask_family_is_recognised_and_untrusted_text_is_ignored(tmp_path, marker):
    audited = _AuditedModelProvider(None, tmp_path / "model-results.jsonl", journal_notes=True)  # type: ignore[arg-type]
    audited._journal_note(
        "t", [_block("Task." + marker, True), _block(marker + " model", False)], "h"
    )  # pyright: ignore[reportPrivateUsage]
    [row] = [json.loads(x) for x in (tmp_path / "reask-notes.jsonl").read_text().splitlines()]
    assert row["note"] == marker


def test_markers_are_the_live_recovery_constants():
    from novelty_harness.adjudication.prompts import RECOVERY_INSTRUCTION as P7
    from novelty_harness.adjudication.step_recovery import REJECTED_RULE_MARKER
    from novelty_harness.reporting.prompts import RECOVERY_INSTRUCTION as P8
    from novelty_harness.web.assessment import REASK_MARKERS

    assert REASK_MARKERS[1] is P7 and REASK_MARKERS[2] is P8
    assert REASK_MARKERS[3] is REJECTED_RULE_MARKER  # ADR-089 / ADR-087 patch retries
