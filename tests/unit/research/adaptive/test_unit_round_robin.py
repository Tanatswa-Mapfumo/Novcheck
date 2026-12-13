"""unit-round-robin-v1: deterministic initial screening order and fair page share."""

from datetime import date

import pytest

from novelty_harness.domain.enums import EvidenceFamily
from novelty_harness.research.adaptive.models import ResearchAction
from novelty_harness.research.adaptive.scheduling import (
    UNIT_ROUND_ROBIN_V1,
    fair_page_size,
    round_robin_actions,
)
from novelty_harness.research.models import (
    EvidenceFamilyAssessment,
    FamilyApplicability,
    ResearchPlan,
    SearchIntent,
)
from novelty_harness.research.query_taxonomy import QueryFamily
from novelty_harness.research.retrieval.models import RetrievalStrategy

PROVIDERS = ("openalex", "crossref")


def plan(spec: dict[str, list[QueryFamily]]) -> ResearchPlan:
    intents = [
        SearchIntent(
            query_id=f"qry_{unit}_{index}",
            mcu_id=f"mcu_{unit}",
            evidence_family=EvidenceFamily.SCHOLARLY,
            query_family=family,
            text=f"{unit} query {index}",
            rationale="screen",
            concepts=(unit,),
        )
        for unit, families in spec.items()
        for index, family in enumerate(families)
    ]
    return ResearchPlan(
        assessment_id="asm_research",
        as_of=date(2026, 9, 26),
        mcu_ids=tuple(f"mcu_{unit}" for unit in spec),
        family_assessments=tuple(
            EvidenceFamilyAssessment(
                mcu_id=f"mcu_{unit}",
                evidence_family=EvidenceFamily.SCHOLARLY,
                applicability=FamilyApplicability.APPLICABLE,
                rationale="scholarly",
            )
            for unit in spec
        ),
        intents=tuple(intents),
    )


def plan_order_actions(research: ResearchPlan) -> list[ResearchAction]:
    return [
        ResearchAction(
            action_type="RETRIEVE",
            mcu_id=q.mcu_id,
            evidence_family=q.evidence_family,
            strategy=RetrievalStrategy.LEXICAL,
            provider_name=name,
            query_id=q.query_id,
            rationale="screen",
        )
        for q in research.intents
        for name in PROVIDERS
    ]


D, F, M = QueryFamily.DIRECT_CANONICAL, QueryFamily.FUNCTIONAL, QueryFamily.MECHANISM


def test_tag_is_versioned():
    assert UNIT_ROUND_ROBIN_V1 == "unit-round-robin-v1"


def test_units_are_interleaved_query_by_query_with_provider_order_kept():
    research = plan({"a": [D, F, M], "b": [D], "c": [D, F]})
    ordered = round_robin_actions(research, plan_order_actions(research))
    assert [(a.query_id, a.provider_name) for a in ordered] == [
        ("qry_a_0", "openalex"),
        ("qry_a_0", "crossref"),
        ("qry_b_0", "openalex"),
        ("qry_b_0", "crossref"),
        ("qry_c_0", "openalex"),
        ("qry_c_0", "crossref"),
        ("qry_a_1", "openalex"),
        ("qry_a_1", "crossref"),
        ("qry_c_1", "openalex"),
        ("qry_c_1", "crossref"),
        ("qry_a_2", "openalex"),
        ("qry_a_2", "crossref"),
    ]


def test_first_query_of_each_query_family_comes_before_repeats_within_a_unit():
    research = plan({"a": [D, D, F, M]})
    ordered = round_robin_actions(research, plan_order_actions(research))
    assert [a.query_id for a in ordered[::2]] == ["qry_a_0", "qry_a_2", "qry_a_3", "qry_a_1"]


def test_order_is_a_permutation_and_independent_of_input_order():
    research = plan({"a": [D, F], "b": [D, D, F], "c": [M]})
    actions = plan_order_actions(research)
    ordered = round_robin_actions(research, actions)
    assert sorted(a.model_dump_json() for a in ordered) == sorted(
        a.model_dump_json() for a in actions
    )
    # Unit order comes from the plan's MCU order, not the arrival order of actions.
    assert round_robin_actions(research, list(reversed(actions)))[0].query_id == "qry_a_0"
    assert [a.mcu_id for a in round_robin_actions(research, actions)[:6:2]] == [
        "mcu_a",
        "mcu_b",
        "mcu_c",
    ]


@pytest.mark.parametrize(
    ("documents", "actions", "expected"),
    [(12, 100, 1), (12, 10, 1), (12, 4, 3), (12, 1, 12), (5, 2, 2), (0, 5, 0), (None, 5, None)],
)
def test_fair_page_size(documents, actions, expected):
    assert fair_page_size(documents, actions) == expected


@pytest.mark.parametrize("documents", range(0, 31))
@pytest.mark.parametrize("actions", range(1, 41))
def test_worst_case_full_pages_still_run_min_of_documents_and_actions(documents, actions):
    # Adversarial provider: every request returns its full page. The guarantee is
    # exactly: at least min(D, A) initial requests run, and no request takes more
    # than max(1, D_remaining // A_remaining). (Once D_remaining < A_remaining, a
    # one-document page can take the last document; that is within the bound.)
    remaining, executed = documents, 0
    for pending in range(actions, 0, -1):
        if remaining == 0:
            break
        page = fair_page_size(remaining, pending)
        assert page == max(1, remaining // pending)
        assert page is not None and 1 <= page <= remaining
        remaining -= page
        executed += 1
    assert executed >= min(documents, actions)
