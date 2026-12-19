"""ADR-091: a rebuttal request shows both sides' argument IDs of the selected dispute, and
the adapter's validator checks argument_ids against them (a named retry, not a stop)."""

import json

import pytest

from novelty_harness.adjudication.roles import Dispute
from novelty_harness.application.phase7_model_adapter import (
    Phase7ModelOutputError,
    RebuttalModelAdapter,
)
from novelty_harness.ports.models import LLMCallConfig
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.step_reask import QueuedLLM
from tests.unit.adjudication.test_roles import build_packet, valid_case
from tests.unit.adjudication.test_step_reask_phase7 import dumped, rebuttal_case, scope

NAMED = {"phase7_step_recovery_note": "named-rule-v1"}


@pytest.fixture(scope="module")
def packet(tmp_path_factory):
    return build_packet(tmp_path_factory.mktemp("phase7-rebuttal-dispute-args"))


def dispute(packet):
    case = rebuttal_case(packet)
    return Dispute(
        **scope(packet, case.target_id),
        dispute_id="p7dispute_step",
        argument_ids=(case.argument_ids[0], "p7arg_defense_position"),
        disputed_effect="UNRESOLVED_CHALLENGE",
        resolution_space_unbounded=True,
    )


async def run(packet, queued, *, disputes=True, metadata=NAMED):
    provider = QueuedLLM(
        {"phase7_rebuttal": dumped(rebuttal_case(packet))}, {"phase7_rebuttal": queued}
    )
    log = reask.StepReask()
    adapter = RebuttalModelAdapter(
        SemanticRunner(provider, LLMCallConfig(metadata=dict(metadata))), reask=log
    )
    kwargs = {"disputes": (dispute(packet),)} if disputes else {}
    result = await adapter.propose(packet, ("p7dispute_step",), valid_case(packet), **kwargs)
    return result, provider, log


async def test_the_request_shows_both_sides_argument_ids(packet):
    _, provider, _ = await run(packet, [])
    blocks = {b.label: b for b in provider.requests[0][2]}
    shown = json.loads(blocks["selected_dispute_arguments"].text)
    assert shown == [
        {"dispute_id": "p7dispute_step", "argument_ids": list(dispute(packet).argument_ids)}
    ]
    assert not blocks["selected_dispute_arguments"].trusted_instruction
    labels = [b.label for b in provider.requests[0][2]]
    assert labels.index("selected_disputes") + 1 == labels.index("selected_dispute_arguments")


async def test_without_disputes_the_request_bytes_are_unchanged(packet):
    _, provider, _ = await run(packet, [], disputes=False)
    assert "selected_dispute_arguments" not in [b.label for b in provider.requests[0][2]]


async def test_a_wrong_own_argument_id_is_a_named_retry(packet):
    """Run 15 continuation B (19 Dec): each role guessed its own argument ID."""
    wrong = dumped(rebuttal_case(packet)) | {"argument_ids": ["prosecution-guessed-1"]}
    result, provider, log = await run(packet, [wrong])
    assert result == rebuttal_case(packet) and len(provider.requests) == 2
    assert [(r.message, r.will_retry) for r in log.records] == [
        ("Rebuttal links differ from validated dispute arguments", True)
    ]
    retry = provider.requests[1][2][0].text
    assert "Rejected rule: Rebuttal links differ from validated dispute arguments." in retry
    assert "prosecution-guessed-1" not in retry


async def test_a_repeated_wrong_link_still_ends_the_step(packet):
    wrong = dumped(rebuttal_case(packet)) | {"argument_ids": ["prosecution-guessed-1"]}
    with pytest.raises(Phase7ModelOutputError):
        await run(packet, [wrong, wrong])


async def test_disputes_must_be_the_selected_ones(packet):
    adapter = RebuttalModelAdapter(SemanticRunner(QueuedLLM({}), LLMCallConfig()))
    with pytest.raises(ValueError, match="differ from the selected dispute IDs"):
        await adapter.propose(
            packet, ("p7dispute_other",), valid_case(packet), disputes=(dispute(packet),)
        )


async def test_an_unselected_dispute_id_is_a_named_retry(packet):
    wrong = dumped(rebuttal_case(packet)) | {"dispute_ids": ["p7dispute_other"]}
    result, _, log = await run(packet, [wrong])
    assert result == rebuttal_case(packet)
    assert [r.message for r in log.records] == [
        "Rebuttal links differ from validated dispute arguments"
    ]


async def test_the_other_sides_argument_id_is_accepted(packet):
    answer = dumped(rebuttal_case(packet)) | {"argument_ids": ["p7arg_defense_position"]}
    result, provider, log = await run(packet, [answer])
    assert list(result.argument_ids) == ["p7arg_defense_position"]
    assert len(provider.requests) == 1 and not log.records


async def test_an_argument_of_an_unnamed_selected_dispute_is_a_named_retry(packet):
    """The store's rule: each argument ID belongs to one of the disputes the rebuttal names."""
    case = rebuttal_case(packet)
    other = Dispute(
        **scope(packet, case.target_id),
        dispute_id="p7dispute_second",
        argument_ids=("p7arg_second_only", "p7arg_defense_position"),
        disputed_effect="UNRESOLVED_CHALLENGE",
        resolution_space_unbounded=True,
    )
    wrong = dumped(case) | {"argument_ids": ["p7arg_second_only"]}
    provider = QueuedLLM({"phase7_rebuttal": dumped(case)}, {"phase7_rebuttal": [wrong]})
    log = reask.StepReask()
    adapter = RebuttalModelAdapter(
        SemanticRunner(provider, LLMCallConfig(metadata=dict(NAMED))), reask=log
    )
    await adapter.propose(
        packet,
        ("p7dispute_step", "p7dispute_second"),
        valid_case(packet),
        disputes=(dispute(packet), other),
    )
    assert [r.message for r in log.records] == [
        "Rebuttal links differ from validated dispute arguments"
    ]
