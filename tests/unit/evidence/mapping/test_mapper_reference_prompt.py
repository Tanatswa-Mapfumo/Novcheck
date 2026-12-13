"""evidence-mapper-v2: the reference-profile mapper prompt states its enforced rules.

The v1 prompt (legacy default, byte-identical) never states four rules the code
enforces, and its "omit it rather than guessing" invites the empty proposal that
``build_mapping`` rejects. v2 states them; v1 requests and records are unchanged.
"""

import pytest

from novelty_harness.evidence.mapping import mapper as module
from novelty_harness.evidence.mapping.mapper import EvidenceMapperV2
from novelty_harness.evidence.mapping.prompts import (
    MAPPER_INSTRUCTION,
    MAPPER_PROMPT_VERSION,
    MAPPER_REFERENCE_INSTRUCTION,
    MAPPER_REFERENCE_PROMPT_VERSION,
    MapperProposal,
    MapperProposalV2,
)
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase5 import make_source, make_version
from tests.fixtures.step_reask import QueuedLLM, instruction
from tests.unit.evidence.mapping.test_step_reask_mapper import EMPTY, flow


def v2(answer: dict[str, object]) -> dict[str, object]:
    return answer | {"prompt_version": MAPPER_REFERENCE_PROMPT_VERSION}


async def run(answer, *queued, version=MAPPER_REFERENCE_PROMPT_VERSION, log=None):
    from tests.unit.evidence.mapping.test_mapper import passage, proposition

    provider = QueuedLLM({"map_evidence": answer}, {"map_evidence": list(queued)})
    mapping = await EvidenceMapperV2(
        SemanticRunner(provider), reask=log, prompt_version=version
    ).map_source_to_mcu(
        proposition=proposition(),
        source=make_source("src_1"),
        version=make_version("src_1"),
        passages=(passage("The sensor controls the relay."),),
    )
    return mapping, provider


async def test_reference_prompt_v2_is_sent_and_recorded():
    mapping, provider = await run(v2(flow()), log=reask.StepReask())
    text = instruction(provider.requests[0])
    assert text == MAPPER_REFERENCE_INSTRUCTION and text.startswith(MAPPER_INSTRUCTION)
    assert provider.requests[0][1] == MapperProposalV2.model_json_schema()
    assert provider.requests[0][3].metadata["prompt_version"] == MAPPER_REFERENCE_PROMPT_VERSION
    assert mapping.mapper_prompt_version == MAPPER_REFERENCE_PROMPT_VERSION


def test_reference_prompt_v2_states_every_enforced_rule():
    text = " ".join(MAPPER_REFERENCE_INSTRUCTION.split())
    # build_mapping: "A mapping must address at least one dimension"
    assert "at least one dimension" in text and "never return an empty dimensions" in text
    # MapperProposal: "A proposal may state each dimension at most once"
    assert "each dimension at most once" in text
    # MapperDimensionResult: "A proposed dimension must state a match, gap or conflict"
    assert "at least one matching, missing or conflicting entry" in text
    # build_mapping: "<DIM> mappings require directed relationships"
    assert "RELATIONSHIPS and CONTROL_FLOW" in text and "subject, relation and object" in text
    # build_mapping: "Mapper cited passages that do not belong to the source/version"
    assert "passage_id values present in the passages block" in text
    # MapperStatement.passage_ids min_length=1
    assert "cites at least one passage_id" in text
    assert "prompt_version to " + MAPPER_REFERENCE_PROMPT_VERSION in text


async def test_v1_answer_under_the_v2_prompt_is_a_schema_rejection():
    log = reask.StepReask()
    with pytest.raises(Exception, match="invalid structured semantic output"):
        await run(flow(), log=log)
    assert [r.category for r in log.records] == [reask.SCHEMA_CATEGORY] * 2


async def test_v2_empty_first_proposal_keeps_its_fixed_note_reask():
    from tests.unit.evidence.mapping.test_mapper import proposal

    log = reask.StepReask()
    mapping, provider = await run(v2(flow()), v2(proposal()), log=log)
    assert len(provider.requests) == 2 and [r.message for r in log.records] == [EMPTY]
    assert instruction(provider.requests[1]).startswith(MAPPER_REFERENCE_INSTRUCTION)
    assert module.MAP_NOTES[EMPTY][1] in instruction(provider.requests[1])
    assert mapping.mapper_prompt_version == MAPPER_REFERENCE_PROMPT_VERSION


async def test_legacy_default_mapper_request_and_record_are_unchanged():
    mapping, provider = await run(flow(), version=MAPPER_PROMPT_VERSION)
    assert instruction(provider.requests[0]) == MAPPER_INSTRUCTION
    assert provider.requests[0][1] == MapperProposal.model_json_schema()
    assert provider.requests[0][3].metadata["prompt_version"] == MAPPER_PROMPT_VERSION
    assert mapping.mapper_prompt_version == MAPPER_PROMPT_VERSION
    assert EvidenceMapperV2(SemanticRunner(QueuedLLM({}))).prompt_version == MAPPER_PROMPT_VERSION


def test_unsupported_mapper_prompt_version_is_refused():
    with pytest.raises(ValueError, match="unsupported mapper prompt version"):
        EvidenceMapperV2(SemanticRunner(QueuedLLM({})), prompt_version="evidence-mapper-v9")


def test_phase6_components_carry_the_mapper_version_to_the_pipeline():
    from novelty_harness.application.evidence_phase6 import Phase6EvidenceComponents
    from novelty_harness.evidence.phase6_pipeline import EvidenceVerificationPipeline

    runner = SemanticRunner(QueuedLLM({}))
    assert Phase6EvidenceComponents(runner).mapper_prompt_version == MAPPER_PROMPT_VERSION
    components = Phase6EvidenceComponents(
        runner, mapper_prompt_version=MAPPER_REFERENCE_PROMPT_VERSION
    )
    assert components.mapper_prompt_version == MAPPER_REFERENCE_PROMPT_VERSION
    pipeline = EvidenceVerificationPipeline(
        runner, mapper_prompt_version=MAPPER_REFERENCE_PROMPT_VERSION
    )
    assert pipeline.mapper.prompt_version == MAPPER_REFERENCE_PROMPT_VERSION
    assert EvidenceVerificationPipeline(runner).mapper.prompt_version == MAPPER_PROMPT_VERSION
