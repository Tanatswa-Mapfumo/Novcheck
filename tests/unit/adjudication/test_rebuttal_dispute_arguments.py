"""ADR-091: a rebuttal request shows both sides' argument IDs of the selected dispute, and
the adapter's validator checks argument_ids against them (a named retry, not a stop)."""

import json
from typing import Any

import pytest

from novelty_harness.adjudication.needs import ResearchGapRequest
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.roles import Dispute, RebuttalCase
from novelty_harness.adjudication.step_recovery import (
    JUDGE_KEEP,
    REBUTTAL_KEEP,
    REBUTTAL_LINKS_NOTE,
    named_step_note,
)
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


# --- review fixes (19 Dec, Mac): the link rule's retry note names the gap links too ---


def gapped_case(packet: AdjudicationCasePacket, argument_id: str) -> RebuttalCase:
    """The rebuttal case with one research gap linked to its argument ID."""
    case = rebuttal_case(packet)
    gap = ResearchGapRequest(
        **scope(packet, case.target_id),
        request_id="p7gap_rebuttal_step",
        requesting_stage="REBUTTAL",
        gap_type="COVERAGE",
        material_gate="B",
        reason="Coverage of the disputed element is incomplete",
        research_hypothesis="An adjacent source may hold the element",
        stop_condition="FIND_SOURCE",
        linked_argument_ids=(argument_id,),
        linked_comparison_ids=case.comparison_ids,
    )
    return case.model_copy(
        update={
            "argument_ids": (argument_id,),
            "research_gaps": (gap,),
            "research_gap_ids": (gap.request_id,),
        }
    )


def _metadata(compact: bool) -> dict[str, Any]:
    """The named-rule configuration; ``compact`` selects the live method set (rebuttal
    p7-rebuttal-v6, whose link-rule note names the gap links)."""
    from novelty_harness.adjudication.compact_display import (
        COMPACT_DISPLAY_VERSION,
        ROLE_PACKET_PROJECTION_KEY,
    )

    extra = {ROLE_PACKET_PROJECTION_KEY: COMPACT_DISPLAY_VERSION} if compact else {}
    return dict(NAMED) | extra


async def gapped_run(
    packet: AdjudicationCasePacket,
    queued: list[dict[str, Any]],
    log: reask.StepReask | None = None,
    *,
    compact: bool = False,
) -> tuple[RebuttalCase, RebuttalCase, QueuedLLM, reask.StepReask]:
    good = gapped_case(packet, rebuttal_case(packet).argument_ids[0])
    provider = QueuedLLM({"phase7_rebuttal": dumped(good)}, {"phase7_rebuttal": queued})
    log = reask.StepReask() if log is None else log
    adapter = RebuttalModelAdapter(
        SemanticRunner(provider, LLMCallConfig(metadata=_metadata(compact))), reask=log
    )
    result = await adapter.propose(
        packet, ("p7dispute_step",), valid_case(packet), disputes=(dispute(packet),)
    )
    return good, result, provider, log


async def test_the_link_rule_retry_names_argument_ids_and_gap_links(
    packet: AdjudicationCasePacket,
) -> None:
    """A guessed ID also sits in research_gaps[].linked_argument_ids; under the live
    method set (p7-rebuttal-v6) the note names both. Earlier methods keep their note."""
    wrong = dumped(gapped_case(packet, "prosecution-guessed-1"))
    _, _, older, _ = await gapped_run(packet, [wrong])
    assert "research_gaps[].linked_argument_ids" not in older.requests[1][2][0].text
    good, result, provider, log = await gapped_run(packet, [wrong], compact=True)
    assert result == good and len(provider.requests) == 2
    assert [r.message for r in log.records] == [
        "Rebuttal links differ from validated dispute arguments"
    ]
    retry = provider.requests[1][2][0].text
    assert (
        "Rejected rule: Rebuttal links differ from validated dispute arguments." in retry
        and "argument_ids and every research_gaps[].linked_argument_ids" in retry
        and "selected_dispute_arguments" in retry
    )
    assert "prosecution-guessed-1" not in retry


async def test_a_retry_correcting_only_argument_ids_still_ends_the_step(
    packet: AdjudicationCasePacket,
) -> None:
    """The note's wording changes; what is accepted does not: stale gap links fail."""
    wrong = dumped(gapped_case(packet, "prosecution-guessed-1"))
    half = wrong | {"argument_ids": list(rebuttal_case(packet).argument_ids)}
    log = reask.StepReask()
    with pytest.raises(Phase7ModelOutputError):
        await gapped_run(packet, [wrong, half], log)
    assert [(r.message, r.will_retry) for r in log.records] == [
        ("Rebuttal links differ from validated dispute arguments", True),
        ("Proposed research gap links absent role argument", False),
    ]


def test_only_the_rebuttal_link_rule_note_names_the_gap_links() -> None:
    from novelty_harness.adjudication.prompts import (
        REBUTTAL_PROMPT_VERSION_V5,
        REBUTTAL_PROMPT_VERSION_V6,
    )

    link = "Rebuttal links differ from validated dispute arguments"
    v6 = REBUTTAL_PROMPT_VERSION_V6
    assert REBUTTAL_LINKS_NOTE in named_step_note(REBUTTAL_KEEP, link, prompt_version=v6)
    assert REBUTTAL_LINKS_NOTE not in named_step_note(JUDGE_KEEP, link, prompt_version=v6)
    # Answers recorded under earlier methods keep the note they were sent (v4 stores).
    for older in (REBUTTAL_PROMPT_VERSION_V5, None):
        assert REBUTTAL_LINKS_NOTE not in named_step_note(REBUTTAL_KEEP, link, prompt_version=older)
    other = "Rebuttal links must be unique"
    assert named_step_note(REBUTTAL_KEEP, other, prompt_version=v6) == (
        "\nRejected rule: "
        + other
        + ". A retry may not add, remove or change any finding."
        + REBUTTAL_KEEP
    )
