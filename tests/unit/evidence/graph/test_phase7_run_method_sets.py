"""Registry review findings (run 12 candidate): new work follows the registry's current
method of its own set, never a pinned literal; reverification alone accepts an older
registered method; a run uses one method set and one judge rubric.

"No-pin" tests: a synthetic test-only method is made current, and each new-work path
must follow it (and refuse it once it is no longer current). Nothing is loosened:
every refusal here already applied, or is new in this change.
"""

import asyncio
import json

import pytest

from novelty_harness.adjudication.method_registry import (
    NO_JUDGE_RUBRIC_LABELS,
    current_method,
)
from novelty_harness.adjudication.models import SemanticConfiguration
from novelty_harness.adjudication.repository import Phase7AuthorityError
from novelty_harness.application.phase7_execution import invocation_configuration
from novelty_harness.application.phase7_model_adapter import (
    EvidenceJudgeModelAdapter,
    Phase7ModelOutputError,
    ProsecutionModelAdapter,
    RebuttalModelAdapter,
)
from novelty_harness.application.phase7_roles import make_phase7_artifact
from novelty_harness.ports.models import LLMCallConfig
from novelty_harness.runtime.dispatch_identity import ModelDispatchIntentV1
from novelty_harness.runtime.semantic.structured import SemanticRunner
from novelty_harness.runtime.tracing.hashing import canonical_hash
from tests.fixtures.phase6 import StubLLMProvider
from tests.fixtures.phase7_method_registry import (
    registry_with,
    substituted,
    synthetic_method,
)
from tests.unit.adjudication.test_roles import valid_case
from tests.unit.evidence.graph import test_phase7_batches as batches

native_source = batches.native_source
world = batches.world

SYN_PROSECUTION = synthetic_method("BATCH_PROSECUTION", "p7-batch-prosecution-v0-synthetic")
SYN_DEFENSE = synthetic_method("BATCH_DEFENSE", "p7-batch-defense-v0-synthetic")
SYN_ROLE = synthetic_method("PROSECUTION_CASE", "p7-prosecutor-v0-synthetic")
SYN_ROLE_BATCH = synthetic_method(
    "BATCH_PROSECUTION",
    "p7-batch-prosecution-v0-synthetic-item",
    item_prompt_version=SYN_ROLE.version,
)
ROLE_THEN = registry_with(
    SYN_ROLE,
    SYN_ROLE_BATCH,
    current={"PROSECUTION_CASE": SYN_ROLE.version, "BATCH_PROSECUTION": SYN_ROLE_BATCH.version},
)
ROLE_NOW = registry_with(SYN_ROLE, SYN_ROLE_BATCH)
SYN_JUDGE = synthetic_method("JUDGE_RUN", "p7-judge-rubric-v0-synthetic")
THEN = registry_with(
    SYN_PROSECUTION,
    SYN_DEFENSE,
    current={"BATCH_PROSECUTION": SYN_PROSECUTION.version, "BATCH_DEFENSE": SYN_DEFENSE.version},
)
NOW = registry_with(SYN_PROSECUTION, SYN_DEFENSE)  # registered, no longer current
COMPACT = {"role_packet_projection": "compact-role-display-v1"}


def _begun_under_then(world, role="PROSECUTION"):
    with substituted(THEN):
        configuration = batches.config_for(world, role)
        assert configuration.prompt_version in {SYN_PROSECUTION.version, SYN_DEFENSE.version}
        attempt = batches.begin(world, configuration)
        outcome = batches.staged_outcome(world, configuration, attempt)
    return configuration, attempt, outcome


# --- finding 1: the closure feeds new work as current, reverifies only when frozen ---


def test_closure_loads_as_current_for_new_work_and_frozen_only_to_reverify(world):
    repository, run, _ = world
    configuration, _, _ = _begun_under_then(world)
    with substituted(THEN):
        assert repository.load_role_batch_closure(run.run_id).configurations == (configuration,)
    with substituted(NOW):
        with pytest.raises(Phase7AuthorityError, match="pinned method"):
            repository.load_role_batch_closure(run.run_id)
        frozen = repository.load_role_batch_closure(run.run_id, frozen=True)
        assert frozen.configurations == (configuration,)


# --- no-pin: dispatch journal, outcome writer and pair writer ------------------------


def test_dispatch_journal_follows_the_current_method(world):
    repository, run, _ = world
    with substituted(THEN):
        attempt = batches.begin(world, batches.config_for(world, "PROSECUTION"))
    journal = repository.role_batch_dispatch_journal(run.run_id)
    intent = ModelDispatchIntentV1.from_attempt(attempt)
    with substituted(THEN):
        journal.verify_intent(intent)
    with substituted(NOW), pytest.raises(Phase7AuthorityError, match="pinned method"):
        journal.verify_intent(intent)


def test_outcome_writer_follows_the_current_method(world):
    repository, run, _ = world
    _, _, outcome = _begun_under_then(world)
    with substituted(NOW), pytest.raises(Phase7AuthorityError, match="pinned method"):
        repository.record_role_batch_outcome(run.run_id, outcome)
    with substituted(THEN):
        repository.record_role_batch_outcome(run.run_id, outcome)


