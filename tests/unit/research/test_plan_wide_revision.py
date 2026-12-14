"""ADR-063 fix 3: a plan-wide MATERIAL issue is revised once, not once per unit.

Reference profile only (``SearchPlanReviser(plan_wide=True)``, which requires the
provider query contract). MCUs covered by plan-wide issues (``plan_wide_mcus``) get one
``search-reviser-plan-wide-v1`` call; every other affected MCU is revised on its own
as before. The call shares ADR-055's two attempts with every rejection kind (schema,
plan check, provider contract, ADR-060 truncation, ADR-057 must-act), so it makes at
most two calls where the per-MCU path makes at least two.
"""

import json
from datetime import date

import pytest

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.domain.mcu import MCU
from novelty_harness.research import plan_reask
from novelty_harness.research.critique import SearchPlanCritic
from novelty_harness.research.models import (
    EvidenceFamilyAssessment,
    FamilyApplicability,
    ResearchPlan,
    SearchIntent,
    SearchPlanIssue,
    SearchPlanIssueCategory,
    SearchPlanReview,
    searchable_scope,
)
from novelty_harness.research.prompts import (
    REVISER_PLAN_WIDE,
    REVISER_PLAN_WIDE_VERSION,
    REVISER_SLICE_V3,
    REVISER_SLICE_V3_VERSION,
)
from novelty_harness.research.provider_queries import PROVIDER_QUERY_CONTRACT
from novelty_harness.research.query_taxonomy import QueryFamily
from novelty_harness.research.revision import (
    SearchPlanReviser,
    affected_mcus,
    changed_mcus,
    plan_wide_mcus,
    review_and_revise,
    scoped_recritique,
)
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase1 import make_fixture
from tests.fixtures.step_reask import Cut, TruncatingLLM, blocks, instruction
from tests.unit.research.test_critic_set_aside import v2_plan

UNADDRESSED = "RESEARCH_MATERIAL_UNADDRESSED"
KEPT = "RESEARCH_MATERIAL_UNADDRESSED_KEPT"
SLICES = "RESEARCH_PLAN_WIDE_SLICES"
SYNTAX = "RESEARCH_PROVIDER_SYNTAX"
SYNTAX_KEPT = "RESEARCH_PROVIDER_SYNTAX_KEPT"
MCUS2 = ("mcu_control", "mcu_status")


def issue(issue_id="p1", severity="MATERIAL", category="TERMINOLOGY_GAP", **scope):
    return SearchPlanIssue(
        issue_id=issue_id,
        category=category,
        severity=severity,
        explanation="UNTRUSTED explanation",
        required_correction="UNTRUSTED correction",
        **scope,
    )


def review_for(plan, issues, unlisted=None, version="search-critic-v5"):
    return SearchPlanReview(
        review_id="review_pw",
        plan_hash=plan.content_hash(),
        status="REVISE",
        issues=tuple(issues),
        critic_prompt_version=version,
        unlisted_material_count=None if unlisted is None else unlisted[0],
        unlisted_warning_count=None if unlisted is None else unlisted[1],
    )


def every_query(plan, mcus=None):
    return tuple(q.query_id for q in plan.intents if mcus is None or q.mcu_id in mcus)


# --- the scripted model ---


def ctx(context):
    return {b.label: b.text for b in context}


def changed(piece, tag="revised"):
    intents = [dict(q) for q in piece["intents"]]
    intents[1] = {**intents[1], "query_id": "qry_fresh", "text": intents[1]["text"] + " " + tag}
    return {"mcu_id": piece["mcu_id"], "intents": intents, "omissions": piece["omissions"]}


def answer(mode="change", only=None, mutate=None):
    """A reply builder for both shapes: a plan-wide call (``slices``) or one slice."""

    def reply(context):
        found = ctx(context)
        plan = json.loads(found["plan"])
        if "slices" in plan:
            pieces = [p for p in plan["slices"] if only is None or p["mcu_id"] in only]
            data = {
                "prompt_version": REVISER_PLAN_WIDE_VERSION,
                "slices": [] if mode == "same" else [changed(p) for p in pieces],
            }
        else:
            piece = changed(plan) if mode == "change" else plan
            data = {
                "prompt_version": REVISER_SLICE_V3_VERSION,
                "intents": piece["intents"],
                "omissions": piece["omissions"],
            }
        if mutate is not None:
            mutate(data)
        return data

    return reply


