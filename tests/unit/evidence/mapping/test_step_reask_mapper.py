"""ADR-056: one guarded fixed-note re-ask of map_evidence (reference profile only)."""

import pytest

from novelty_harness.evidence.mapping import mapper as module
from novelty_harness.evidence.mapping.mapper import EvidenceMapperV2, MappingValidationError
from novelty_harness.evidence.mapping.models import ComparisonDimension, DirectedRelationship
from novelty_harness.evidence.mapping.prompts import (
    MAPPER_INSTRUCTION,
    MAPPER_PROMPT_VERSION,
    MapperDimensionResult,
)
from novelty_harness.ports.retrieval_audit import BudgetExhausted
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase5 import make_source, make_version
from tests.fixtures.step_reask import SRC, QueuedLLM, blocks, instruction, raised_messages
from tests.unit.evidence.mapping.test_mapper import passage, proposal, proposition, statement

FLOW = "CONTROL_FLOW mappings require directed relationships"
FOREIGN = "Mapper cited passages that do not belong to the source/version"
EMPTY = "A mapping must address at least one dimension"
EDGE = DirectedRelationship(subject="sensor", relation="controls", object="relay")


def flow(with_edge=True, passage_id="pass_1", missing=()):
    return proposal(
        MapperDimensionResult(
            dimension=ComparisonDimension.CONTROL_FLOW,
            matching=(statement("flow matches", passage_id, EDGE if with_edge else None),),
            missing=missing,
        )
    )


async def run(*queued, reask_on=True, deny_after=None):
    provider = QueuedLLM(
        {"map_evidence": flow()}, {"map_evidence": list(queued)}, deny_after=deny_after
    )
    log = reask.StepReask() if reask_on else None
    mapping = await EvidenceMapperV2(SemanticRunner(provider), reask=log).map_source_to_mcu(
        proposition=proposition(),
        source=make_source("src_1"),
        version=make_version("src_1"),
        passages=(passage("The sensor controls the relay."),),
    )
    return mapping, provider, log


async def test_undirected_relationship_is_reasked_with_a_constant_message_note():
    mapping, provider, log = await run(flow(with_edge=False))
    assert len(provider.requests) == 2 and mapping.dimensions[0].matching[0].relationship
    category, note = module.MAP_NOTES[FLOW]
    text = instruction(provider.requests[1])
    assert instruction(provider.requests[0]) == MAPPER_INSTRUCTION
    assert text.startswith(MAPPER_INSTRUCTION) and note in text and FLOW not in text
    assert provider.requests[1][3].metadata["prompt_version"] == MAPPER_PROMPT_VERSION
    assert reask.STEP_REJECTED_LABEL in blocks(provider.requests[1])
    assert [(r.task, r.category, r.message, r.will_retry) for r in log.records] == [
        ("map_evidence", category, FLOW, True)
    ]


async def test_foreign_passage_message_is_constant_with_detail_out_of_band():
    provider = QueuedLLM({"map_evidence": flow(passage_id="pass_9")})
    with pytest.raises(MappingValidationError) as caught:
        await EvidenceMapperV2(SemanticRunner(provider)).map_source_to_mcu(
            proposition=proposition(),
            source=make_source("src_1"),
            version=make_version("src_1"),
            passages=(passage("The sensor controls the relay."),),
        )
    assert str(caught.value) == FOREIGN and caught.value.detail == "['pass_9']"
    _, provider, log = await run(flow(passage_id="pass_9"))
    assert [r.message for r in log.records] == [FOREIGN]


async def test_empty_first_proposal_may_add_dimensions():
    mapping, _, log = await run(proposal())
    assert len(mapping.dimensions) == 1 and [r.message for r in log.records] == [EMPTY]


@pytest.mark.parametrize(
    "retry",
    [
        proposal(),  # dimension dropped
        flow(missing=("a gap",)),  # count of missing statements changed
        proposal(
            MapperDimensionResult(
                dimension=ComparisonDimension.RELATIONSHIPS,
                matching=(statement("flow matches", "pass_1", EDGE),),
            )
        ),  # dimension changed
    ],
)
async def test_guard_rejects_a_dropped_or_changed_finding(retry):
    with pytest.raises(reask.StepVerdictChanged):
        await run(flow(with_edge=False), retry)


async def test_second_rejection_is_terminal():
    with pytest.raises(MappingValidationError):
        await run(flow(with_edge=False), flow(with_edge=False))


async def test_budget_denial_on_the_reask_is_terminal():
    with pytest.raises(BudgetExhausted):
        await run(flow(with_edge=False), deny_after=1)


async def test_legacy_profile_never_reasks_and_request_is_byte_identical():
    _, legacy, _ = await run(reask_on=False)
    _, reference, _ = await run()
    assert legacy.requests[0][2] == reference.requests[0][2]
    with pytest.raises(MappingValidationError):
        await run(flow(with_edge=False), reask_on=False)


def test_every_mapper_message_is_constant_and_classified_exactly_once():
    types = ("ValueError", "MappingValidationError")
    messages = raised_messages(
        SRC / "evidence" / "mapping" / "mapper.py",
        "build_mapping",
        "_passage_index",
        "_mapped_statement",
        types=types,
    ) | raised_messages(
        SRC / "evidence" / "mapping" / "prompts.py", "MapperDimensionResult", "MapperProposal"
    )
    assert "<dynamic>" not in messages
    resolved = {m for m in messages if not m.startswith("$")} | set(
        module.DIRECTED_MESSAGES.values()
    )
    assert {FLOW, FOREIGN, EMPTY} <= resolved
    assert resolved == set(module.MAP_NOTES) | module.MAP_TERMINAL
    assert not set(module.MAP_NOTES) & module.MAP_TERMINAL
    for message, (category, note) in module.MAP_NOTES.items():
        assert message not in note and category.startswith("MAP_")


# --- review B1: a validator-rejected first answer still has findings to keep ---


def duplicated_flow():
    data = flow()
    data["dimensions"].append(data["dimensions"][0])
    return data


async def test_changed_dimension_after_a_validator_rejection_is_caught():
    retry = proposal(
        MapperDimensionResult(
            dimension=ComparisonDimension.RELATIONSHIPS,
            matching=(statement("flow matches", "pass_1", EDGE),),
        )
    )
    with pytest.raises(reask.StepVerdictChanged):
        await run(duplicated_flow(), retry)


async def test_empty_dimension_may_be_omitted_after_its_validator_rejection():
    first = flow()
    first["dimensions"].append(
        {
            "contract_kind": "mapper-dimension-result-v1",
            "dimension": "MECHANISM",
            "matching": [],
            "missing": [],
            "conflicting": [],
        }
    )
    mapping, provider, _ = await run(first)
    assert len(provider.requests) == 2 and len(mapping.dimensions) == 1
