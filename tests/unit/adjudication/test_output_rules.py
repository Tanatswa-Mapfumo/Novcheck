"""The stated output rules stay in step with the unchanged Phase 7 validators."""

import ast
from pathlib import Path

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError, model_validator

from novelty_harness.adjudication import prompts
from novelty_harness.adjudication.batch_prompts import (
    ALLOWED_RULES,
    NAMED_RULE_KEEP_VERSIONS,
    shared_value_error,
)
from novelty_harness.adjudication.method_registry import (
    COMPACT_METHOD_SET,
    PHASE7_METHODS,
    VALIDATORS_V2,
    current_method,
)
from novelty_harness.adjudication.output_rules import (
    NOT_MODEL_FACING,
    OUTPUT_RULES,
    RULE_OF_MESSAGE,
    RULE_ROLES,
    RuleRole,
    rules_for,
    rules_section,
)
from novelty_harness.adjudication.rejection_messages import PHASE7_MESSAGES

SRC = Path(__file__).resolve().parents[3] / "src" / "novelty_harness"
# Every module whose ValueError text a Phase 7 role answer can reach.
VALIDATOR_MODULES = (
    "adjudication/roles.py",
    "adjudication/needs.py",
    "adjudication/judge.py",
    "adjudication/counterfactual.py",
    "adjudication/gates.py",
    "adjudication/batch_prompts.py",
    "adjudication/batch_models.py",
    "adjudication/packet.py",
    "application/phase7_model_adapter.py",
)
# Literals of those modules that guard sealed system inputs, never a model answer.
SYSTEM_INPUT_LITERALS = frozenset(
    {
        "Case context and Phase 6 view differ",
        "Case packet identity differs from bound world-state",
        "Case target universe differs from sealed input topology",
        "Decisive basis was omitted from the displayed packet content",
        "Unknown packet target",
        "max_chars must be nonnegative",
        "Gate A target is absent from the sealed packet",
        "Gate B target is absent from the sealed packet",
        "Gate C target is absent from the sealed packet",
        "GUARD_REJECTED requires a rejected outcome and its difference",
        "checkpoint requires the complete ordered reservation prefix",
        "Selected role target is absent from the complete packet",
        "Semantic model configuration changed during execution",
        "Semantic invocation audit is missing",
        "Phase 7 role method output schema is not known",
        "Judge order or rubric differs from configured Phase 7 protocol",
        "Judge needs two distinct argument records",
    }
)
V5_INSTRUCTIONS: dict[RuleRole, str] = {
    "PROSECUTION": prompts.PROSECUTOR_INSTRUCTION_V5,
    "DEFENSE": prompts.DEFENDER_INSTRUCTION_V5,
    "REBUTTAL": prompts.REBUTTAL_INSTRUCTION_V5,
    "JUDGE": prompts.JUDGE_INSTRUCTION_V5,
}


def _raised_literals() -> set[str]:
    found: set[str] = set()
    for relative in VALIDATOR_MODULES:
        for node in ast.walk(ast.parse((SRC / relative).read_text())):
            if (
                isinstance(node, ast.Raise)
                and isinstance(node.exc, ast.Call)
                and isinstance(node.exc.func, ast.Name)
                and node.exc.func.id == "ValueError"
                and node.exc.args
                and isinstance(node.exc.args[0], ast.Constant)
                and isinstance(node.exc.args[0].value, str)
            ):
                found.add(node.exc.args[0].value)
    return found


def test_every_phase7_message_is_stated_or_not_model_facing_once() -> None:
    stated = [message for rule in OUTPUT_RULES for message in rule.messages]
    assert len(stated) == len(set(stated))
    assert not set(stated) & NOT_MODEL_FACING
    assert PHASE7_MESSAGES <= set(stated) | NOT_MODEL_FACING
    assert NOT_MODEL_FACING <= PHASE7_MESSAGES


def test_every_validator_literal_is_classified() -> None:
    literals = _raised_literals()
    unclassified = literals - set(RULE_OF_MESSAGE) - NOT_MODEL_FACING - SYSTEM_INPUT_LITERALS
    assert unclassified == set()
    # And every stated message is still raised by some validator.
    assert set(RULE_OF_MESSAGE) <= literals


def test_rule_ids_are_unique_and_every_role_has_rules() -> None:
    assert len({rule.rule_id for rule in OUTPUT_RULES}) == len(OUTPUT_RULES)
    for role in RULE_ROLES:
        assert rules_for(role)


@pytest.mark.parametrize("role", RULE_ROLES)
def test_v5_prompt_states_each_rule_of_its_role(role: RuleRole) -> None:
    instruction = V5_INSTRUCTIONS[role]
    assert rules_section(role) in instruction
    for rule in OUTPUT_RULES:
        assert (rule.text in instruction) == (role in rule.roles)