async def revise(plan, review, *script, plan_wide=True, mcus=None):
    fixture = make_fixture()
    provider = TruncatingLLM({"revise_search": answer()}, {"revise_search": list(script)})
    reviser = SearchPlanReviser(
        SemanticRunner(provider),
        per_mcu_batches=True,
        query_contract=PROVIDER_QUERY_CONTRACT,
        plan_wide=plan_wide,
    )
    revised = await reviser.revise(
        idea=fixture.idea, plan=plan, review=review, mcus=mcus or fixture.graph.mcus
    )
    return revised, reviser, provider


def unit_of(request):
    scope = json.loads(blocks(request)["planning_scope"])
    return "plan_wide" if "slices" in scope else scope["mcu_id"]


def log(reviser):
    return [(r.mcu_id, r.attempt, r.category, r.will_retry) for r in reviser.recoveries]


# --- 1. the definition of plan-wide ---


async def test_plan_wide_definition_on_two_units():
    plan = await v2_plan()
    both = every_query(plan)
    one = every_query(plan, {"mcu_status"})
    cases = [
        ([issue(query_ids=both)], MCUS2),  # cites queries of every unit
        ([issue()], MCUS2),  # cites nothing, names no MCU
        ([issue(query_ids=one)], ()),  # one unit only
        ([issue(query_ids=both, mcu_id="mcu_status")], ()),  # names an MCU
        ([issue(query_ids=both, severity="WARNING")], ()),
        ([issue(query_ids=both, severity="INFO")], ()),
    ]
    for issues, expected in cases:
        assert plan_wide_mcus(plan, review_for(plan, issues)) == expected, issues
    # ADR-060: an unlisted MATERIAL problem has no scope; an unlisted WARNING does not count.
    assert plan_wide_mcus(plan, review_for(plan, [], unlisted=(1, 0))) == MCUS2
    assert plan_wide_mcus(plan, review_for(plan, [issue(mcu_id="mcu_status")], (0, 3))) == ()


# --- the synthetic eight-unit plan (run 10's shape: 8 units, SCHOLARLY searchable) ---

RUN10_OR = {  # run 10's three queries that joined alternatives with lowercase "or"
    4: "relay controller or contactor versus fixed timer energy consumption",
    5: "occupancy detector or motion sensor controls relay indoors",
}


def eight_units():
    mcus, rows, intents, omissions = [], [], [], []
    for i in range(8):
        mcu_id = f"mcu_{i}"
        mcus.append(
            MCU.model_validate(
                {
                    "mcu_id": mcu_id,
                    "label": f"Unit {i}",
                    "statement": f"Sensor {i} controls relay {i}",
                    "features": [
                        {"feature_id": "F1", "concept": "sensor"},
                        {"feature_id": "F2", "concept": "relay"},
                    ],
                    "provenance": {
                        "kind": "fixture",
                        "component": "test",
                        "detail": "synthetic eight-unit plan",
                    },
                }
            )
        )
        for family in EvidenceFamily:
            rows.append(
                EvidenceFamilyAssessment(
                    mcu_id=mcu_id,
                    evidence_family=family,
                    applicability=FamilyApplicability.POSSIBLY_APPLICABLE,
                    rationale="may occur",
                )
            )
        texts = {
            QueryFamily.DIRECT_CANONICAL: f"sensor controls relay unit {i}",
            QueryFamily.SYNONYM_ACRONYM: RUN10_OR.get(i, f"detector switches contactor unit {i}"),
            QueryFamily.FUNCTIONAL: f"indoor lamp switching unit {i}",
        }
        for k, (query_family, text) in enumerate(texts.items()):
            intents.append(
                SearchIntent(
                    query_id=f"qry_m{i}_{k}",
                    mcu_id=mcu_id,
                    evidence_family=EvidenceFamily.SCHOLARLY,
                    query_family=query_family,
                    text=text,
                    rationale="r",
                    concepts=("sensor", "relay"),
                )
            )
        for query_family in QueryFamily:
            if query_family not in texts:
                omissions.append(
                    {
                        "mcu_id": mcu_id,
                        "evidence_family": "SCHOLARLY",
                        "query_family": query_family.value,
                        "rationale": "not needed for this synthetic unit",
                    }
                )
    plan = ResearchPlan.model_validate(
        {
            "assessment_id": "asm_research",
            "as_of": date(2026, 9, 26),
            "mcu_ids": [m.mcu_id for m in mcus],
            "family_assessments": rows,
            "intents": intents,
            "omissions": omissions,
            **searchable_scope(rows, (EvidenceFamily.SCHOLARLY,)),
        }
    )
    return plan, tuple(mcus)


