"""A run frozen under an older registered method re-verifies after the current
method moves; an unregistered method still fails; new work uses only the current one.

"Time travel": the run is built while a synthetic test-only method is the current
one, then re-opened under a registry in which today's method is current again.
"""

import pytest

from novelty_harness.adjudication.repository import Phase7AuthorityError
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from tests.fixtures.phase7_method_registry import (
    registry_with,
    substituted,
    synthetic_method,
)
from tests.unit.evidence.graph import test_phase7_batches as batches

# Reuse the native batch world fixtures and helper.
native_source = batches.native_source
world = batches.world
config_for = batches.config_for

OLD_PROSECUTION = synthetic_method("BATCH_PROSECUTION", "p7-batch-prosecution-v0-synthetic")
OLD_DEFENSE = synthetic_method("BATCH_DEFENSE", "p7-batch-defense-v0-synthetic")
OLD_JUDGE = synthetic_method("JUDGE_RUN", "p7-judge-rubric-v0-synthetic")


def test_batch_run_frozen_under_old_method_reverifies_after_the_method_moves(tmp_path):
    from tests.fixtures.phase7_batch_freeze import build_frozen_batch_case

    then = registry_with(
        OLD_PROSECUTION,
        OLD_DEFENSE,
        current={
            "BATCH_PROSECUTION": OLD_PROSECUTION.version,
            "BATCH_DEFENSE": OLD_DEFENSE.version,
        },
    )
    with substituted(then):
        data = build_frozen_batch_case(tmp_path)
    frozen = data["frozen"]
    versions = {c.prompt_version for c in data["closure"].configurations}
    assert versions == {OLD_PROSECUTION.version, OLD_DEFENSE.version}

    def reopen():
        repository = SqlAlchemyEvidenceGraphRepository(data["database"])
        try:
            loaded = repository.load_frozen_adjudication(
                frozen.assessment_id, adjudication_id=frozen.adjudication_id
            )
            closure = repository.load_role_batch_closure(frozen.run_id, frozen=True)
        finally:
            repository.close()
        return loaded, closure

    before = data["database"].read_bytes()
    with substituted(registry_with(OLD_PROSECUTION, OLD_DEFENSE)):
        loaded, closure = reopen()
    assert loaded == frozen
    assert closure == data["closure"]
    assert data["database"].read_bytes() == before
    # The shipped registry does not know the synthetic method: still rejected.
    with pytest.raises((Phase7AuthorityError, ValueError)):
        reopen()


def test_old_registered_batch_method_cannot_register_or_begin_new_work(world):
    repository, run, _ = world
    with substituted(registry_with(OLD_PROSECUTION)):
        today = config_for(world)
        old = today.model_copy(
            update={
                "prompt_version": OLD_PROSECUTION.version,
                "prompt_hash": OLD_PROSECUTION.instruction_hash,
                "configuration_id": "pending",
            }
        )
        with pytest.raises(Phase7AuthorityError, match="pinned method"):
            repository.register_role_batch_configuration(run.run_id, old)
    then = registry_with(OLD_PROSECUTION, current={"BATCH_PROSECUTION": OLD_PROSECUTION.version})
    with substituted(then):
        configuration = config_for(world)
        assert configuration.prompt_version == OLD_PROSECUTION.version
        configuration_id = repository.register_role_batch_configuration(run.run_id, configuration)
    with substituted(registry_with(OLD_PROSECUTION)):
        with pytest.raises(Phase7AuthorityError, match="pinned method"):
            repository.begin_role_batch_attempt(run.run_id, configuration_id)


def test_judge_run_frozen_under_old_rubric_reverifies_after_the_rubric_moves(tmp_path):
    from tests.unit.evidence.graph.test_phase7_store import _freeze_fixture

    with substituted(registry_with(OLD_JUDGE, current={"JUDGE_RUN": OLD_JUDGE.version})):
        packet, repository, run, proposed = _freeze_fixture(tmp_path)
        try:
            repository.freeze_phase7_adjudication(run.run_id, proposed)
            judged = [
                a for a in repository.load_phase7_artifacts(run.run_id) if a.kind == "JUDGE_RUN"
            ]
        finally:
            repository.close()
    assert judged and all(a.execution.prompt_version == OLD_JUDGE.version for a in judged)
    database = repository.engine.url.database

    def reopen():
        reopened = SqlAlchemyEvidenceGraphRepository(database)
        try:
            return reopened.load_frozen_adjudication(
                packet.assessment_id, adjudication_id=proposed.adjudication_id
            )
        finally:
            reopened.close()

    with substituted(registry_with(OLD_JUDGE)):
        assert reopen() == proposed
        _judge_rubric_must_match_its_configuration(database, run.run_id)
    with pytest.raises((Phase7AuthorityError, ValueError)):
        reopen()


