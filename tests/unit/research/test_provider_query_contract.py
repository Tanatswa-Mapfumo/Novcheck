"""ADR-061: the planner and slice reviser know and obey the provider query contract.

Reference profile only. The contract is derived from the wired provider compilers
(OpenAlex works search, Crossref bibliographic search): plain keyword text, no
Boolean/proximity operators, no filters; the system applies the date cutoff. A
planned or revised intent that breaks it is re-asked once inside ADR-055's two calls
(``RESEARCH_PROVIDER_SYNTAX``). A revised slice whose last answer still breaks it keeps
the slice under review (the contract wins over an open critic issue). Without the
contract (every other path) requests and behaviour are byte-identical.
"""

import hashlib
import json
from datetime import date

import pytest

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.providers.crossref import CrossrefCompiler
from novelty_harness.providers.errors import ProviderError
from novelty_harness.providers.openalex import OpenAlexCompiler
from novelty_harness.providers.semantic_scholar import SemanticScholarCompiler
from novelty_harness.research import plan_reask, prompts
from novelty_harness.research.models import SearchIntent, SearchPlanIssue
from novelty_harness.research.planning import SearchStrategist
from novelty_harness.research.provider_queries import (
    PROVIDER_QUERY_CONTRACT,
    ProviderQueryContract,
)
from novelty_harness.research.revision import SearchPlanReviser, changed_mcus
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.phase2 import RecordedLLM
from tests.unit.research.test_per_mcu_planning import applicability, blocks, review_for
from tests.unit.research.test_plan_reask import drop_relation, instruction
from tests.unit.research.test_searchable_scope import SCHOLARLY, SearchablePlanner

CONTRACT_MESSAGE = "query text or filters break the provider query contract"
SYNTAX = "RESEARCH_PROVIDER_SYNTAX"
SYNTAX_KEPT = "RESEARCH_PROVIDER_SYNTAX_KEPT"
BOOLEAN = "(timer OR fixed AND timer)"
AS_OF = date(2026, 9, 26)
CONSTRAINT = "indoor use only"


def intent(text, filters=None):
    return SearchIntent(
        query_id="qry_1",
        mcu_id="mcu_control",
        evidence_family=EvidenceFamily.SCHOLARLY,
        query_family="DIRECT_CANONICAL",
        text=text,
        rationale="r",
        concepts=("timer",),
        filters=filters or {},
    )


CORPUS = [
    ("fixed timer thermostat relay", None),
    ('"fixed timer" thermostat relay', None),
    ("timer or thermostat relay", None),  # lowercase: ordinary words to every compiler
    ("(fixed timer) thermostat", None),
    ("ANDROID ORACLE NOTE NEARBY", None),
    (BOOLEAN, None),
    ("timer AND relay", None),
    ("relay NOT timer", None),
    ("timer NEAR/3 relay", None),
    ('"timer relay"~5', None),
    ('"timer relay" ~ 5', None),
    ("timer relay", {"language": "en"}),
    ("timer relay", {"from_publication_date": "2000-01-01"}),
    # Review finding B: a logic NOT gate is refused like any capital NOT.
    ("NOT gate timer circuit", None),
    ("CMOS NOT-gate oscillator", None),
    ("not gate timer circuit", None),
    # Unicode quotes are not the ASCII quote of the proximity form.
    ("\u201cfixed timer\u201d thermostat", None),
    ("\u201ctimer relay\u201d~5", None),
    ("\u201etimer relay\u201c ~ 5", None),
    # Mixed case is an ordinary word to every compiler.
    ("timer Or relay", None),
    ("timer And relay Not switch", None),
    ("timer Near/3 relay", None),
    ("timer near/3 relay", None),
]


# --- 1. one source of truth, derived from the compilers ---


@pytest.mark.parametrize(("text", "filters"), CORPUS)
def test_contract_refuses_exactly_what_a_wired_compiler_refuses(text, filters):
    query = intent(text, filters)
    refused = False
    for compiler in (OpenAlexCompiler(), CrossrefCompiler()):
        try:
            compiled = compiler.compile(query, as_of=AS_OF)
        except ProviderError:
            refused = True
        else:
            # Text (quotes included) is passed through unchanged; the cutoff is added.
            assert text in compiled.params.values()
            assert AS_OF.isoformat() in str(compiled.params["filter"])
    assert (PROVIDER_QUERY_CONTRACT.violation(query) is not None) == refused


