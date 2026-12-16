"""ADR-074: the research-plan check re-ask names the items at fault.

Positions, schema enum values and fixed phrases only; never model text. An item is
named only when the validator's own predicate rejects it.
"""

import json
import re
from datetime import date

import pytest

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.research.plan_faults import MAX_ITEMS, RULE, describe, unit_faults
from novelty_harness.research.plan_reask import PLAN_CHECK_NOTES
from novelty_harness.research.planning import check_unit
from novelty_harness.research.provider_queries import PROVIDER_QUERY_CONTRACT
from novelty_harness.research.query_taxonomy import QueryFamily
from tests.fixtures.phase1 import make_fixture
from tests.unit.research.test_per_mcu_planning import build_batched, issue, review_for
from tests.unit.research.test_plan_reask import (
    BreakingPlanner,
    BreakingReviser,
    drop_relation,
    instruction,
    plan_with,
    revise,
)

RELATION = "relationship search must include the relation, not only nouns"
MESSAGES = sorted(PLAN_CHECK_NOTES)
WIDE_TAIL = " Return each listed slice at most once, or leave it out to keep it."


async def unit(mcu_id="mcu_status"):
    plan, _ = await build_batched()
    fixture = make_fixture()
    mcu = next(m for m in fixture.graph.mcus if m.mcu_id == mcu_id)
    scope = {
        "idea": fixture.idea,
        "index": plan.mcu_ids.index(mcu_id),
        "mcu_id": mcu_id,
        "mcu": mcu,
        "combination_ids": [
            c.combination_id for c in fixture.graph.combinations if mcu_id in c.member_ids
        ],
        "applicability": [a for a in plan.family_assessments if a.mcu_id == mcu_id],
        "keep_prefixed": True,
    }
    intents = [q for q in plan.intents if q.mcu_id == mcu_id]
    omissions = [o for o in plan.omissions if o.mcu_id == mcu_id]
    return intents, omissions, scope


def rejects(intents, omissions, scope):
    with pytest.raises(ValueError) as caught:
        check_unit(
            intents, omissions, assessment_id="asm_research", as_of=date(2026, 9, 26), **scope
        )
    return str(caught.value)


def faults(message, intents, omissions, scope):
    return unit_faults(message, intents, omissions, **scope)


def first(intents, family):
    return next(i for i, q in enumerate(intents) if q.query_family == family)


@pytest.mark.asyncio
async def test_a_valid_unit_blames_nothing_for_any_message():
    intents, omissions, scope = await unit()
    check_unit(intents, omissions, assessment_id="asm_research", as_of=date(2026, 9, 26), **scope)
    for message in MESSAGES:
        assert faults(message, intents, omissions, scope) == ()


@pytest.mark.asyncio
async def test_relationship_reasons_follow_the_validator():
    intents, omissions, scope = await unit()
    i = first(intents, QueryFamily.RELATIONSHIP)
    q = intents[i]
    cases = {
        "relationship_terms is empty": {"relationship_terms": ()},
        "a relationship term does not appear in the query text": {"relationship_terms": ("zzqx",)},
    }
    for reason, change in cases.items():
        broken = [*intents]
        broken[i] = q.model_copy(update=change)
        assert rejects(broken, omissions, scope) == RELATION
        found = faults(RELATION, broken, omissions, scope)
        assert found == (f"intents[{i}] ({q.evidence_family.value} RELATIONSHIP): {reason}",)


@pytest.mark.asyncio
async def test_historical_and_combination_and_filters_name_positions():
    intents, omissions, scope = await unit()
    h = first(intents, QueryFamily.HISTORICAL_TERMINOLOGY)
    broken = [*intents]
    broken[h] = intents[h].model_copy(update={"historical_terms": ()})
    message = rejects(broken, omissions, scope)
    assert message == "historical queries require changed terminology"
    assert faults(message, broken, omissions, scope)[0].startswith(f"intents[{h}] (")
    assert faults(message, broken, omissions, scope)[0].endswith("historical_terms is empty")

    broken = [*intents]
    broken[0] = intents[0].model_copy(update={"filters": {"language": "xx"}})
    message = rejects(broken, omissions, scope)
    assert message == "filters need explicit CIR constraints; cutoff belongs to compilation"
    assert faults(message, broken, omissions, scope) == (
        f"intents[0] ({intents[0].evidence_family.value} {intents[0].query_family.value}): "
        "a filter value is not one of the idea's constraints",
    )