def test_pair_writer_follows_the_current_method(world):
    repository, run, _ = world
    with substituted(THEN):
        prosecution = batches.accepted(world, "PROSECUTION")
        defense = batches.accepted(world, "DEFENSE")
    with substituted(NOW), pytest.raises(Phase7AuthorityError, match="pinned method"):
        repository.record_batch_role_pair(
            run.run_id, prosecution.invocation_id, defense.invocation_id
        )
    with substituted(THEN):
        assert repository.record_batch_role_pair(
            run.run_id, prosecution.invocation_id, defense.invocation_id
        )


# --- finding 2: one method set per run, across roles ---------------------------------


def test_batch_configurations_of_one_run_use_one_method_set(world):
    repository, run, packet = world
    default = batches.config_for(world, "PROSECUTION")
    repository.register_role_batch_configuration(run.run_id, default)
    compact = batches._compact_config(world, "DEFENSE")
    with pytest.raises(Phase7AuthorityError, match="mixes method sets"):
        repository.register_role_batch_configuration(run.run_id, compact)
    repository.register_role_batch_configuration(run.run_id, batches.config_for(world, "DEFENSE"))


def _semantic(packet, target_id, metadata):
    method = current_method("REBUTTAL", "compact-role-display-v1" if metadata else "default")
    configuration = {
        "provider": "deepseek",
        "config": LLMCallConfig(model="m", metadata=metadata).model_dump(mode="json"),
    }
    return SemanticConfiguration(
        assessment_id=packet.assessment_id,
        assessment_context_id=packet.assessment_context_id,
        phase6_snapshot_id=packet.phase6_snapshot_id,
        target_id=target_id,
        semantic_kind="REBUTTAL",
        prompt_version=method.version,
        prompt_hash=method.instruction_hash,
        model_config_id="p7model_" + canonical_hash(configuration),
        provider_name="deepseek",
        execution_mode="SEMANTIC_RUNNER",
        configuration=configuration,
    )


def test_a_semantic_configuration_cannot_join_a_run_of_another_method_set(world):
    repository, run, packet = world
    repository.register_role_batch_configuration(
        run.run_id, batches.config_for(world, "PROSECUTION")
    )
    target = sorted(packet.target_ids)[0]
    compact = _semantic(packet, target, COMPACT)
    with pytest.raises(Phase7AuthorityError, match="mixes method sets"):
        repository.record_phase7_artifact(
            run.run_id, make_phase7_artifact(run.run_id, "SEMANTIC_CONFIGURATION", compact)
        )
    same = _semantic(packet, target, {})
    repository.record_phase7_artifact(
        run.run_id, make_phase7_artifact(run.run_id, "SEMANTIC_CONFIGURATION", same)
    )


# --- no-pin: invocation_configuration and the single-role adapters -------------------


class _Port:
    model_config_id = "p7model_fixture"


def test_invocation_configuration_follows_the_current_method_of_the_ports_set(tmp_path):
    packet = batches.build_packet(tmp_path)
    case = valid_case(packet)
    assert invocation_configuration(_Port(), "PROSECUTION_CASE", case).prompt_version == (
        "p7-prosecutor-v3"
    )
    with substituted(ROLE_THEN):
        moved = invocation_configuration(_Port(), "PROSECUTION_CASE", case)
        assert moved.prompt_version == SYN_ROLE.version
        assert moved.prompt_hash == SYN_ROLE.instruction_hash
    runner = SemanticRunner(StubLLMProvider({}), LLMCallConfig(metadata=COMPACT))
    compact = RebuttalModelAdapter(runner)
    # Rebuttal v7 switch (file v7): the compact set selects v7.
    assert invocation_configuration(compact, "REBUTTAL", case).prompt_version == "p7-rebuttal-v7"


def test_single_role_adapter_asks_for_and_accepts_only_the_current_version(tmp_path):
    packet = batches.build_packet(tmp_path)
    answer = valid_case(packet).model_copy(update={"prompt_version": SYN_ROLE.version})
    provider = StubLLMProvider({"phase7_prosecutor": answer.model_dump(mode="json")})
    with substituted(ROLE_THEN):
        adapter = ProsecutionModelAdapter(SemanticRunner(provider))
        assert asyncio.run(adapter.propose(packet)).prompt_version == SYN_ROLE.version
    assert {a.prompt_version for a in adapter.audits} == {SYN_ROLE.version}
    with substituted(ROLE_NOW):
        provider = StubLLMProvider({"phase7_prosecutor": answer.model_dump(mode="json")})
        adapter = ProsecutionModelAdapter(SemanticRunner(provider))
        # The answer still names the old version: the current method's validator refuses it.
        with pytest.raises(Phase7ModelOutputError) as caught:
            asyncio.run(adapter.propose(packet))
        assert "prompt version is stale" in str(caught.value.__cause__)


