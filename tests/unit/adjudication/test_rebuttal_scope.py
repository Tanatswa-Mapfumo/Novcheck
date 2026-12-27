"""Rebuttal v7: the request names the rebuttal's own role and target."""

import json

from novelty_harness.adjudication.method_registry import PHASE7_METHODS
from novelty_harness.adjudication.prompts import (
    REBUTTAL_INSTRUCTION_V6,
    REBUTTAL_INSTRUCTION_V7,
    REBUTTAL_SCOPE_SENTENCE,
)
from novelty_harness.adjudication.step_recovery import (
    REBUTTAL_KEEP,
    REBUTTAL_LINKS_NOTE,
    REBUTTAL_LINKS_RULE,
    named_step_note,
)
from novelty_harness.application.phase7_model_adapter import rebuttal_scope_block
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.unit.adjudication.test_roles import build_packet


def test_v7_is_v6_plus_the_scope_sentence_and_both_verify() -> None:
    assert REBUTTAL_INSTRUCTION_V7 == REBUTTAL_INSTRUCTION_V6 + REBUTTAL_SCOPE_SENTENCE
    for version in ("p7-rebuttal-v6", "p7-rebuttal-v7"):
        method = PHASE7_METHODS.lookup("REBUTTAL", version)
        assert method is not None and method.instruction_hash == canonical_hash(method.instruction)


def test_the_links_note_is_sent_for_v6_and_v7_only() -> None:
    for version, sent in (
        ("p7-rebuttal-v5", False),
        ("p7-rebuttal-v6", True),
        ("p7-rebuttal-v7", True),
    ):
        note = named_step_note(REBUTTAL_KEEP, REBUTTAL_LINKS_RULE, prompt_version=version)
        assert (REBUTTAL_LINKS_NOTE in note) is sent


def test_the_scope_block_names_the_answering_side_and_its_target(tmp_path) -> None:
    from novelty_harness.adjudication.roles import DefenseCase, ProsecutionCase

    packet = build_packet(tmp_path)
    target = str(packet.target_profiles[0].target_id)

    prosecution = ProsecutionCase.model_construct(target_id=target)
    defense = DefenseCase.model_construct(target_id=target)
    assert json.loads(rebuttal_scope_block(prosecution).text) == {
        "role": "DEFENDER",
        "target_id": target,
    }
    assert json.loads(rebuttal_scope_block(defense).text) == {
        "role": "PROSECUTOR",
        "target_id": target,
    }
