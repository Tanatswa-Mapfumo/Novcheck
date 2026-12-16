"""ADR-065 proof on the run 11 offline replay (compact-role-display-v1 method set).

The same saved Phase 6 state and production batch path as
``test_run11_phase7_replay.py``, with the reference profile's new batch metadata
(``batch_packet_projection=compact-role-display-v1``), so the batches are the
p7-batch-*-v3 methods under p7-validators-v2. Run 11's saved answers are patched
only where each test says (their items restated as the v4 role versions). Only the
HTTP transport is recorded; no network, no credential, no paid call.
"""

import json
from collections.abc import Callable
from dataclasses import replace
from typing import Any

import pytest

from novelty_harness.adjudication import prompts
from novelty_harness.adjudication.reask_guard import PHASE7_NATIVE_CATEGORY
from novelty_harness.runtime.semantic.reask import STEP_VERDICT_CATEGORY, STEP_VERDICT_CHANGED
from tests.fixtures.phase7_method_registry import substituted
from tests.fixtures.run11_replay import (
    ATTEMPT_ONE,
    ATTEMPT_TWO,
    DEFENSE,
    RecordedAnswer,
    replay_run11,
    saved_answers,
)

COMPACT_METADATA: dict[str, Any] = {
    "batch_packet_projection": "compact-role-display-v1",
    "batch_recovery_note": "named-rule-v1",
}
T_8D2B = "mcu_ref_8d2b27c32a9bd578d48831e315c678c9"
T_COMB = "mcu_comb_bfa46c7a41019798eefd124d"
T_0279 = "mcu_ref_0279bc48f0f83840d4526e2a6b8b5cd3"
SRC_9CF7 = "src_9cf7eec7b455ba470ce6617c41a6ea6e8b1bef059ce91e71e1533c1f1cd9d0f8"
NONE_CHALLENGE = "A target without a packet comparison permits only an unresolved challenge"
UNCITED_DIRECT = "A direct challenge must cite exactly one packet comparison"
Item = dict[str, Any]


@pytest.fixture(autouse=True)
def _adr065_set_current():
    """Keep these proofs on the ADR-065 methods (v4 / batch-v3). The stated-rules
    versions now current in the compact set share their rule set; see
    tests/unit/adjudication/test_output_rules.py."""
    from tests.unit.adjudication.test_phase7_adr065_rules import ADR065_REGISTRY

    with substituted(ADR065_REGISTRY):
        yield


def _items(index: int) -> list[Item]:
    return json.loads(saved_answers()[index].raw_text)["items"]


def _answer(index: int, change: Callable[[Item], Item]) -> RecordedAnswer:
    """Saved answer ``index`` with each item changed by ``change`` (recorded request
    identities kept: they describe run 11's request, which this replay does not repeat)."""
    items = [change(dict(item)) for item in _items(index)]
    return replace(
        saved_answers()[index],
        raw_text=json.dumps({"items": items}, ensure_ascii=False, separators=(",", ":")),
    )


def _v4(item: Item, role: str) -> Item:
    return item | {"prompt_version": f"p7-{role}-v4"}


def _from(index: int, target: str) -> Item:
    return next(item for item in _items(index) if item["target_id"] == target)


def _defense_v4() -> RecordedAnswer:
    """Run 11's defense restated as v4: points on comparisons=NONE targets UNRESOLVED."""

    def change(item: Item) -> Item:
        if item["target_id"] in (T_8D2B, T_COMB):
            item["points"] = [point | {"disposition": "UNRESOLVED"} for point in item["points"]]
        return _v4(item, "defender")

    return _answer(DEFENSE, change)


def _instruction(body: bytes) -> str:
    return json.loads(body)["messages"][0]["content"]


def _payload(body: bytes) -> str:
    return "".join(message["content"] for message in json.loads(body)["messages"])