def test_plan_wide_definition_on_eight_units():
    plan, _ = eight_units()
    units = [f"mcu_{i}" for i in range(8)]
    three = every_query(plan, set(units[:3]))
    four = every_query(plan, set(units[2:6]))
    assert plan_wide_mcus(plan, review_for(plan, [issue(query_ids=three)])) == ()
    assert plan_wide_mcus(plan, review_for(plan, [issue(query_ids=four)])) == tuple(units[2:6])
    # Two plan-wide issues: the union of what they cover.
    assert plan_wide_mcus(
        plan,
        review_for(plan, [issue("a", query_ids=four), issue("b", query_ids=three + four)]),
    ) == tuple(units[:6])


# --- 2. one call, validated per slice ---


async def test_one_plan_wide_call_replaces_the_per_unit_calls():
    plan = await v2_plan()
    review = review_for(plan, [issue(query_ids=every_query(plan))])
    revised, reviser, provider = await revise(plan, review)
    [request] = provider.requests
    assert unit_of(request) == "plan_wide"
    assert instruction(request) == REVISER_PLAN_WIDE
    assert request[3].metadata["prompt_version"] == REVISER_PLAN_WIDE_VERSION
    assert PROVIDER_QUERY_CONTRACT.statement in REVISER_PLAN_WIDE
    scope = json.loads(blocks(request)["planning_scope"])
    assert scope == {
        "mcu_count": 2,
        "slices": [
            {"mcu_index": 0, "mcu_id": "mcu_control"},
            {"mcu_index": 1, "mcu_id": "mcu_status"},
        ],
    }
    # Each slice keeps its mcu_id and is re-keyed with its own index.
    assert changed_mcus(plan, revised) == MCUS2
    assert {q.query_id for q in revised.intents} - {q.query_id for q in plan.intents} == {
        "qry_m0_fresh",
        "qry_m1_fresh",
    }
    index = {m: i for i, m in enumerate(plan.mcu_ids)}
    assert all(q.query_id.startswith(f"qry_m{index[q.mcu_id]}_") for q in revised.intents)
    assert reviser.recoveries == []


async def test_without_the_flag_every_unit_is_revised_on_its_own():
    plan = await v2_plan()
    review = review_for(plan, [issue(query_ids=every_query(plan))])
    _, _, provider = await revise(plan, review, plan_wide=False)
    assert [unit_of(r) for r in provider.requests] == list(MCUS2)
    assert instruction(provider.requests[0]) == REVISER_SLICE_V3


def test_plan_wide_requires_the_contract():
    with pytest.raises(ValueError, match="requires the provider query contract"):
        SearchPlanReviser(SemanticRunner(TruncatingLLM({})), per_mcu_batches=True, plan_wide=True)


async def test_a_slice_left_out_is_kept_and_must_act_fires_once_for_the_call():
    plan = await v2_plan()
    # Plan-wide MATERIAL issue citing both units' queries; only mcu_control changes.
    review = review_for(
        plan,
        [
            issue(query_ids=every_query(plan), category="CONCEPT_COVERAGE"),
            issue("w1", severity="WARNING", category="HISTORICAL_GAP", mcu_id="mcu_status"),
        ],
    )
    revised, reviser, provider = await revise(
        plan, review, answer(only={"mcu_control"}), answer(only={"mcu_control"})
    )
    assert [unit_of(r) for r in provider.requests] == ["plan_wide", "plan_wide"]
    text = instruction(provider.requests[1])
    assert text.startswith(REVISER_PLAN_WIDE) and UNADDRESSED in text
    assert plan_reask.UNADDRESSED_CATEGORY_NOTES["CONCEPT_COVERAGE"] in text
    assert plan_reask.UNADDRESSED_CATEGORY_NOTES["HISTORICAL_GAP"] not in text
    assert plan_reask.CONTRACT_PRECEDENCE in text and "UNTRUSTED" not in text
    assert changed_mcus(plan, revised) == ("mcu_control",)
    assert log(reviser) == [
        ("plan_wide", 1, UNADDRESSED, True),
        ("mcu_status", 2, KEPT, False),
    ]
    assert [getattr(r, "reason", None) for r in reviser.recoveries] == [
        None,
        "unchanged_after_reask",
    ]