def test_v5_drops_the_gate_d_access_invitation() -> None:
    for instruction in V5_INSTRUCTIONS.values():
        assert "A Gate D ACCESS basis may still name" not in instruction
        assert "evidence-dependent D" not in instruction
        assert "When that line says none, no Gate D gap is possible." in instruction


def test_compact_set_uses_the_v5_methods_on_the_same_rule_set() -> None:
    expected = {
        "PROSECUTION_CASE": ("p7-prosecutor-v5", V5_INSTRUCTIONS["PROSECUTION"]),
        "DEFENSE_CASE": ("p7-defender-v5", V5_INSTRUCTIONS["DEFENSE"]),
        "REBUTTAL": ("p7-rebuttal-v5", V5_INSTRUCTIONS["REBUTTAL"]),
        "JUDGE_RUN": ("p7-judge-rubric-v5", V5_INSTRUCTIONS["JUDGE"]),
        "BATCH_PROSECUTION": ("p7-batch-prosecution-v4", V5_INSTRUCTIONS["PROSECUTION"]),
        "BATCH_DEFENSE": ("p7-batch-defense-v4", V5_INSTRUCTIONS["DEFENSE"]),
    }
    for role, (version, instruction) in expected.items():
        method = current_method(role, COMPACT_METHOD_SET)
        assert method.version == version
        assert method.instruction.startswith(instruction)
        assert method.rule_set_id == VALIDATORS_V2
    # v4 stays registered so frozen records re-verify.
    assert PHASE7_METHODS.lookup("PROSECUTION_CASE", "p7-prosecutor-v4") is not None
    assert PHASE7_METHODS.lookup("BATCH_DEFENSE", "p7-batch-defense-v3") is not None
    assert NAMED_RULE_KEEP_VERSIONS == {
        current_method("BATCH_PROSECUTION", COMPACT_METHOD_SET).version,
        current_method("BATCH_DEFENSE", COMPACT_METHOD_SET).version,
    }


RULE = "Gate D research needs a missing prior-art reference"
OTHER = "Proposed need/gap IDs must be unique"


class _Row(BaseModel):
    text: str

    @model_validator(mode="after")
    def reject(self) -> "_Row":
        raise ValueError(self.text)


def _error(*texts: str) -> ValidationError:
    with pytest.raises(ValidationError) as caught:
        TypeAdapter(list[_Row]).validate_python([{"text": text} for text in texts])
    return caught.value


def test_shared_message_names_the_rule() -> None:
    assert shared_value_error(_error(RULE, RULE, RULE)) == RULE
    assert RULE in ALLOWED_RULES


def test_mixed_or_unknown_messages_stay_unnamed() -> None:
    assert shared_value_error(_error(RULE, OTHER)) is None
    assert shared_value_error(_error("model text", "model text")) is None
    with pytest.raises(ValidationError) as caught:
        TypeAdapter(list[int]).validate_python(["a", "b"])
    assert shared_value_error(caught.value) is None


def test_v5_records_keep_the_adr065_rules() -> None:
    """v5 is the same rule set as v4: a v5 record is held to the ADR-065 rules."""
    from novelty_harness.adjudication.roles import validate_prosecution_case
    from tests.fixtures.run11_replay import ATTEMPT_ONE
    from tests.unit.adjudication.test_compact_display_fidelity import run11_packet
    from tests.unit.adjudication.test_phase7_adr065_rules import (
        NONE_CHALLENGE,
        T_8D2B,
        _prosecution,
    )

    case = _prosecution(ATTEMPT_ONE, T_8D2B, "p7-prosecutor-v5")
    with pytest.raises(ValueError) as caught:
        validate_prosecution_case(case, run11_packet())
    assert str(caught.value) == NONE_CHALLENGE


def test_only_the_stated_rules_batch_methods_add_the_keep_sentence() -> None:
    from novelty_harness.adjudication.batch_models import RoleBatchConfigurationV1
    from novelty_harness.adjudication.batch_prompts import NAMED_RULE_KEEP, batch_instruction
    from tests.unit.adjudication.test_compact_display_fidelity import run11_packet
    from tests.unit.adjudication.test_phase7_adr065_rules import COMPACT

    packet = run11_packet()
    for version, keeps in (("p7-batch-prosecution-v4", True), ("p7-batch-prosecution-v3", False)):
        configuration = RoleBatchConfigurationV1.model_construct(
            role="PROSECUTION", prompt_version=version, configuration=COMPACT
        )
        text = batch_instruction(configuration, packet, 2, RULE)
        assert ("Rejected rule: " + RULE + ".") in text
        assert (NAMED_RULE_KEEP in text) == keeps
        assert NAMED_RULE_KEEP not in batch_instruction(configuration, packet, 1)