@pytest.mark.parametrize(("text", "filters"), CORPUS)
def test_contract_is_at_least_as_strict_as_semantic_scholar(text, filters):
    query = intent(text, filters)
    try:
        SemanticScholarCompiler().compile(query, as_of=AS_OF)
    except ProviderError:
        assert PROVIDER_QUERY_CONTRACT.violation(query) is not None


def test_contract_statement_states_the_rules_plainly():
    contract = PROVIDER_QUERY_CONTRACT
    assert isinstance(contract, ProviderQueryContract)
    assert contract.version == "provider-query-contract-v1"
    text = contract.statement
    for needle in ("plain keyword", "AND, OR", "NEAR", "~", "filters", "cutoff", "quote"):
        assert needle in text, needle


def test_crossref_uses_the_shared_operator_pattern():
    from novelty_harness.providers import crossref
    from novelty_harness.research import provider_queries

    assert crossref.BOOLEAN_OR_PROXIMITY is provider_queries.BOOLEAN_OR_PROXIMITY


# --- 2. versioned prompts ---


def test_v3_prompts_state_the_contract_and_earlier_prompts_are_unchanged():
    assert prompts.STRATEGIST_BATCH_V3_VERSION == "search-strategist-mcu-batch-v3"
    assert prompts.REVISER_SLICE_V3_VERSION == "search-reviser-mcu-slice-v3"
    assert prompts.STRATEGIST_BATCH_V3.startswith(prompts.STRATEGIST_BATCH_V2)
    assert prompts.REVISER_SLICE_V3.startswith(prompts.REVISER_SLICE_V2)
    for text in (prompts.STRATEGIST_BATCH_V3, prompts.REVISER_SLICE_V3):
        assert PROVIDER_QUERY_CONTRACT.statement in text
    pinned = {
        "STRATEGIST": "0f5f7f27ca6e2b1c8f914ac7034d5c9e9a5af1a2c54140ab91bff4e546534e7e",
        "STRATEGIST_BATCH": "b786eca032ba54a3a88cfcdae681ea802e344d7e2aeb31e3e4319736480cc5d7",
        "STRATEGIST_BATCH_V2": "618bd24f2fa5e6dcb5128218bf76626896a63369a5d9abbe7ff46fa939760544",
        "REVISER": "01031f48d482fd6e346daa6ad6f2df5082d8335b4bc7428be329ecf64bb2b789",
        "REVISER_SLICE": "3d24c571e8d1615b4598678316f33186b002eb1db040bf80d1b9a41701c1a324",
        "REVISER_SLICE_V2": "05e91e89caa70b4cc9b76925b8b3a1ec57c8602c172455afa94987386aaa2c63",
    }
    for name, digest in pinned.items():
        assert hashlib.sha256(getattr(prompts, name).encode()).hexdigest() == digest, name


def test_existing_notes_and_must_act_note_are_unchanged():
    notes = {k: v for k, v in plan_reask.PLAN_CHECK_NOTES.items() if k != CONTRACT_MESSAGE}
    digest = hashlib.sha256(json.dumps(notes, sort_keys=True).encode()).hexdigest()
    assert digest == "973c9e689fa31eb08f27afd5aaa34adf05e7a87d5b6a6d0dfc05920ba1ecfa50"
    note = plan_reask.unaddressed_note(list(plan_reask.UNADDRESSED_CATEGORY_NOTES))
    assert hashlib.sha256(note.encode()).hexdigest() == (
        "2626a8375b21ff3e62aab8807cc3e51ad37b39c7182c9a6944d4e53c9483266d"
    )
    category, text = plan_reask.PLAN_CHECK_NOTES[CONTRACT_MESSAGE]
    assert category == SYNTAX
    assert "provider query contract" in text and CONTRACT_MESSAGE not in text


# --- 3. the code check on planned intents ---


class BreakingPlanner(SearchablePlanner):
    """Per call for ``target``: pops a defect applied to that batch's answer."""

    def __init__(self, target, *defects, version=prompts.STRATEGIST_BATCH_V3_VERSION):
        super().__init__(version=version)
        self.target, self.defects = target, list(defects)

    async def generate_structured(self, *, task, schema, context, config):
        result = await super().generate_structured(
            task=task, schema=schema, context=context, config=config
        )
        scope = json.loads(blocks(context)["planning_scope"])["mcu_id"]
        if scope != self.target or not self.defects:
            return result
        data = json.loads(json.dumps(result.data))
        self.defects.pop(0)(data)
        return self.result(data)


def boolean(data):
    data["intents"][0]["text"] = BOOLEAN


def language_filter(data):
    data["intents"][0]["filters"] = {"language": "en"}