async def test_rejected_reask_keeps_the_valid_first_answer_not_the_slices_under_review():
    plan = await v2_plan()
    review = review_for(plan, [issue(query_ids=every_query(plan))])

    def foreign(data):
        data["slices"].append({**data["slices"][0], "mcu_id": "mcu_elsewhere"})

    revised, reviser, provider = await revise(
        plan, review, answer(only={"mcu_control"}), answer(mutate=foreign)
    )
    assert len(provider.requests) == 2
    assert changed_mcus(plan, revised) == ("mcu_control",)  # the first answer's change
    assert [getattr(r, "reason", None) for r in reviser.recoveries] == [
        None,
        None,
        "reask_rejected",
    ]
    assert log(reviser)[:2] == [
        ("plan_wide", 1, UNADDRESSED, True),
        ("plan_wide", 2, SLICES, False),
    ]
    assert reviser.recoveries[-1].mcu_id == "mcu_status"


@pytest.mark.parametrize("defect", ["unknown", "duplicate"])
async def test_unknown_or_duplicate_slices_get_the_fixed_slices_note(defect):
    plan = await v2_plan()
    review = review_for(plan, [issue(query_ids=every_query(plan))])

    def broken(data):
        extra = dict(data["slices"][0])
        if defect == "unknown":
            extra["mcu_id"] = "mcu_elsewhere"
        data["slices"].append(extra)

    revised, reviser, provider = await revise(plan, review, answer(mutate=broken), answer())
    assert len(provider.requests) == 2
    assert plan_reask.PLAN_WIDE_SLICES_NOTE in instruction(provider.requests[1])
    assert log(reviser) == [("plan_wide", 1, SLICES, True)]
    assert changed_mcus(plan, revised) == MCUS2


async def test_a_foreign_intent_inside_a_slice_gets_the_plan_wide_note():
    plan = await v2_plan()
    review = review_for(plan, [issue(query_ids=every_query(plan))])

    def smuggle(data):
        data["slices"][0]["intents"][0]["mcu_id"] = "mcu_status"

    _, reviser, provider = await revise(plan, review, answer(mutate=smuggle), answer())
    assert plan_reask.PLAN_WIDE_FOREIGN_MCU_NOTE in instruction(provider.requests[1])
    assert [r.category for r in reviser.recoveries] == ["RESEARCH_FOREIGN_MCU"]


def boolean(data):
    data["slices"][0]["intents"][2]["text"] += " AND control"


async def test_the_provider_contract_is_checked_and_a_second_break_keeps_the_slices():
    plan = await v2_plan()
    review = review_for(plan, [issue(query_ids=every_query(plan))])
    revised, reviser, provider = await revise(
        plan, review, answer(mutate=boolean), answer(mutate=boolean)
    )
    assert len(provider.requests) == 2
    assert changed_mcus(plan, revised) == ()
    assert log(reviser) == [
        ("plan_wide", 1, SYNTAX, True),
        ("plan_wide", 2, SYNTAX, False),
        ("mcu_control", 2, SYNTAX_KEPT, False),
        ("mcu_status", 2, SYNTAX_KEPT, False),
    ]


async def test_a_cut_off_plan_wide_answer_is_retried_once_inside_the_two_calls():
    plan = await v2_plan()
    review = review_for(plan, [issue(query_ids=every_query(plan))])
    revised, reviser, provider = await revise(
        plan, review, Cut('{"prompt_version":"sear'), answer()
    )
    assert len(provider.requests) == 2
    assert reask.UNREADABLE_NOTE in instruction(provider.requests[1])
    assert log(reviser) == [("plan_wide", 1, reask.UNREADABLE_CATEGORY, True)]
    assert changed_mcus(plan, revised) == MCUS2