@pytest.mark.asyncio
async def test_branch_accounting_names_the_branch_and_query_families():
    intents, omissions, scope = await unit()
    gone = omissions[0]
    broken_omissions = omissions[1:]
    message = rejects(intents, broken_omissions, scope)
    assert message == "every plausible branch needs diverse queries and explicit omissions"
    assert faults(message, intents, broken_omissions, scope) == (
        f"branch {gone.evidence_family.value}: neither queried nor omitted: "
        f"{gone.query_family.value}",
    )
    twice = [*omissions, omissions[0]]
    message = rejects(intents, twice, scope)
    assert message == "duplicate query-family omission"
    assert faults(message, intents, twice, scope) == (
        f"branch {gone.evidence_family.value}: more than one omission for "
        f"{gone.query_family.value}",
    )


@pytest.mark.asyncio
async def test_reference_and_duplicate_rules_name_positions():
    intents, omissions, scope = await unit()
    foreign = [*intents]
    foreign[2] = intents[2].model_copy(update={"mcu_id": "mcu_control"})
    message = rejects(foreign, omissions, scope)
    assert message == "an MCU batch may plan only for its supplied MCU"
    assert faults(message, foreign, omissions, scope) == (
        "intents[2]: its mcu_id is not the mcu_id it was asked to plan",
    )
    same = [*intents, intents[1].model_copy(update={"query_id": intents[1].query_id + "x"})]
    message = rejects(same, omissions, scope)
    assert message == "duplicate normalized intent"
    assert [f.split(" ")[0] for f in faults(message, same, omissions, scope)] == [
        "intents[1]",
        f"intents[{len(intents)}]",
    ]
    ids = [*intents, intents[1].model_copy(update={"text": intents[1].text + " extra"})]
    message = rejects(ids, omissions, scope)
    assert message == "duplicate query IDs"
    assert [f.split(" ")[0] for f in faults(message, ids, omissions, scope)] == [
        "intents[1]",
        f"intents[{len(intents)}]",
    ]
    # Strategist path (keep_prefixed=False): two IDs that collide only after prefixing.
    fresh = {**scope, "keep_prefixed": False}
    raw = [q.model_copy(update={"query_id": f"qry_{i}"}) for i, q in enumerate(intents)]
    raw[5] = raw[5].model_copy(update={"query_id": "0"})
    message = rejects(raw, omissions, fresh)
    assert message == "duplicate query IDs"
    assert [f.split(" ")[0] for f in faults(message, raw, omissions, fresh)] == [
        "intents[0]",
        "intents[5]",
    ]


@pytest.mark.asyncio
async def test_unsearchable_and_provider_contract_name_positions():
    intents, omissions, scope = await unit()
    other = next(f for f in EvidenceFamily if f != intents[0].evidence_family)
    scoped = {**scope, "searchable_families": (intents[0].evidence_family,)}
    rows = {
        a.evidence_family for a in scope["applicability"] if a.applicability != "NOT_APPLICABLE"
    }
    assert other in rows
    if True:
        message = rejects(intents, omissions, scoped)
        assert message == "intents and omissions may not target an unsearchable branch"
        assert all(
            "its evidence family has no search provider" in f
            for f in faults(message, intents, omissions, scoped)
        )
    contract = {**scope, "query_contract": PROVIDER_QUERY_CONTRACT}
    broken = [*intents]
    broken[3] = intents[3].model_copy(update={"text": intents[3].text + " OR lamp"})
    message = rejects(broken, omissions, contract)
    assert message == "query text or filters break the provider query contract"
    assert faults(message, broken, omissions, contract) == (
        f"intents[3] ({intents[3].evidence_family.value} {intents[3].query_family.value}): "
        "its text has a Boolean or proximity operator",
    )


def test_describe_caps_the_list_and_ends_with_the_rule():
    items = [f"intents[{i}]: x" for i in range(MAX_ITEMS + 3)]
    text = describe(items)
    assert text.startswith(" Items at fault: intents[0]: x")
    assert text.endswith("; and 3 more." + RULE)
    assert describe(()) == ""


def leaks(text, proposal):
    """Every model-authored string of a rejected proposal (query IDs, texts, terms...)."""
    for q in proposal["intents"]:
        for key in ("query_id", "text", "rationale"):
            if len(q[key]) >= 6 and q[key] in text:
                return q[key]
        for term in (*q.get("relationship_terms", ()), *q.get("historical_terms", ())):
            if len(term) >= 6 and term in text:
                return term
    return None