def constraint_filter(data):
    # Allowed by validate_strategy (a CIR constraint string), refused by every provider.
    data["intents"][0]["filters"] = {"constraint": CONSTRAINT}


def keep(data):
    return None


def calls_for(provider, mcu_id):
    return [
        r
        for r in provider.requests
        if json.loads(blocks(r[2])["planning_scope"])["mcu_id"] == mcu_id
    ]


async def plan_v3(provider, contract=PROVIDER_QUERY_CONTRACT):
    fixture = make_fixture()
    strategist = SearchStrategist(
        SemanticRunner(provider), per_mcu_batches=True, query_contract=contract
    )
    plan = await strategist.build_plan(
        assessment_id="asm_research",
        as_of=AS_OF,
        idea=fixture.idea.model_copy(update={"constraints": (CONSTRAINT,)}),
        mcus=fixture.graph.mcus,
        combinations=fixture.graph.combinations,
        applicability=applicability(),
        searchable_families=SCHOLARLY,
    )
    return plan, strategist


def log(component):
    return [(r.task, r.mcu_id, r.attempt, r.category, r.will_retry) for r in component.recoveries]


async def test_v3_planner_states_the_contract_and_a_clean_plan_passes():
    provider = SearchablePlanner(version=prompts.STRATEGIST_BATCH_V3_VERSION)
    plan, strategist = await plan_v3(provider)
    assert provider.requests
    for request in provider.requests:
        assert instruction(request) == prompts.STRATEGIST_BATCH_V3
        assert request[3].metadata["prompt_version"] == prompts.STRATEGIST_BATCH_V3_VERSION
    assert strategist.recoveries == []
    assert all(PROVIDER_QUERY_CONTRACT.violation(q) is None for q in plan.intents)


@pytest.mark.parametrize("defect", [boolean, constraint_filter])
async def test_a_planned_contract_break_is_reasked_once_with_the_named_note(defect):
    provider = BreakingPlanner("mcu_control", defect)
    plan, strategist = await plan_v3(provider)
    first, retry = calls_for(provider, "mcu_control")
    assert instruction(first) == prompts.STRATEGIST_BATCH_V3
    text = instruction(retry)
    assert text.startswith(prompts.STRATEGIST_BATCH_V3)
    assert SYNTAX in text and plan_reask.PLAN_CHECK_NOTES[CONTRACT_MESSAGE][1] in text
    assert log(strategist) == [("plan_research", "mcu_control", 1, SYNTAX, True)]
    assert all(PROVIDER_QUERY_CONTRACT.violation(q) is None for q in plan.intents)


async def test_a_non_constraint_filter_meets_the_existing_filter_rule_first():
    # Contract check last (review finding A): validate_strategy's rule names it.
    provider = BreakingPlanner("mcu_control", language_filter)
    plan, strategist = await plan_v3(provider)
    assert log(strategist) == [("plan_research", "mcu_control", 1, "RESEARCH_FILTERS", True)]
    assert all(PROVIDER_QUERY_CONTRACT.violation(q) is None for q in plan.intents)


async def test_a_second_planned_contract_break_is_terminal_within_two_calls():
    provider = BreakingPlanner("mcu_control", boolean, boolean)
    with pytest.raises(ValueError, match=CONTRACT_MESSAGE):
        await plan_v3(provider)
    assert len(calls_for(provider, "mcu_control")) == 2


async def test_without_the_contract_the_v2_planner_is_unchanged():
    provider = BreakingPlanner("mcu_control", boolean, version=prompts.STRATEGIST_BATCH_V2_VERSION)
    plan, strategist = await plan_v3(provider, contract=None)
    assert all(instruction(r) == prompts.STRATEGIST_BATCH_V2 for r in provider.requests)
    assert strategist.recoveries == []
    assert any(q.text == BOOLEAN for q in plan.intents)  # no new check off the contract


async def test_the_contract_requires_searchable_per_mcu_planning():
    fixture = make_fixture()
    with pytest.raises(ValueError, match="provider query contract requires"):
        await SearchStrategist(
            SemanticRunner(SearchablePlanner()),
            per_mcu_batches=True,
            query_contract=PROVIDER_QUERY_CONTRACT,
        ).build_plan(
            assessment_id="asm_research",
            as_of=AS_OF,
            idea=fixture.idea,
            mcus=fixture.graph.mcus,
            combinations=fixture.graph.combinations,
            applicability=applicability(),
        )
    with pytest.raises(ValueError, match="provider query contract requires"):
        SearchPlanReviser(SemanticRunner(RecordedLLM({})), query_contract=PROVIDER_QUERY_CONTRACT)