async def test_uncovered_units_are_still_revised_one_by_one_after_the_plan_wide_call():
    plan, mcus = eight_units()
    units = [f"mcu_{i}" for i in range(8)]
    review = review_for(
        plan,
        [
            issue("pw", query_ids=every_query(plan, set(units[:4]))),
            issue("u6", mcu_id="mcu_6"),
            issue("u1", mcu_id="mcu_1", category="CONCEPT_COVERAGE"),
        ],
    )
    revised, _, provider = await revise(plan, review, mcus=mcus)
    assert [unit_of(r) for r in provider.requests] == ["plan_wide", "mcu_6"]
    # The covered unit's own issue travels in the plan-wide call; mcu_6's does not.
    seen = {i["issue_id"] for i in json.loads(blocks(provider.requests[0])["review"])["issues"]}
    assert seen == {"pw", "u1"}
    assert changed_mcus(plan, revised) == (*units[:4], "mcu_6")


async def test_never_more_calls_than_the_per_unit_path():
    """Worst case plan-wide (first answer unchanged, re-asked) against best case per unit."""
    plan, mcus = eight_units()
    units = [f"mcu_{i}" for i in range(8)]
    for k in range(2, 9):
        covered = set(units[:k])
        if 2 * k < 8:
            continue  # not plan-wide by definition: revised per unit as before
        review = review_for(plan, [issue(query_ids=every_query(plan, covered))])
        _, _, after = await revise(plan, review, answer("same"), answer("same"), mcus=mcus)
        _, _, before = await revise(plan, review, plan_wide=False, mcus=mcus)
        assert len(after.requests) == 2 <= k == len(before.requests)


# --- 3. replay of run 10's review-loop shapes: calls before and after ---


def critic_answer(version, shape):
    """Run 10's critic issue shapes (model-results.jsonl lines 16 and 32)."""

    def reply(context):
        plan = json.loads(ctx(context)["plan"])
        ids = [q["query_id"] for q in plan["intents"]]
        by_unit = {}
        for q in plan["intents"]:
            by_unit.setdefault(q["mcu_id"], []).append(q["query_id"])

        def item(issue_id, category, severity, query_ids=()):
            return {
                "issue_id": issue_id,
                "category": category,
                "severity": severity,
                "query_ids": list(query_ids),
                "explanation": "run 10 shape",
                "required_correction": "run 10 shape",
            }

        if shape == "round1":
            issues = [
                item("issue_1", "BOOLEAN_OR_PROXIMITY", "MATERIAL", ids),
                item("issue_2", "LIMIT_OR_FILTER", "MATERIAL", ids),
                item("issue_3", "FAMILY_OMISSION", "MATERIAL"),
                item("issue_4", "CONCEPT_COVERAGE", "WARNING", by_unit["mcu_4"]),
                item("issue_7", "OVERRELIANCE_ON_USER_TERMS", "WARNING", ids[:15]),
                item("issue_9", "HISTORICAL_GAP", "INFO", ids[:8]),
            ]
        else:
            indoor = [q for u in ("mcu_3", "mcu_5", "mcu_6", "mcu_7") for q in by_unit[u]]
            issues = [
                item("mat_boolean", "BOOLEAN_OR_PROXIMITY", "MATERIAL", ids),
                item("mat_quotes", "SPELLING_OR_SYNTAX", "MATERIAL", ids),
                item("mat_indoor", "OVERCONSTRAINT", "MATERIAL", indoor),
                item("warn_energy", "CONCEPT_COVERAGE", "WARNING", by_unit["mcu_4"]),
            ]
        return {
            "prompt_version": version,
            "status": "REVISE",
            "issues": issues,
            "unlisted_material_count": 0,
            "unlisted_warning_count": 0,
            "checked_categories": [c.value for c in SearchPlanIssueCategory],
        }

    return reply


class Run10Reviser(TruncatingLLM):
    """Answers like run 10's revisers: per round, which units first returned their slice
    unchanged (and were re-asked under ADR-057). Round 1: 7 of 8 (15 calls); round 2:
    4 of 8 (12 calls). A plan-wide call first returns nothing changed, then changes."""

    STUCK = ({f"mcu_{i}" for i in range(7)}, {f"mcu_{i}" for i in range(4)})

    def __init__(self):
        super().__init__({"revise_search": answer()})
        self.rounds: list[str] = []
        self.asked: set[tuple[int, str]] = set()

    async def generate_structured(self, *, task, schema, context, config):
        found = ctx(context)
        review_id = json.loads(found["review"])["review_id"]
        if review_id not in self.rounds:
            self.rounds.append(review_id)
        round_ = self.rounds.index(review_id)
        scope = json.loads(found["planning_scope"])
        unit = "plan_wide" if "slices" in scope else scope["mcu_id"]
        first = (round_, unit) not in self.asked
        self.asked.add((round_, unit))
        stuck = unit == "plan_wide" or unit in self.STUCK[min(round_, 1)]
        self.queued["revise_search"] = [answer("same" if first and stuck else "change")]
        return await super().generate_structured(
            task=task, schema=schema, context=context, config=config
        )


