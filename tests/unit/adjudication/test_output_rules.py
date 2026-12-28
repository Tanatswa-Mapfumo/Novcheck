"""The stated output rules stay in step with the unchanged Phase 7 validators."""

import ast
from pathlib import Path
from typing import Any, cast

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
        "Rebuttal disputes differ from the selected dispute IDs",
        "Case context and Phase 6 view differ",
        "Case packet identity differs from bound world-state",
        "Case target universe differs from sealed input topology",
        "Decisive basis was omitted from the displayed packet content",
        "Unknown packet target",
        "max_chars must be nonnegative",
        "Gate A target is absent from the sealed packet",
        # ADR-117: a re-adjudication's scope, built by the system, never by a model.
        "Disagreement scope is not bound to this packet's graph",
        "Disagreement scope names an unknown the sealed idea does not state",
        # ADR-117 correction: the same system-built scope.
        "Disagreement scope gives ids to an item whose reach takes none",
        "Disagreement scope names a combination the item's text does not",
        # ADR-121: a run's own scope is sealed by the system, never by a model.
        "The sealed packet already carries a disagreement scope",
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
from novelty_harness.adjudication.prompts import (  # noqa: E402
    JUDGE_BASIS_SENTENCE_V5,
    JUDGE_BASIS_SENTENCE_V6,
    JUDGE_COUNTERFACTUAL_EMPTY_SENTENCE,
    JUDGE_COUNTERFACTUAL_SENTENCE_V5,
    JUDGE_COUNTERFACTUAL_SENTENCE_V6,
    JUDGE_GATES_SEPARATE_SENTENCE,
    JUDGE_GATES_SHARED_SENTENCE,
    JUDGE_INSTRUCTION_V6,
    JUDGE_INSTRUCTION_V7,
    REBUTTAL_SCOPE_SENTENCE,
)

V5_INSTRUCTIONS: dict[RuleRole, str] = {
    "PROSECUTION": prompts.PROSECUTOR_INSTRUCTION_V5,
    "DEFENSE": prompts.DEFENDER_INSTRUCTION_V5,
    "REBUTTAL": prompts.REBUTTAL_INSTRUCTION_V5,
    "JUDGE": prompts.JUDGE_INSTRUCTION_V5,
}