# --- 3b/4. the reviser, and a critic issue that demands what the contract forbids ---


class ContractReviser(RecordedLLM):
    """Per call pops: 'same' (slice as supplied), 'change', 'boolean' or 'filter'."""

    def __init__(self, *script, version=prompts.REVISER_SLICE_V3_VERSION):
        super().__init__({})
        self.script, self.version = list(script), version

    async def generate_structured(self, *, task, schema, context, config):
        step = self.script.pop(0) if self.script else "change"
        piece = json.loads(blocks(context)["plan"])
        intents = piece["intents"]
        if step == "change":
            intents[1] = {**intents[1], "text": intents[1]["text"] + " revised"}
        elif step == "boolean":
            intents[0] = {**intents[0], "text": BOOLEAN}
        elif step == "boolean_and_no_relation":
            intents[0] = {**intents[0], "text": BOOLEAN}
            intents = [
                {**q, "relationship_terms": []} if q["query_family"] == "RELATIONSHIP" else q
                for q in intents
            ]
        elif step == "filter":
            # A CIR constraint: passes validate_strategy, breaks only the contract.
            intents[0] = {**intents[0], "filters": {"constraint": CONSTRAINT}}
        self.responses[task] = {
            "prompt_version": self.version,
            "intents": intents,
            "omissions": piece["omissions"],
        }
        return await super().generate_structured(
            task=task, schema=schema, context=context, config=config
        )


def material(category, mcu_id="mcu_status"):
    return SearchPlanIssue(
        issue_id="crit_1",
        category=category,
        severity="MATERIAL",
        explanation="Use Boolean operators and a date filter",
        required_correction="Combine the terms with OR and add a language filter",
        mcu_id=mcu_id,
    )


async def revise_v3(plan, review, provider):
    fixture = make_fixture()
    reviser = SearchPlanReviser(
        SemanticRunner(provider), per_mcu_batches=True, query_contract=PROVIDER_QUERY_CONTRACT
    )
    revised = await reviser.revise(
        idea=fixture.idea.model_copy(update={"constraints": (CONSTRAINT,)}),
        plan=plan,
        review=review,
        mcus=fixture.graph.mcus,
    )
    return revised, reviser


async def clean_plan():
    plan, _ = await plan_v3(SearchablePlanner(version=prompts.STRATEGIST_BATCH_V3_VERSION))
    return plan


def reasons(reviser):
    return [getattr(r, "reason", None) for r in reviser.recoveries]


async def test_v3_reviser_states_the_contract_and_reasks_a_break_once():
    plan = await clean_plan()
    review = review_for(plan, [material("TERMINOLOGY_GAP")])
    provider = ContractReviser("boolean", "change")
    revised, reviser = await revise_v3(plan, review, provider)
    first, retry = provider.requests
    assert instruction(first) == prompts.REVISER_SLICE_V3
    assert first[3].metadata["prompt_version"] == prompts.REVISER_SLICE_V3_VERSION
    assert SYNTAX in instruction(retry)
    assert log(reviser) == [("revise_search", "mcu_status", 1, SYNTAX, True)]
    assert changed_mcus(plan, revised) == ("mcu_status",)
    assert all(PROVIDER_QUERY_CONTRACT.violation(q) is None for q in revised.intents)


@pytest.mark.parametrize("second", ["boolean", "filter"])
async def test_a_reviser_that_breaks_the_contract_twice_keeps_its_slice(second):
    plan = await clean_plan()
    review = review_for(plan, [material("BOOLEAN_OR_PROXIMITY")])
    provider = ContractReviser("filter", second)
    revised, reviser = await revise_v3(plan, review, provider)
    assert len(provider.requests) == 2  # never a third call
    assert changed_mcus(plan, revised) == ()  # the slice under review is kept
    assert log(reviser) == [
        ("revise_search", "mcu_status", 1, SYNTAX, True),
        ("revise_search", "mcu_status", 2, SYNTAX, False),
        ("revise_search", "mcu_status", 2, SYNTAX_KEPT, False),
    ]
    assert reasons(reviser)[-1] == "last_answer_broke_contract"