async def run10_loop(version, plan_wide):
    plan, mcus = eight_units()
    fixture = make_fixture()
    critic_llm = TruncatingLLM(
        {"criticize_search": critic_answer(version, "round2")},
        {
            "criticize_search": [
                critic_answer(version, "round1"),
                critic_answer(version, "round2"),
                critic_answer(version, "round2"),
            ]
        },
    )
    # Every round is a full critique: every unit changes in every revision.
    critic = SearchPlanCritic(
        SemanticRunner(critic_llm), reask=reask.StepReask(), critic_version=version
    )
    reviser_llm = Run10Reviser()
    reviser = SearchPlanReviser(
        SemanticRunner(reviser_llm),
        per_mcu_batches=True,
        query_contract=PROVIDER_QUERY_CONTRACT,
        plan_wide=plan_wide,
    )
    final, reviews = await review_and_revise(
        plan=plan, idea=fixture.idea, mcus=mcus, critic=critic, reviser=reviser, max_revisions=2
    )
    return final, reviews, critic, critic_llm, reviser_llm


async def test_run10_shapes_calls_before_and_after():
    _, before_reviews, _, before_critic, before_reviser = await run10_loop(
        "search-critic-v4", plan_wide=False
    )
    _, after_reviews, critic, after_critic, after_reviser = await run10_loop(
        "search-critic-v5", plan_wide=True
    )
    # Before (ADR-061 base): 3 critiques and 15 + 12 per-unit revise calls, as in run 10.
    assert (len(before_critic.requests), len(before_reviser.requests)) == (3, 27)
    # After: 3 critiques and one plan-wide call per round, re-asked once each (worst case).
    assert (len(after_critic.requests), len(after_reviser.requests)) == (3, 4)
    assert {r[3].metadata["prompt_version"] for r in after_reviser.requests} == {
        REVISER_PLAN_WIDE_VERSION
    }
    # Round 1 (review findings 1-3): nothing is set aside. BOOLEAN stands (cited queries
    # join alternatives with "or"), LIMIT_OR_FILTER is never set aside, and the
    # family-less FAMILY_OMISSION stands because every slice omits query families.
    first = {i.issue_id: i.severity for i in after_reviews[0].issues}
    assert first["issue_1"] == first["issue_2"] == first["issue_3"] == "MATERIAL"
    assert critic.set_asides == []
    # Round 2 shapes: quoting and "indoor" are fixable under the contract and stand.
    second = {i.issue_id: i.severity for i in after_reviews[1].issues}
    assert second["mat_quotes"] == "MATERIAL" and second["mat_indoor"] == "MATERIAL"
    assert before_reviews[-1].status == after_reviews[-1].status == "BLOCKED"


# --- review finding 4: a contract_ WARNING never widens revision or re-critique ---


def contract_warning():
    return issue("contract_i9", severity="WARNING", category="BOOLEAN_OR_PROXIMITY")


async def test_a_contract_warning_does_not_widen_the_units_revised():
    plan = await v2_plan()
    issues = [issue("s1", mcu_id="mcu_status"), contract_warning()]
    assert affected_mcus(plan, review_for(plan, issues)) == ("mcu_status",)
    # v4 has no such policy: an issue named contract_* there is an ordinary WARNING.
    assert affected_mcus(plan, review_for(plan, issues, version="search-critic-v4")) == MCUS2
    _, _, provider = await revise(plan, review_for(plan, issues))
    assert [unit_of(r) for r in provider.requests] == ["mcu_status"]


async def test_a_contract_warning_does_not_force_a_full_recritique():
    plan = await v2_plan()
    issues = [issue("s1", mcu_id="mcu_status"), contract_warning()]
    revised, _, _ = await revise(plan, review_for(plan, issues))
    assert scoped_recritique(plan, review_for(plan, issues), revised) == ("mcu_status",)
    v4 = review_for(plan, issues, version="search-critic-v4")
    assert scoped_recritique(plan, v4, revised) is None