@pytest.mark.asyncio
async def test_8d2b_direct_citing_src_9cf7_is_refused_and_the_retry_is_guarded(tmp_path):
    # Attempt 1 as run 11 answered it, except the combination target already UNRESOLVED
    # (attempt 2's item), so the only ADR-065 breach is 8d2b's DIRECT citing src_9cf7.
    def first(item: Item) -> Item:
        if item["target_id"] == T_COMB:
            item = _from(ATTEMPT_TWO, T_COMB)
        return _v4(item, "prosecutor")

    attempt_one = _answer(ATTEMPT_ONE, first)
    challenge = _from(ATTEMPT_ONE, T_8D2B)["challenges"][0]
    assert (challenge["effect"], challenge["source_ids"]) == ("DIRECT_CHALLENGE", [SRC_9CF7])

    # Attempt 2 repairs only 8d2b, to attempt 2's UNRESOLVED challenge.
    def second(item: Item) -> Item:
        if item["target_id"] == T_8D2B:
            return _v4(_from(ATTEMPT_TWO, T_8D2B), "prosecutor")
        return item

    attempt_two = replace(
        attempt_one,
        raw_text=json.dumps(
            {"items": [second(i) for i in json.loads(attempt_one.raw_text)["items"]]},
            ensure_ascii=False,
            separators=(",", ":"),
        ),
    )
    replay = await replay_run11(
        tmp_path, answers=[attempt_one, _defense_v4(), attempt_two], metadata=COMPACT_METADATA
    )

    # The request carries the compact display, the rule text and the v3 batch method.
    body = replay.exchanges[ATTEMPT_ONE].body
    assert prompts.ADR065_RULE_TEXT in _instruction(body)
    assert "Set prompt_version to p7-prosecutor-v4" in _instruction(body)
    assert "TARGET INDEX" in _payload(body)
    assert f"- {T_8D2B} " in _payload(body)
    assert "comparisons=NONE" in _payload(body)
    # The JSON dumps of the other projections carry this key; the display does not.
    assert '"gate_d_external_fact_bases"' not in _payload(body)
    assert "GATE D EXTERNAL FACT BASES" in _payload(body)
    assert json.loads(body)["messages"][0]["content"].count(prompts.ADR065_RULE_TEXT) == 1
    print(
        f"compact v3 prosecution request: {len(body)} bytes, "
        f"{len(_payload(body))} chars of message text"
    )

    # Attempt 1 is refused by the ADR-065 rule, which attempt 2 names.
    assert replay.native_rejection(ATTEMPT_ONE, "p7-batch-prosecution-v3") == NONE_CHALLENGE
    assert replay.recoveries[0]["category"] == PHASE7_NATIVE_CATEGORY
    assert replay.recoveries[0]["message"] == NONE_CHALLENGE
    assert replay.exchanges[ATTEMPT_TWO].recovery_rule == NONE_CHALLENGE
    assert "Rejected rule: " + NONE_CHALLENGE in _instruction(replay.exchanges[ATTEMPT_TWO].body)

    # The repair changes 8d2b's verdict facts (DIRECT -> UNRESOLVED), so the unchanged
    # ADR-056 guard refuses it: an ADR-065 breach is not repairable by the retry.
    difference = replay.guard_difference()
    assert difference is not None and difference.target_id == T_8D2B
    assert replay.recoveries[-1]["category"] == STEP_VERDICT_CATEGORY
    assert replay.recoveries[-1]["message"] == STEP_VERDICT_CHANGED
    assert replay.stop is not None
    assert replay.outcome_status(DEFENSE) == "ACCEPTED"


@pytest.mark.asyncio
async def test_an_uncited_direct_is_refused(tmp_path):
    # Attempt 2's accepted shape, but 0279's DIRECT challenge stripped of every citation.
    def change(item: Item) -> Item:
        if item["target_id"] == T_0279:
            empty = dict.fromkeys(
                (
                    "comparison_ids",
                    "graph_relation_ids",
                    "source_ids",
                    "source_version_ids",
                    "passage_ids",
                ),
                [],
            )
            item["challenges"] = [row | empty for row in item["challenges"]]
            assert {row["effect"] for row in item["challenges"]} == {"DIRECT_CHALLENGE"}
        return _v4(item, "prosecutor")

    uncited = _answer(ATTEMPT_TWO, change)
    replay = await replay_run11(
        tmp_path, answers=[uncited, _defense_v4(), uncited], metadata=COMPACT_METADATA
    )
    assert replay.native_rejection(ATTEMPT_ONE, "p7-batch-prosecution-v3") == UNCITED_DIRECT
    assert replay.recoveries[0]["message"] == UNCITED_DIRECT
    assert replay.exchanges[ATTEMPT_TWO].recovery_rule == UNCITED_DIRECT
    assert replay.outcome_status(ATTEMPT_ONE) == "REJECTED"
    assert replay.outcome_status(ATTEMPT_TWO) == "REJECTED"
    assert replay.stop is not None


@pytest.mark.asyncio
async def test_unresolved_with_research_gaps_is_accepted(tmp_path):
    # Attempt 2 (UNRESOLVED for both comparison-free targets) and the defense, as v4.
    prosecution = _answer(ATTEMPT_TWO, lambda item: _v4(item, "prosecutor"))
    replay = await replay_run11(
        tmp_path, answers=[prosecution, _defense_v4()], metadata=COMPACT_METADATA
    )
    assert replay.stop is None, replay.stop
    assert [e.task for e in replay.exchanges] == [
        "phase7_batch_prosecution",
        "phase7_batch_defense",
    ]
    assert replay.outcome_status(0) == "ACCEPTED"
    assert replay.outcome_status(1) == "ACCEPTED"
    assert replay.recoveries == []
    assert replay.native_rejection(0, "p7-batch-prosecution-v3") is None
    assert replay.native_rejection(1, "p7-batch-defense-v3") is None
    gaps = [item for item in _items(DEFENSE) if item["target_id"] in (T_8D2B, T_COMB)]
    assert all(item["research_gaps"] for item in gaps)
