"""Phase 7 role/judge prompts v3 state the identity rules the native validators enforce.

Validators: roles._validate_citations (comparison_ids are packet classification_id
values of the target), roles/_validate_scope and nested scope checks (assessment_id,
assessment_context_id, phase6_snapshot_id, target_id), needs.validate_proposed_needs
(need/gap ID lists equal the typed proposals in the same order), and
judge.validate_judge_finding (disjoint accepted/rejected/uncertain groups,
phase6_basis_ids from the target packet, nearest_comparison_id within the basis).
"""

from novelty_harness.adjudication import prompts
from novelty_harness.adjudication.batch_prompts import batch_method
from novelty_harness.adjudication.roles import DefenseCase, ProsecutionCase


def test_role_and_judge_prompt_versions_are_v3():
    assert prompts.PROSECUTOR_PROMPT_VERSION == "p7-prosecutor-v3"
    assert prompts.DEFENDER_PROMPT_VERSION == "p7-defender-v3"
    assert prompts.REBUTTAL_PROMPT_VERSION == "p7-rebuttal-v3"
    assert prompts.JUDGE_RUBRIC_VERSION == "p7-judge-rubric-v3"


def test_batch_methods_carry_a_new_version_for_the_changed_role_instructions():
    assert batch_method("PROSECUTION")[1] == "p7-batch-prosecution-v2"
    assert batch_method("DEFENSE")[1] == "p7-batch-defense-v2"


def test_role_case_defaults_follow_the_current_prompt_versions():
    assert ProsecutionCase.model_fields["prompt_version"].default == (
        prompts.PROSECUTOR_PROMPT_VERSION
    )
    assert DefenseCase.model_fields["prompt_version"].default == prompts.DEFENDER_PROMPT_VERSION


def test_every_role_instruction_states_the_identity_rules():
    for instruction in (
        prompts.PROSECUTOR_INSTRUCTION,
        prompts.DEFENDER_INSTRUCTION,
        prompts.REBUTTAL_INSTRUCTION,
        prompts.JUDGE_INSTRUCTION,
        batch_method("PROSECUTION")[2],
        batch_method("DEFENSE")[2],
    ):
        assert "comparison_ids are classification_id values" in instruction
        for field in ("assessment_id", "assessment_context_id", "phase6_snapshot_id", "target_id"):
            assert field in instruction
        assert "same order" in instruction
        assert "input_need_ids" in instruction and "research_gap_ids" in instruction


def test_judge_instruction_states_group_basis_and_counterfactual_rules():
    judge = prompts.JUDGE_INSTRUCTION
    assert "accepted_challenge_ids" in judge
    assert "rejected_challenge_ids" in judge
    assert "uncertain_challenge_ids" in judge
    assert "at most one" in judge
    assert "phase6_basis_ids" in judge and "classification_id" in judge
    assert "nearest_comparison_id" in judge