@pytest.mark.parametrize("category", ["BOOLEAN_OR_PROXIMITY", "LIMIT_OR_FILTER"])
async def test_must_act_reask_that_would_break_the_contract_keeps_the_slice(category):
    """ADR-057 x ADR-061: an unchanged slice under a MATERIAL issue demanding Boolean or
    filters is re-asked once (the note says the contract wins); a re-ask answer that
    breaks the contract is refused and the valid slice is kept; the issue stays open."""
    plan = await clean_plan()
    review = review_for(plan, [material(category)])
    provider = ContractReviser("same", "boolean")
    revised, reviser = await revise_v3(plan, review, provider)
    assert len(provider.requests) == 2
    text = instruction(provider.requests[1])
    assert plan_reask.UNADDRESSED_CATEGORY in text
    assert plan_reask.CONTRACT_PRECEDENCE in text
    assert changed_mcus(plan, revised) == ()
    assert [r.category for r in reviser.recoveries] == [
        plan_reask.UNADDRESSED_CATEGORY,
        SYNTAX,
        plan_reask.UNADDRESSED_KEPT_CATEGORY,
    ]
    assert reasons(reviser)[-1] == "reask_rejected"


async def test_must_act_answer_left_unchanged_under_the_contract_is_kept():
    plan = await clean_plan()
    review = review_for(plan, [material("BOOLEAN_OR_PROXIMITY")])
    provider = ContractReviser("same", "same")
    revised, reviser = await revise_v3(plan, review, provider)
    assert len(provider.requests) == 2
    assert changed_mcus(plan, revised) == ()
    assert reasons(reviser)[-1] == "unchanged_after_reask"


async def test_the_must_act_note_names_the_contract_only_under_the_contract():
    plan = await clean_plan()
    review = review_for(plan, [material("BOOLEAN_OR_PROXIMITY")])
    provider = ContractReviser("same", "same", version=prompts.REVISER_SLICE_V2_VERSION)
    fixture = make_fixture()
    await SearchPlanReviser(SemanticRunner(provider), per_mcu_batches=True).revise(
        idea=fixture.idea, plan=plan, review=review, mcus=fixture.graph.mcus
    )
    assert instruction(provider.requests[0]) == prompts.REVISER_SLICE_V2
    assert plan_reask.CONTRACT_PRECEDENCE not in instruction(provider.requests[1])


async def test_without_the_contract_a_v2_reviser_break_is_accepted_as_before():
    plan = await clean_plan()
    review = review_for(plan, [material("TERMINOLOGY_GAP")])
    provider = ContractReviser("boolean", version=prompts.REVISER_SLICE_V2_VERSION)
    fixture = make_fixture()
    reviser = SearchPlanReviser(SemanticRunner(provider), per_mcu_batches=True)
    revised = await reviser.revise(
        idea=fixture.idea, plan=plan, review=review, mcus=fixture.graph.mcus
    )
    assert len(provider.requests) == 1 and reviser.recoveries == []
    assert any(q.text == BOOLEAN for q in revised.intents)


# --- composition: reference profile only ---


def test_only_the_reference_profile_uses_the_contract():
    from novelty_harness.web.assessment import provider_query_contract

    assert provider_query_contract("private-alpha-reference-batch-v1") is PROVIDER_QUERY_CONTRACT
    assert provider_query_contract("legacy-v1") is None


# --- review finding A: the contract check runs last ---


def boolean_and_no_relation(data):
    boolean(data)
    drop_relation(data)


async def test_a_contract_break_never_masks_another_noted_error():
    provider = BreakingPlanner("mcu_control", boolean_and_no_relation)
    _, strategist = await plan_v3(provider)
    assert log(strategist) == [
        ("plan_research", "mcu_control", 1, "RESEARCH_RELATIONSHIP_TERMS", True)
    ]


async def test_a_contract_break_never_masks_a_terminal_error(monkeypatch):
    from novelty_harness.research import planning

    terminal = "duplicate MCU IDs"
    assert terminal in plan_reask.PLAN_CHECK_TERMINAL

    def refuse(*args, **kwargs):
        raise ValueError(terminal)

    monkeypatch.setattr(planning, "validate_strategy", refuse)
    provider = BreakingPlanner("mcu_control", boolean)
    with pytest.raises(ValueError, match=terminal):
        await plan_v3(provider)
    assert len(provider.requests) == 1  # no re-ask bought by the contract error


async def test_a_final_reviser_answer_breaking_another_check_too_stays_terminal():
    plan = await clean_plan()
    review = review_for(plan, [material("BOOLEAN_OR_PROXIMITY")])
    provider = ContractReviser("filter", "boolean_and_no_relation")
    with pytest.raises(ValueError, match="relationship search"):
        await revise_v3(plan, review, provider)
    assert len(provider.requests) == 2