def _judge_rubric_must_match_its_configuration(database, run_id):
    """A registered rubric is not enough: it must be the committed configuration's."""
    from novelty_harness.adjudication.models import SemanticConfiguration
    from novelty_harness.evidence.graph.phase7_store import committed_judge_rubric
    from novelty_harness.runtime.tracing.hashing import canonical_json

    reopened = SqlAlchemyEvidenceGraphRepository(database)
    try:
        artifacts = reopened.load_phase7_artifacts(run_id)
    finally:
        reopened.close()
    import json

    judge_ids = [json.loads(a.document_json)["run_id"] for a in artifacts if a.kind == "JUDGE_RUN"]
    assert judge_ids
    for judge_id in judge_ids:
        assert committed_judge_rubric(judge_id, artifacts) == OLD_JUDGE.version
        # Today's rubric is registered too, but it is not this run's configuration's.
        assert committed_judge_rubric(judge_id, artifacts) != "p7-judge-rubric-v3"
    # A configuration claiming another registered rubric moves the committed value, so
    # a stored judge run whose rubric differs from its configuration's cannot pass.
    swapped = tuple(
        a.model_copy(
            update={
                "document_json": canonical_json(
                    SemanticConfiguration.model_validate_json(a.document_json).model_copy(
                        update={"prompt_version": "p7-judge-rubric-v3"}
                    )
                )
            }
        )
        if a.kind == "SEMANTIC_CONFIGURATION"
        and SemanticConfiguration.model_validate_json(a.document_json).semantic_kind == "JUDGE_RUN"
        else a
        for a in artifacts
    )
    for judge_id in judge_ids:
        assert committed_judge_rubric(judge_id, swapped) == "p7-judge-rubric-v3"
        stored = next(
            json.loads(a.document_json)["rubric_version"]
            for a in artifacts
            if a.kind == "JUDGE_RUN" and json.loads(a.document_json)["run_id"] == judge_id
        )
        assert stored != committed_judge_rubric(judge_id, swapped)
    unregistered = tuple(
        a.model_copy(
            update={
                "document_json": canonical_json(
                    SemanticConfiguration.model_validate_json(a.document_json).model_copy(
                        update={"prompt_version": "p7-judge-rubric-unregistered"}
                    )
                )
            }
        )
        if a.kind == "SEMANTIC_CONFIGURATION"
        else a
        for a in artifacts
    )
    with pytest.raises(Phase7AuthorityError, match="not registered"):
        committed_judge_rubric(judge_ids[0], unregistered)


# Ported from the Mac registry fix 3855a37 (cross-check): a run judged under an old
# rubric cannot be frozen as new work once the rubric has moved.
def test_new_judging_uses_the_current_rubric_and_refuses_an_old_registered_one(tmp_path):
    """run_neutral_judging and judge registration ignore a registered old rubric; a
    run judged under an old rubric cannot be frozen as new work after the move."""
    import json

    from tests.unit.evidence.graph.test_phase7_store import _freeze_fixture

    with substituted(registry_with(OLD_JUDGE)):
        _, repository, run, _ = _freeze_fixture(tmp_path / "today")
        try:
            judged = [
                a for a in repository.load_phase7_artifacts(run.run_id) if a.kind == "JUDGE_RUN"
            ]
        finally:
            repository.close()
    assert judged
    assert {json.loads(a.document_json)["rubric_version"] for a in judged} == {"p7-judge-rubric-v3"}
    with substituted(registry_with(OLD_JUDGE, current={"JUDGE_RUN": OLD_JUDGE.version})):
        _, repository, run, proposed = _freeze_fixture(tmp_path / "then")
    try:
        old = next(a for a in repository.load_phase7_artifacts(run.run_id) if a.kind == "JUDGE_RUN")
        with substituted(registry_with(OLD_JUDGE)):
            with pytest.raises((Phase7AuthorityError, ValueError), match="rubric|approved"):
                repository.record_phase7_artifact(run.run_id, old)
            with pytest.raises((Phase7AuthorityError, ValueError), match="rubric|approved"):
                repository.freeze_phase7_adjudication(run.run_id, proposed)
    finally:
        repository.close()
