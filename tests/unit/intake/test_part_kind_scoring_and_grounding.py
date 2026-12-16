"""ADR-071 over-reach set: scorer and grounding tests only.

These feed stub answers, so they cannot show whether the v2 prompt floods ordinary
ideas with unknowns. That stays unmeasured until the paid check (ADR-071).
"""

import json
import re
from datetime import date
from pathlib import Path

import pytest

from novelty_harness.domain.assessment import AssessmentRequest
from novelty_harness.domain.part_kinds import part_kind_unknowns, part_named_in
from novelty_harness.evaluation.part_kinds import score_part_kind_answer
from novelty_harness.intake.normalization import FaithfulIdeaNormalizer
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.phase2 import RecordedLLM, normalization_draft

FIXTURES = Path(__file__).parents[2] / "fixtures" / "part_kind"
IDEAS = json.loads((FIXTURES / "overreach_ideas.json").read_text())["ideas"]
BY_ID = {idea["id"]: idea for idea in IDEAS}


def sentence(part: str) -> str:
    return f"The kind of {part} is not stated."


async def normalize(text: str, unknowns: list[str]):
    answer = normalization_draft(prompt_version="normalization-v2", explicit_unknowns=unknowns)
    normalizer = FaithfulIdeaNormalizer(
        SemanticRunner(RecordedLLM({"normalize_idea": answer})), intake_prompts="intake-v2"
    )
    request = AssessmentRequest(idea_id="idea_overreach", input_text=text, as_of=date(2026, 12, 1))
    return await normalizer.normalize_result(request)


def test_set_is_small_balanced_and_free_of_both_fixture_ideas_words():
    words = json.loads((FIXTURES / "contamination_words.json").read_text())
    banned = {
        w for key in ("reference_idea", "magnet_idea", "close_neighbours") for w in words[key]
    }
    assert 8 <= len(IDEAS) <= 12
    groups = [idea["group"] for idea in IDEAS]
    assert {g: groups.count(g) >= 3 for g in set(groups)} == {
        "names_kind": True,
        "kind_matters": True,
        "kind_irrelevant": True,
    }
    for idea in IDEAS:
        found = {w.casefold() for w in re.findall(r"[A-Za-z]+", idea["text"])}
        found |= {w[:-1] for w in found if w.endswith("s")}
        assert not found & banned, idea["id"]
        assert bool(idea["expected_parts"]) == (idea["group"] == "kind_matters")
        assert all(part_named_in(p, idea["text"]) for p in idea["expected_parts"])


@pytest.mark.parametrize("idea_id", sorted(BY_ID))
async def test_expected_answer_passes_grounding_and_scores_clean(idea_id):
    idea = BY_ID[idea_id]
    unknowns = [sentence(p) for p in idea["expected_parts"]]
    result = await normalize(idea["text"], unknowns)
    recorded = part_kind_unknowns(result.cir)
    assert recorded == tuple(unknowns)
    assert score_part_kind_answer(idea_id, idea["expected_parts"], recorded).clean


@pytest.mark.parametrize("idea_id", sorted(BY_ID))
async def test_a_kind_or_part_not_in_the_users_words_is_dropped_not_recorded(idea_id):
    text = BY_ID[idea_id]["text"]
    unknowns = [sentence("widget"), sentence("thermoplastic resin")]
    assert not any(part_named_in(u[12:-15], text) for u in unknowns)
    result = await normalize(text, unknowns)
    assert part_kind_unknowns(result.cir) == ()
    assert not set(unknowns) & set(result.cir.unknowns)  # dropped, run not aborted


def test_scorer_counts_misses_and_over_reach_and_ignores_other_unknowns():
    named = BY_ID["named-02"]
    flood = [sentence("coating"), sentence("cutting board"), "Problem unspecified."]
    score = score_part_kind_answer(named["id"], named["expected_parts"], flood)
    assert score.over_reach == ("coating", "cutting board") and not score.missed
    matters = BY_ID["general-matters-01"]
    assert score_part_kind_answer(matters["id"], matters["expected_parts"], []).missed == (
        "enzyme",
    )
    assert score_part_kind_answer(
        matters["id"], matters["expected_parts"], [sentence("Enzyme")]
    ).clean