@pytest.mark.asyncio
async def test_strategist_reask_names_the_relationship_query_without_model_text():
    provider = BreakingPlanner("mcu_status", drop_relation, None)
    await plan_with(provider)
    retry = instruction(provider.requests[2])
    feedback = retry.split("Native rejection category", 1)[1]
    assert re.search(
        r"Items at fault: intents\[\d+\] \(\w+ RELATIONSHIP\): relationship_terms is empty",
        feedback,
    )
    rejected = json.loads(
        next(b.text for b in provider.requests[2][2] if b.label == "research_rejected_proposal")
    )
    assert leaks(feedback, rejected) is None
    assert "Items at fault" not in instruction(provider.requests[1])


@pytest.mark.asyncio
async def test_slice_reask_names_the_relationship_query():
    plan, _ = await build_batched()
    provider = BreakingReviser(drop_relation, None)
    await revise(plan, review_for(plan, [issue("i1", mcu_id="mcu_status")]), provider)
    feedback = instruction(provider.requests[1]).split("Native rejection category", 1)[1]
    assert "Items at fault: intents[" in feedback and "relationship_terms is empty" in feedback


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "terms", "reason"),
    [
        (
            "sensor controls relay switching",
            ("control",),
            "a relationship term is not a complete phrase of the query text",
        ),
        (
            "sensor controls relay switching",
            ("sensor",),
            "no relationship term adds a word that is not in the MCU's feature concepts",
        ),
        (
            "sensor controls switching",
            ("controls",),
            "the query text does not contain, as complete phrases, the subject and object "
            "feature concepts of any relationship the MCU declares",
        ),
    ],
)
async def test_relationship_reasons_for_an_mcu_with_relationships(text, terms, reason):
    intents, omissions, scope = await unit("mcu_control")
    assert scope["mcu"].relationships
    i = first(intents, QueryFamily.RELATIONSHIP)
    valid = [*intents]
    valid[i] = intents[i].model_copy(
        update={"text": "sensor controls relay switching", "relationship_terms": ("controls",)}
    )
    check_unit(valid, omissions, assessment_id="asm_research", as_of=date(2026, 9, 26), **scope)
    broken = [*valid]
    broken[i] = valid[i].model_copy(update={"text": text, "relationship_terms": terms})
    assert rejects(broken, omissions, scope) == RELATION
    assert faults(RELATION, broken, omissions, scope) == (
        f"intents[{i}] ({valid[i].evidence_family.value} RELATIONSHIP): {reason}",
    )


@pytest.mark.asyncio
async def test_historical_term_without_a_new_word():
    intents, omissions, scope = await unit()
    h = first(intents, QueryFamily.HISTORICAL_TERMINOLOGY)
    q = intents[h]
    canonical = next(
        c
        for c in intents
        if c.query_family == QueryFamily.DIRECT_CANONICAL and c.evidence_family == q.evidence_family
    )
    word = canonical.text.split()[0]
    broken = [*intents]
    broken[h] = q.model_copy(update={"text": q.text + " " + word, "historical_terms": (word,)})
    message = rejects(broken, omissions, scope)
    assert message == "historical queries require changed terminology"
    assert faults(message, broken, omissions, scope)[0].endswith(
        "no historical term adds a word absent from the branch's DIRECT_CANONICAL query texts "
        "(or the query's own concepts when the branch has none)"
    )


@pytest.mark.asyncio
async def test_plan_wide_reask_names_slice_and_intent_positions():
    from tests.unit.research import test_plan_wide_revision as wide

    plan = await wide.v2_plan()
    review = wide.review_for(plan, [wide.issue(query_ids=wide.every_query(plan))])

    def unterm(data):
        for q in data["slices"][1]["intents"]:
            if q["query_family"] == "RELATIONSHIP":
                q["relationship_terms"] = []

    _, _, provider = await wide.revise(plan, review, wide.answer(mutate=unterm), wide.answer())
    text = wide.instruction(provider.requests[1])
    assert re.search(
        r"Items at fault: slices\[1\]\.intents\[\d+\] \(\w+ RELATIONSHIP\): "
        r"relationship_terms is empty",
        text,
    )
    assert "Items at fault" not in wide.instruction(provider.requests[0])


@pytest.mark.asyncio
async def test_plan_wide_slices_message_names_slice_positions():
    from tests.unit.research import test_plan_wide_revision as wide

    plan = await wide.v2_plan()
    review = wide.review_for(plan, [wide.issue(query_ids=wide.every_query(plan))])

    def duplicate(data):
        data["slices"].append(dict(data["slices"][0]))

    _, _, provider = await wide.revise(plan, review, wide.answer(mutate=duplicate), wide.answer())
    text = wide.instruction(provider.requests[1])
    assert (
        "Items at fault: slices[0]: its mcu_id is not in planning_scope or repeats another "
        "slice's; slices[2]: its mcu_id is not in planning_scope or repeats another slice's."
        + WIDE_TAIL
    ) in text