@pytest.mark.parametrize("compact", [False, True])
def test_judge_adapter_refuses_any_rubric_but_its_sets_current(tmp_path, compact):
    packet = batches.build_packet(tmp_path)
    adapter = EvidenceJudgeModelAdapter(
        SemanticRunner(StubLLMProvider({}), LLMCallConfig(metadata=COMPACT if compact else {}))
    )
    other = "p7-judge-rubric-v3" if compact else "p7-judge-rubric-v4"
    with pytest.raises(ValueError, match="rubric"):
        asyncio.run(adapter.judge(packet, (), order=("A", "B"), rubric_version=other))
    if compact:
        return  # the substituted registry below moves only the default set
    with (
        substituted(registry_with(SYN_JUDGE, current={"JUDGE_RUN": SYN_JUDGE.version})),
        pytest.raises(ValueError, match="rubric"),
    ):
        asyncio.run(
            adapter.judge(packet, (), order=("A", "B"), rubric_version="p7-judge-rubric-v3")
        )


# --- no-pin: run_neutral_judging and the store's judge proposal ----------------------


def test_neutral_judging_and_the_judge_store_follow_the_current_rubric(tmp_path):
    from novelty_harness.application.phase7_roles import run_neutral_judging
    from tests.unit.adjudication.test_judge import _judging_fixture, _scripted_judge

    packet, repository, run, prosecution, _, disputes, facts = _judging_fixture(tmp_path)
    try:
        judge = _scripted_judge(packet, prosecution)
        then = registry_with(SYN_JUDGE, current={"JUDGE_RUN": SYN_JUDGE.version})
        with substituted(then):
            runs = asyncio.run(
                run_neutral_judging(run.run_id, packet, disputes, facts, judge, repository)
            )
        assert runs and {r.rubric_version for r in runs} == {SYN_JUDGE.version}
        stored = [a for a in repository.load_phase7_artifacts(run.run_id) if a.kind == "JUDGE_RUN"]
        assert {json.loads(a.document_json)["rubric_version"] for a in stored} == {
            SYN_JUDGE.version
        }
        # The same judge run is no new work once its rubric is no longer current.
        with (
            substituted(registry_with(SYN_JUDGE)),
            pytest.raises(Phase7AuthorityError, match="rubric"),
        ):
            repository.record_phase7_artifact(run.run_id, stored[0])
    finally:
        repository.close()


# --- finding 3: the label of a run with no judge call --------------------------------


def test_no_judge_rubric_labels_are_fixed_per_rule_set():
    assert dict(NO_JUDGE_RUBRIC_LABELS) == {
        "p7-validators-v1": "p7-judge-rubric-v3",
        "p7-validators-v2": "p7-judge-rubric-v4",
    }
    # A later current rubric never moves them.
    with substituted(registry_with(SYN_JUDGE, current={"JUDGE_RUN": SYN_JUDGE.version})):
        assert NO_JUDGE_RUBRIC_LABELS["p7-validators-v1"] == "p7-judge-rubric-v3"


def test_a_batch_configuration_cannot_join_a_run_of_another_method_set(world):
    repository, run, packet = world
    target = sorted(packet.target_ids)[0]
    repository.record_phase7_artifact(
        run.run_id,
        make_phase7_artifact(run.run_id, "SEMANTIC_CONFIGURATION", _semantic(packet, target, {})),
    )
    with pytest.raises(Phase7AuthorityError, match="mixes method sets"):
        repository.register_role_batch_configuration(
            run.run_id, batches._compact_config(world, "PROSECUTION")
        )
    repository.register_role_batch_configuration(
        run.run_id, batches.config_for(world, "PROSECUTION")
    )


def _label(repository, frozen, artifacts):
    from novelty_harness.application.phase7 import _no_judge_rubric_label

    return _no_judge_rubric_label(repository, frozen, artifacts)


def test_the_no_judge_label_follows_the_runs_own_set(world):
    from novelty_harness.adjudication.batch_frozen import FrozenAdjudicationV2

    repository, run, packet = world
    target = sorted(packet.target_ids)[0]

    def semantic(metadata):
        value = _semantic(packet, target, metadata)
        return make_phase7_artifact(run.run_id, "SEMANTIC_CONFIGURATION", value)

    old = object()  # not a batch freeze: semantic configurations only
    assert _label(repository, old, ()) == "p7-judge-rubric-v3"  # old runs keep v3
    assert _label(repository, old, (semantic({}),)) == "p7-judge-rubric-v3"
    assert _label(repository, old, (semantic(COMPACT),)) == "p7-judge-rubric-v4"
    with pytest.raises(ValueError, match="mixes method sets"):
        _label(repository, old, (semantic({}), semantic(COMPACT)))
    # A batch run with no judge call: the label follows its batch configurations.
    repository.register_role_batch_configuration(
        run.run_id, batches._compact_config(world, "PROSECUTION")
    )
    frozen = FrozenAdjudicationV2.model_construct(run_id=run.run_id)
    assert _label(repository, frozen, ()) == "p7-judge-rubric-v4"