def _raised_literals(
    modules: tuple[str, ...] = VALIDATOR_MODULES, error: str = "ValueError"
) -> set[str]:
    found: set[str] = set()
    for relative in modules:
        for node in ast.walk(ast.parse((SRC / relative).read_text())):
            if (
                isinstance(node, ast.Raise)
                and isinstance(node.exc, ast.Call)
                and isinstance(node.exc.func, ast.Name)
                and node.exc.func.id == error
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
    # And every stated message is still raised by some validator or store check.
    store = _raised_literals(("evidence/graph/phase7_store.py",), "Phase7AuthorityError")
    assert set(RULE_OF_MESSAGE) <= literals | store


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


def test_judge_v6_gives_each_gate_field_its_own_values() -> None:
    """ADR-100: on 19 Dec a judge answered proposed_gate_c "UNRESOLVED", offered by the
    v5 sentence shared by both gate fields. v6 differs from v5 only in that sentence
    (listing exactly each field's schema values) and in the counterfactual sentence,
    which points to the counterfactual_choices block."""
    from novelty_harness.adjudication.judge import JudgeFinding

    v5 = V5_INSTRUCTIONS["JUDGE"]
    assert v5.count(JUDGE_GATES_SHARED_SENTENCE) == 1
    assert JUDGE_INSTRUCTION_V6 == v5.replace(
        JUDGE_GATES_SHARED_SENTENCE, JUDGE_GATES_SEPARATE_SENTENCE
    ).replace(
        JUDGE_COUNTERFACTUAL_SENTENCE_V5,
        JUDGE_COUNTERFACTUAL_SENTENCE_V6 + JUDGE_COUNTERFACTUAL_EMPTY_SENTENCE,
    ).replace(JUDGE_BASIS_SENTENCE_V5, JUDGE_BASIS_SENTENCE_V6)
    assert "use DISPUTED, UNASSESSABLE or UNRESOLVED" not in JUDGE_INSTRUCTION_V6
    schema = JudgeFinding.model_json_schema()
    for field in ("proposed_gate_c", "proposed_gate_d"):
        (choice,) = [c for c in schema["properties"][field]["anyOf"] if "enum" in c]
        listed = JUDGE_GATES_SEPARATE_SENTENCE.split(f"{field} takes only ")[1].split(" or null")[0]
        assert set(listed.replace(" or ", ", ").split(", ")) == set(choice["enum"]), field
    v5_method = PHASE7_METHODS.lookup("JUDGE_RUN", "p7-judge-rubric-v5")
    assert v5_method is not None and v5_method.instruction == v5  # stays registered


def test_compact_set_uses_the_v5_methods_on_the_same_rule_set() -> None:
    expected = {
        "PROSECUTION_CASE": ("p7-prosecutor-v5", V5_INSTRUCTIONS["PROSECUTION"]),
        "DEFENSE_CASE": ("p7-defender-v5", V5_INSTRUCTIONS["DEFENSE"]),
        # ADR-091: v6 keeps v5's instruction; the request shows the dispute arguments.
        # Rebuttal v7 switch: v5's text plus the rebuttal_scope sentence.
        "REBUTTAL": ("p7-rebuttal-v7", V5_INSTRUCTIONS["REBUTTAL"] + REBUTTAL_SCOPE_SENTENCE),
        # ADR-100: v6 is v5 with the judge-gates sentence split per field.
        # ADR-101 switch: v7 names the counterfactual by number.
        "JUDGE_RUN": ("p7-judge-rubric-v7", JUDGE_INSTRUCTION_V7),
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
    v5 = PHASE7_METHODS.lookup("REBUTTAL", "p7-rebuttal-v5")
    v6 = PHASE7_METHODS.lookup("REBUTTAL", "p7-rebuttal-v6")
    assert v5 is not None and v6 is not None and v5.instruction_hash == v6.instruction_hash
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


def _renamed(item: dict[str, Any], role: str) -> dict[str, Any]:
    """``item`` with every need_id and request_id prefixed as the need-gap-ids rule asks."""
    target = item["target_id"]
    needs = [
        n | {"need_id": f"{role}-{target}-need-{i}"}
        for i, n in enumerate(item.get("input_needs", []), start=1)
    ]
    gaps = [
        g | {"request_id": f"{role}-{target}-gap-{i}"}
        for i, g in enumerate(item.get("research_gaps", []), start=1)
    ]
    return item | {
        "input_needs": needs,
        "input_need_ids": [n["need_id"] for n in needs],
        "research_gaps": gaps,
        "research_gap_ids": [g["request_id"] for g in gaps],
    }


def _defense_8d2b() -> dict[str, Any]:
    """Run 11's defense item for the comparison-free target 8d2b (a gate B gap), as v5
    with UNRESOLVED points (ADR-065) and one input need added."""
    from tests.fixtures.run11_replay import DEFENSE
    from tests.unit.adjudication.test_phase7_adr065_rules import T_8D2B, _items, _with

    item = _with(_items(DEFENSE)[T_8D2B], "points", {"disposition": "UNRESOLVED"})
    scope = {k: item[k] for k in SCOPE_KEYS}
    need = scope | {
        "need_id": "n1",
        "reason": "The claimed part is not described.",
        "missing_input_fields": ["mechanism"],
        "resolution_requirement": "State the part.",
    }
    return item | {
        "prompt_version": "p7-defender-v5",
        "input_needs": [need],
        "input_need_ids": ["n1"],
    }


SCOPE_KEYS = ("assessment_id", "assessment_context_id", "phase6_snapshot_id", "target_id")


def test_role_and_target_prefixed_ids_pass_and_the_guard_ignores_ids() -> None:
    """Review point 2: IDs are free text (no length or pattern check), and the retry
    guard compares need target and gate and gap target, gap_type and stage, never IDs.
    8d2b's target_id is as long as the longest run 11 target_id."""
    from novelty_harness.adjudication.reask_guard import batch_guard, role_comparison_ids
    from novelty_harness.adjudication.roles import DefenseCase, validate_defense_case
    from tests.unit.adjudication.test_compact_display_fidelity import run11_packet
    from tests.unit.adjudication.test_phase7_adr065_rules import T_8D2B

    packet = run11_packet()
    assert len(T_8D2B) == max(len(target) for target in packet.target_ids)
    plain = _defense_8d2b()
    item = _renamed(plain, "defense")
    assert item["research_gap_ids"] == [f"defense-{T_8D2B}-gap-1"]
    assert item["input_need_ids"] == [f"defense-{T_8D2B}-need-1"]
    case = DefenseCase.model_validate(item)
    assert validate_defense_case(case, packet) == case
    guard = batch_guard((T_8D2B,), prosecution=False, held=role_comparison_ids(packet))
    before = guard.facts({"items": [plain]})
    assert before is not None and before == guard.facts({"items": [item]})


def test_a_gate_c_gap_on_a_comparison_free_target_passes_the_checks() -> None:
    """Review point 3: no check refuses gate C without a linked comparison; v5 still
    asks for gate B there, since C means a comparison of the target stays unresolved."""
    from novelty_harness.adjudication.roles import DefenseCase, validate_defense_case
    from tests.unit.adjudication.test_compact_display_fidelity import run11_packet

    item = _defense_8d2b()
    gaps = cast(list[dict[str, Any]], item["research_gaps"])
    assert [g["material_gate"] for g in gaps] == ["B"] and not gaps[0]["linked_comparison_ids"]
    item = item | {"research_gaps": [g | {"material_gate": "C"} for g in gaps]}
    case = DefenseCase.model_validate(item)
    assert validate_defense_case(case, run11_packet()) == case
    assert "with gate B" in rules_section("DEFENSE")


def test_only_the_stated_rules_batch_methods_name_a_shared_rule() -> None:
    from novelty_harness.adjudication.batch_models import (
        RoleBatchAttemptOutcomeV1,
        RoleBatchConfigurationV1,
    )
    from novelty_harness.adjudication.batch_prompts import SCHEMA_RULE, rejected_rule
    from tests.fixtures.run11_replay import ATTEMPT_ONE
    from tests.unit.adjudication.test_compact_display_fidelity import run11_packet
    from tests.unit.adjudication.test_phase7_adr065_rules import COMPACT, _items

    items = list(_items(ATTEMPT_ONE).values())
    # Two items break one schema rule the same way: Gate D without a reference.
    for item in items[:2]:
        item["research_gaps"] = [
            g | {"material_gate": "D", "missing_prior_art_reference": None}
            for g in item["research_gaps"]
        ] or item["research_gaps"]
    broken = [i for i in items if any(g["material_gate"] == "D" for g in i["research_gaps"])]
    assert len(broken) >= 2
    packet = run11_packet()
    for version, item_version, expected in (
        ("p7-batch-prosecution-v4", "p7-prosecutor-v5", RULE),
        ("p7-batch-prosecution-v3", "p7-prosecutor-v4", SCHEMA_RULE),
    ):
        configuration = RoleBatchConfigurationV1.model_construct(
            role="PROSECUTION", prompt_version=version, configuration=COMPACT
        )
        response = {"items": [i | {"prompt_version": item_version} for i in items]}
        outcome = RoleBatchAttemptOutcomeV1.model_construct(response=response)
        assert rejected_rule(configuration, packet, outcome) == expected


@pytest.mark.parametrize("version", ["p7-defender-v4", "p7-defender-v5"])
def test_both_compact_versions_refuse_a_concession_on_a_comparison_free_target(
    version: str,
) -> None:
    from novelty_harness.adjudication.method_registry import PHASE7_METHODS, Phase7MethodRegistry
    from novelty_harness.adjudication.roles import validate_defense_case
    from tests.fixtures.phase7_method_registry import substituted
    from tests.fixtures.run11_replay import DEFENSE
    from tests.unit.adjudication.test_compact_display_fidelity import run11_packet
    from tests.unit.adjudication.test_phase7_adr065_rules import (
        ADR065_REGISTRY,
        NONE_POINT,
        T_8D2B,
        _defense,
    )

    registry: Phase7MethodRegistry = ADR065_REGISTRY if version.endswith("v4") else PHASE7_METHODS
    with substituted(registry):
        case = _defense(DEFENSE, T_8D2B, version, disposition="CONCESSION")
        with pytest.raises(ValueError) as caught:
            validate_defense_case(case, run11_packet())
    assert str(caught.value) == NONE_POINT


@pytest.mark.parametrize("version", ["p7-prosecutor-v4", "p7-prosecutor-v5"])
def test_both_compact_versions_refuse_an_uncited_direct(version: str) -> None:
    from novelty_harness.adjudication.method_registry import PHASE7_METHODS, Phase7MethodRegistry
    from novelty_harness.adjudication.roles import validate_prosecution_case
    from tests.fixtures.phase7_method_registry import substituted
    from tests.fixtures.run11_replay import ATTEMPT_TWO
    from tests.unit.adjudication.test_compact_display_fidelity import run11_packet
    from tests.unit.adjudication.test_phase7_adr065_rules import (
        ADR065_REGISTRY,
        T_0279,
        UNCITED_DIRECT,
        _prosecution,
    )

    registry: Phase7MethodRegistry = ADR065_REGISTRY if version.endswith("v4") else PHASE7_METHODS
    empty: list[str] = []
    with substituted(registry):
        case = _prosecution(
            ATTEMPT_TWO,
            T_0279,
            version,
            comparison_ids=empty,
            source_ids=empty,
            source_version_ids=empty,
            passage_ids=empty,
            graph_relation_ids=empty,
        )
        with pytest.raises(ValueError) as caught:
            validate_prosecution_case(case, run11_packet())
    assert str(caught.value) == UNCITED_DIRECT
