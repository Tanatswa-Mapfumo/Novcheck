"""ADR-065 rules (p7-validators-v2) and the compact-role-display-v1 method set.

The new versions are selected only by the compact display projection. Today's
versions, texts, response models, schema hashes and request bytes are unchanged, and
records are validated under the rule set of their own stored version.

Every case here is run 11's real packet and real saved answers (``tests/fixtures``),
with only the fields named in each test changed.
"""

import json
from collections.abc import Callable
from typing import Any

import pytest

from novelty_harness.adjudication import prompts
from novelty_harness.adjudication.batch_models import (
    BatchDefenseResponseV1,
    BatchDefenseResponseV3,
    BatchProsecutionResponseV1,
    BatchProsecutionResponseV3,
    RoleBatchConfigurationV1,
)
from novelty_harness.adjudication.batch_prompts import (
    batch_method,
    batch_method_for,
    batch_method_set,
    role_batch_request,
    validate_role_batch_response,
)
from novelty_harness.adjudication.compact_display import render_compact_display
from novelty_harness.adjudication.execution import validate_semantic_configuration
from novelty_harness.adjudication.method_registry import (
    PHASE7_METHODS,
    Phase7MethodRegistry,
    current_method,
    method_set_for_projection,
)
from novelty_harness.adjudication.models import SemanticConfiguration
from novelty_harness.adjudication.packet import AdjudicationCasePacket
from novelty_harness.adjudication.rejection_messages import PHASE7_MESSAGES
from novelty_harness.adjudication.roles import (
    DefenseCase,
    DefenseCaseV4,
    ProsecutionCase,
    ProsecutionCaseV4,
    validate_defense_case,
    validate_prosecution_case,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.fixtures.phase7_method_registry import SHIPPED, substituted
from tests.fixtures.run11_replay import ATTEMPT_ONE, ATTEMPT_TWO, DEFENSE, saved_answers
from tests.unit.adjudication.test_compact_display_fidelity import (
    RULE_TEXT_ALLOWANCE,
    RUN11_CONFIGURATION,
    RUN11_PROSECUTION_REQUEST_HASH,
    RUN11_TARGET_IDS,
    run11_packet,
)

T_8D2B = "mcu_ref_8d2b27c32a9bd578d48831e315c678c9"  # comparisons=NONE in run 11
T_COMB = "mcu_comb_bfa46c7a41019798eefd124d"  # comparisons=NONE in run 11
T_0279 = "mcu_ref_0279bc48f0f83840d4526e2a6b8b5cd3"  # one committed comparison
SRC_9CF7 = "src_9cf7eec7b455ba470ce6617c41a6ea6e8b1bef059ce91e71e1533c1f1cd9d0f8"

NONE_CHALLENGE = "A target without a packet comparison permits only an unresolved challenge"
NONE_POINT = "A target without a packet comparison permits only an unresolved defense point"
UNCITED_DIRECT = "A direct challenge must cite exactly one packet comparison"
COMPACT: dict[str, Any] = {
    "provider": "deepseek",
    "config": {
        **RUN11_CONFIGURATION["config"],
        "metadata": {
            "batch_packet_projection": "compact-role-display-v1",
            "batch_recovery_note": "named-rule-v1",
        },
    },
}


@pytest.fixture(scope="module")
def packet() -> AdjudicationCasePacket:
    return run11_packet()


# The compact set as ADR-065 shipped it (v4 / batch-v3). The stated-rules versions
# (p7-*-v5 / batch-v4) are now current there, on the same rule set; they are covered
# by test_output_rules.py. These tests keep pinning the ADR-065 methods as new work.
ADR065_SET = {
    "PROSECUTION_CASE": "p7-prosecutor-v4",
    "DEFENSE_CASE": "p7-defender-v4",
    "REBUTTAL": "p7-rebuttal-v4",
    "JUDGE_RUN": "p7-judge-rubric-v4",
    "BATCH_PROSECUTION": "p7-batch-prosecution-v3",
    "BATCH_DEFENSE": "p7-batch-defense-v3",
}
ADR065_REGISTRY = Phase7MethodRegistry(
    SHIPPED.methods, SHIPPED.current_versions, {"compact-role-display-v1": ADR065_SET}
)


@pytest.fixture(autouse=True)
def _adr065_set_current():
    with substituted(ADR065_REGISTRY):
        yield


def _items(index: int) -> dict[str, dict[str, Any]]:
    data = json.loads(saved_answers()[index].raw_text)
    return {item["target_id"]: item for item in data["items"]}


def _prosecution(index: int, target: str, version: str, **changes: Any) -> ProsecutionCase:
    item = _items(index)[target] | {"prompt_version": version}
    return ProsecutionCase.model_validate(_with(item, "challenges", changes))


def _defense(index: int, target: str, version: str, **changes: Any) -> DefenseCase:
    item = _items(index)[target] | {"prompt_version": version}
    return DefenseCase.model_validate(_with(item, "points", changes))


def _with(item: dict[str, Any], rows: str, changes: dict[str, Any]) -> dict[str, Any]:
    return item | {rows: [row | changes for row in item[rows]]}


def _rejects(check: Callable[[], object], message: str) -> None:
    with pytest.raises(ValueError) as caught:
        check()
    assert str(caught.value) == message


# --- registry: two method sets, today's set unchanged --------------------------------


def test_compact_set_holds_the_new_versions_and_default_is_today():
    assert dict(PHASE7_METHODS.method_sets["compact-role-display-v1"]) == {
        "PROSECUTION_CASE": "p7-prosecutor-v5",
        "DEFENSE_CASE": "p7-defender-v5",
        "REBUTTAL": "p7-rebuttal-v6",
        "JUDGE_RUN": "p7-judge-rubric-v7",
        "BATCH_PROSECUTION": "p7-batch-prosecution-v4",
        "BATCH_DEFENSE": "p7-batch-defense-v4",
    }
    for role, version in ADR065_SET.items():
        assert PHASE7_METHODS.lookup(role, version) is not None  # v4 still reverifies
    assert dict(PHASE7_METHODS.method_sets["default"]) == dict(PHASE7_METHODS.current_versions)
    assert PHASE7_METHODS.current_versions["BATCH_PROSECUTION"] == "p7-batch-prosecution-v2"
    for version in PHASE7_METHODS.method_sets["compact-role-display-v1"].values():
        assert any(
            m.version == version and m.rule_set_id == "p7-validators-v2"
            for m in PHASE7_METHODS.methods
        )


def test_new_entries_are_pinned_to_their_texts_and_models():
    expected = {
        "PROSECUTION_CASE": (
            prompts.PROSECUTOR_INSTRUCTION_V4 + prompts.SELECTED_TARGET_SUFFIX,
            ProsecutionCaseV4,
        ),
        "DEFENSE_CASE": (
            prompts.DEFENDER_INSTRUCTION_V4 + prompts.SELECTED_TARGET_SUFFIX,
            DefenseCaseV4,
        ),
        "REBUTTAL": (prompts.REBUTTAL_INSTRUCTION_V4, None),
        "JUDGE_RUN": (prompts.JUDGE_INSTRUCTION_V4, None),
        "BATCH_PROSECUTION": (
            prompts.PROSECUTOR_INSTRUCTION_V4 + prompts.BATCH_INSTRUCTION_SUFFIX,
            BatchProsecutionResponseV3,
        ),
        "BATCH_DEFENSE": (
            prompts.DEFENDER_INSTRUCTION_V4 + prompts.BATCH_INSTRUCTION_SUFFIX,
            BatchDefenseResponseV3,
        ),
    }
    for role, (instruction, model) in expected.items():
        method = current_method(role, "compact-role-display-v1")
        assert method.instruction == instruction
        assert method.instruction_hash == canonical_hash(instruction)
        if model is not None:
            assert method.output_schema_hash == canonical_hash(model.model_json_schema())
    # Rebuttal and judge response models are unchanged, so their schema hash is too.
    for role in ("REBUTTAL", "JUDGE_RUN"):
        assert (
            current_method(role, "compact-role-display-v1").output_schema_hash
            == current_method(role).output_schema_hash
        )
    for text in (
        prompts.PROSECUTOR_INSTRUCTION_V4,
        prompts.DEFENDER_INSTRUCTION_V4,
        prompts.REBUTTAL_INSTRUCTION_V4,
        prompts.JUDGE_INSTRUCTION_V4,
    ):
        assert prompts.ADR065_RULE_TEXT in text
    assert "Set prompt_version to p7-prosecutor-v4" in prompts.PROSECUTOR_INSTRUCTION_V4
    assert "Set prompt_version to p7-defender-v4" in prompts.DEFENDER_INSTRUCTION_V4


def test_rule_text_fits_the_allowance():
    added = len(prompts.ADR065_RULE_TEXT) + len(" Set prompt_version to p7-prosecutor-v4 in every")
    added += len(" role case.")
    assert added <= RULE_TEXT_ALLOWANCE
    print(f"ADR-065 rule text {len(prompts.ADR065_RULE_TEXT)} chars, with version line {added}")


def test_old_models_defaults_and_schema_hashes_are_byte_identical():
    # Today's pinned hashes (the registry's literals; checked against live models).
    assert canonical_hash(ProsecutionCase.model_json_schema()) == (
        "8061abe99e6a66fa70d61d9af183acef27e846f276cd177fc1d905b3f858988e"
    )
    assert canonical_hash(DefenseCase.model_json_schema()) == (
        "309b2b3dde2d34aebdd5b23896a9fb4491c6422f663d551a4a63c14557472d54"
    )
    assert canonical_hash(BatchProsecutionResponseV1.model_json_schema()) == (
        "6b65d39817c8b49a71f750cb397caf763196d526f6b5f49668fb1af3419b6053"
    )
    assert canonical_hash(BatchDefenseResponseV1.model_json_schema()) == (
        "b6d4722043064d5080abccb6bc5e6caafc117ebb82b815a5b0f21c832792bdba"
    )
    assert ProsecutionCase.model_fields["prompt_version"].default == "p7-prosecutor-v3"
    assert DefenseCase.model_fields["prompt_version"].default == "p7-defender-v3"
    assert ProsecutionCaseV4.model_fields["prompt_version"].default == "p7-prosecutor-v4"
    assert DefenseCaseV4.model_fields["prompt_version"].default == "p7-defender-v4"
    # The only schema difference of the v4 models is the default (and the title).
    old, new = ProsecutionCase.model_json_schema(), ProsecutionCaseV4.model_json_schema()
    assert new["properties"]["prompt_version"]["default"] == "p7-prosecutor-v4"
    new["properties"]["prompt_version"]["default"] = "p7-prosecutor-v3"
    new["title"] = old["title"]
    assert new == old
    assert batch_method_for("PROSECUTION", "p7-batch-prosecution-v2")[3] is (
        BatchProsecutionResponseV1
    )
    assert batch_method_for("DEFENSE", "p7-batch-defense-v2")[3] is BatchDefenseResponseV1


def test_registry_refuses_a_version_current_in_two_sets_or_mixed_rule_sets():
    default = dict(SHIPPED.current_versions)
    with pytest.raises(ValueError, match="current in two method sets"):
        Phase7MethodRegistry(SHIPPED.methods, default, {"compact-role-display-v1": default})
    mixed = dict(SHIPPED.method_sets["compact-role-display-v1"]) | {"REBUTTAL": "p7-rebuttal-v3"}
    with pytest.raises(ValueError, match="Phase 7"):
        Phase7MethodRegistry(SHIPPED.methods, default, {"compact-role-display-v1": mixed})
    with pytest.raises(ValueError, match="default method set is given twice"):
        Phase7MethodRegistry(SHIPPED.methods, default, {"default": default})


# --- selection and pairing ------------------------------------------------------------


@pytest.mark.parametrize(
    ("projection", "method_set"),
    [
        (None, "default"),
        ("legacy-json-v1", "default"),
        ("canonical-typed-v2", "default"),
        ("compact-role-display-v1", "compact-role-display-v1"),
    ],
)
def test_only_the_compact_projection_selects_the_new_set(projection, method_set):
    metadata = {} if projection is None else {"batch_packet_projection": projection}
    configuration = {"provider": "deepseek", "config": {"metadata": metadata}}
    assert batch_method_set(configuration) == method_set
    assert method_set_for_projection(projection) == method_set
    expected = (
        "p7-batch-prosecution-v3"
        if projection == "compact-role-display-v1"
        else "p7-batch-prosecution-v2"
    )
    assert batch_method("PROSECUTION", batch_method_set(configuration))[1] == expected


def _semantic(packet, version: str, metadata: dict[str, Any]) -> SemanticConfiguration:
    method = next(m for m in PHASE7_METHODS.methods if m.version == version)
    configuration: dict[str, Any] = {
        "provider": "deepseek",
        "config": {"model": "deepseek-v4-pro", "temperature": 0.0, "metadata": metadata},
    }
    return SemanticConfiguration(
        assessment_id=packet.assessment_id,
        assessment_context_id=packet.assessment_context_id,
        phase6_snapshot_id=packet.phase6_snapshot_id,
        target_id=T_0279,
        semantic_kind=method.role,
        prompt_version=version,
        prompt_hash=method.instruction_hash,
        model_config_id="p7model_" + canonical_hash(configuration),
        provider_name="deepseek",
        execution_mode="SEMANTIC_RUNNER",
        configuration=configuration,
    )


@pytest.mark.parametrize("role", ["PROSECUTION_CASE", "DEFENSE_CASE", "REBUTTAL", "JUDGE_RUN"])
def test_semantic_configuration_pairs_projection_with_its_version(packet, role):
    compact = {"role_packet_projection": "compact-role-display-v1"}
    new = current_method(role, "compact-role-display-v1").version
    old = current_method(role).version
    validate_semantic_configuration(_semantic(packet, new, compact))
    validate_semantic_configuration(_semantic(packet, old, {}))
    for version, metadata in ((old, compact), (new, {})):
        configuration = _semantic(packet, version, metadata)
        with pytest.raises(ValueError, match="approved method"):
            validate_semantic_configuration(configuration)
        validate_semantic_configuration(configuration, frozen=True)  # registered: reverifies


def test_todays_request_bytes_are_unchanged(packet):
    configuration = RoleBatchConfigurationV1.model_construct(
        role="PROSECUTION",
        prompt_version="p7-batch-prosecution-v2",
        target_ids=RUN11_TARGET_IDS,
        configuration=RUN11_CONFIGURATION,
    )
    assert canonical_hash(role_batch_request(configuration, packet, 1)) == (
        RUN11_PROSECUTION_REQUEST_HASH
    )


def test_compact_request_carries_the_display_rule_text_and_new_version(packet):
    configuration = RoleBatchConfigurationV1.model_construct(
        role="PROSECUTION",
        prompt_version="p7-batch-prosecution-v3",
        target_ids=RUN11_TARGET_IDS,
        configuration=COMPACT,
    )
    request = role_batch_request(configuration, packet, 1)
    blocks = {block["label"]: block["text"] for block in request["context"]}
    display = render_compact_display(packet, role="PROSECUTION", target_ids=RUN11_TARGET_IDS)
    assert blocks["case_packet"] == display.text
    assert "comparisons=NONE" in blocks["case_packet"]
    assert prompts.ADR065_RULE_TEXT in blocks["system_instruction"]
    assert request["config"]["metadata"]["prompt_version"] == "p7-batch-prosecution-v3"
    assert request["schema"] == BatchProsecutionResponseV3.model_json_schema()
    print(f"compact batch prosecution request {len(json.dumps(request))} chars")


# --- the ADR-065 rules, keyed on the record's own version ----------------------------


def test_8d2b_direct_citing_src_9cf7_is_refused_under_v4(packet):
    case = _prosecution(ATTEMPT_ONE, T_8D2B, "p7-prosecutor-v4")
    assert case.challenges[0].effect == "DIRECT_CHALLENGE"
    assert case.challenges[0].source_ids == (SRC_9CF7,)
    _rejects(lambda: validate_prosecution_case(case, packet), NONE_CHALLENGE)
    # Under v3 run 11 already refused it, by the unchanged citation rule.
    old = _prosecution(ATTEMPT_ONE, T_8D2B, "p7-prosecutor-v3")
    _rejects(
        lambda: validate_prosecution_case(old, packet),
        "Role citation requires a packet comparison ID",
    )


@pytest.mark.parametrize(
    "effect",
    [
        "DIRECT_CHALLENGE",
        "PARTIAL_CHALLENGE",
        "COMPONENT_CHALLENGE",
        "ANALOGY_CHALLENGE",
        "NO_MATERIAL_CHALLENGE",
    ],
)
def test_comparison_free_target_permits_only_unresolved_challenges(packet, effect):
    case = _prosecution(ATTEMPT_TWO, T_8D2B, "p7-prosecutor-v4", effect=effect)
    _rejects(lambda: validate_prosecution_case(case, packet), NONE_CHALLENGE)


def test_unresolved_with_research_gaps_is_accepted_under_v4(packet):
    for target in (T_8D2B, T_COMB):
        case = _prosecution(ATTEMPT_TWO, target, "p7-prosecutor-v4")
        assert {c.effect for c in case.challenges} == {"UNRESOLVED_CHALLENGE"}
        assert validate_prosecution_case(case, packet) == case
    gaps = _defense(DEFENSE, T_8D2B, "p7-defender-v4", disposition="UNRESOLVED")
    assert gaps.research_gaps
    assert validate_defense_case(gaps, packet) == gaps


def test_uncited_direct_is_refused_under_v4_and_reverifies_as_v3(packet):
    # Attempt 1's combination target: a DIRECT challenge citing nothing at all.
    uncited = _prosecution(ATTEMPT_ONE, T_COMB, "p7-prosecutor-v3")
    assert uncited.challenges[0].effect == "DIRECT_CHALLENGE"
    assert not uncited.challenges[0].comparison_ids and not uncited.challenges[0].source_ids
    assert validate_prosecution_case(uncited, packet) == uncited  # v3: accepted, as in run 11
    assert (
        validate_prosecution_case(uncited, packet, frozen_method_version="p7-prosecutor-v3")
        == uncited
    )
    # On a target that has a comparison, an uncited DIRECT fails only the v4 rule.
    plain = _prosecution(
        ATTEMPT_TWO,
        T_0279,
        "p7-prosecutor-v4",
        comparison_ids=[],
        source_ids=[],
        source_version_ids=[],
        passage_ids=[],
        graph_relation_ids=[],
    )
    _rejects(lambda: validate_prosecution_case(plain, packet), UNCITED_DIRECT)
    as_v3 = plain.model_copy(update={"prompt_version": "p7-prosecutor-v3"})
    assert validate_prosecution_case(as_v3, packet) == as_v3
    cited = _prosecution(ATTEMPT_TWO, T_0279, "p7-prosecutor-v4")
    assert validate_prosecution_case(cited, packet) == cited


@pytest.mark.parametrize("disposition", ["CONCESSION", "OBJECTION"])
def test_comparison_free_target_permits_only_unresolved_points(packet, disposition):
    # Run 11's real defense answered OBJECTION for 8d2b; accepted under v3.
    old = _defense(DEFENSE, T_8D2B, "p7-defender-v3", disposition=disposition)
    assert validate_defense_case(old, packet) == old
    new = old.model_copy(update={"prompt_version": "p7-defender-v4"})
    _rejects(lambda: validate_defense_case(new, packet), NONE_POINT)


def test_frozen_v3_records_keep_v3_rules_and_unknown_versions_fail(packet):
    old = _defense(DEFENSE, T_8D2B, "p7-defender-v3")
    assert validate_defense_case(old, packet, frozen_method_version="p7-defender-v3") == old
    unknown = old.model_copy(update={"prompt_version": "p7-defender-v9"})
    for frozen in (None, "p7-defender-v9"):
        _rejects(
            lambda: validate_defense_case(unknown, packet, frozen_method_version=frozen),
            "Defense prompt version is stale",
        )


def test_new_messages_are_named_rule_constants():
    assert {NONE_CHALLENGE, NONE_POINT, UNCITED_DIRECT} <= PHASE7_MESSAGES


# --- batch items carry exactly their batch method's version --------------------------


def _batch(index: int, model: type, version: str | None, **changes: Any):
    items = list(_items(index).values())
    rows = "challenges" if model is BatchProsecutionResponseV3 else "points"
    patched = []
    for item in items:
        item = {k: v for k, v in item.items() if k != "prompt_version"}
        if version is not None:
            item["prompt_version"] = version
        if item["target_id"] in (T_8D2B, T_COMB) and changes:
            item = _with(item, rows, changes)
        patched.append(item)
    return model.model_validate_json(json.dumps({"items": patched}), strict=True)


def test_omitted_item_version_defaults_to_the_new_version(packet):
    response = _batch(DEFENSE, BatchDefenseResponseV3, None, disposition="UNRESOLVED")
    assert {item.prompt_version for item in response.items} == {"p7-defender-v4"}
    targets = tuple(item.target_id for item in response.items)
    validate_role_batch_response(
        "DEFENSE", packet, targets, response, batch_version="p7-batch-defense-v3"
    )
    # Run 11's defense batch as it was answered (OBJECTION on comparisons=NONE targets).
    answered = _batch(DEFENSE, BatchDefenseResponseV3, None)
    _rejects(
        lambda: validate_role_batch_response(
            "DEFENSE", packet, targets, answered, batch_version="p7-batch-defense-v3"
        ),
        NONE_POINT,
    )


@pytest.mark.parametrize("stated", ["p7-prosecutor-v3", "p7-prosecutor-v2", "p7-prosecutor-v5"])
def test_an_explicit_wrong_item_version_is_refused_under_the_new_set(packet, stated):
    response = _batch(ATTEMPT_TWO, BatchProsecutionResponseV3, stated)
    targets = tuple(item.target_id for item in response.items)
    _rejects(
        lambda: validate_role_batch_response(
            "PROSECUTION", packet, targets, response, batch_version="p7-batch-prosecution-v3"
        ),
        "Prosecution prompt version is stale",
    )


def test_a_new_item_version_is_refused_under_todays_batch(packet):
    response = _batch(ATTEMPT_TWO, BatchProsecutionResponseV1, "p7-prosecutor-v4")
    targets = tuple(item.target_id for item in response.items)
    _rejects(
        lambda: validate_role_batch_response("PROSECUTION", packet, targets, response),
        "Prosecution prompt version is stale",
    )
    accepted = _batch(ATTEMPT_TWO, BatchProsecutionResponseV1, "p7-prosecutor-v3")
    validate_role_batch_response("PROSECUTION", packet, targets, accepted)
