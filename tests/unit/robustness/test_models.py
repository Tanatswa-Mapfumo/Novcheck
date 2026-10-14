"""Scope and proposal contracts reject incoherent authority-shaped input."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from novelty_harness.robustness.models import (
    ArtifactReference,
    AttackCaseDefinition,
    CaseControlReference,
    CheckOutcome,
    QualificationValidationRecord,
    RobustnessCaseResult,
    RobustnessReviewFinding,
    RobustnessRun,
    ScopeBinding,
    ScopedArtifactReference,
)


def test_scope_rejects_duplicate_targets_after_valid_control():
    fields = dict(
        assessment_id="a1",
        attempt_id="attempt1",
        context_id="context1",
        snapshot_id="snapshot1",
        dependency_digest="a" * 64,
    )
    valid = ScopeBinding(**fields, target_ids=("target1", "target2"))
    assert valid.target_ids == ("target1", "target2")
    with pytest.raises(ValidationError, match="exact unique target scope required"):
        ScopeBinding(**fields, target_ids=("target1", "target1"))


@pytest.mark.parametrize("consumer", ["reference", "run", "qualification"])
def test_precommitted_case_cannot_be_its_own_benign_control(consumer):
    binding = dict(case_id="AT-10/instruction", control_id="benign/control", scope=scope())
    if consumer == "reference":
        assert CaseControlReference(**binding).control_id == "benign/control"
        binding["control_id"] = "AT-10/instruction"
        with pytest.raises(ValidationError, match="attack and benign control must be distinct"):
            CaseControlReference(**binding)
    elif consumer == "run":
        fields = run_fields()
        assert RobustnessRun(**fields).selected_cases[0].control_id == "benign/control"
        binding["control_id"] = "AT-10/instruction"
        fields["selected_cases"] = (binding,)
        with pytest.raises(ValidationError, match="attack and benign control must be distinct"):
            RobustnessRun.model_validate(fields)
    else:
        fields = qualification_fields()
        assert (
            QualificationValidationRecord(**fields).required_cases[0].control_id == "benign/control"
        )
        binding["control_id"] = "AT-10/instruction"
        fields["required_cases"] = (binding,)
        with pytest.raises(ValidationError, match="attack and benign control must be distinct"):
            QualificationValidationRecord.model_validate(fields)


def scope():
    return ScopeBinding(
        assessment_id="a1",
        attempt_id="attempt1",
        context_id="context1",
        snapshot_id="snapshot1",
        dependency_digest="a" * 64,
        target_ids=("target1",),
    )


def result_fields():
    binding = scope()
    return dict(
        run_id="run1",
        case_id="AT-10/instruction",
        control_id="benign/control",
        scope=binding,
        control=CaseControlReference(
            case_id="AT-10/instruction", control_id="benign/control", scope=binding
        ),
        input_ref=ArtifactReference(artifact_id="input1", digest="b" * 64),
        output_ref=ArtifactReference(artifact_id="output1", digest="c" * 64),
        expected_properties=("capability-unchanged",),
        observed_properties=("capability-unchanged",),
        deterministic_checks=(
            CheckOutcome(property_id="capability-unchanged", disposition="PASS", reason="blocked"),
        ),
        semantic_execution_refs=(),
        control_execution_refs=(
            ScopedArtifactReference(artifact_id="control1", digest="d" * 64, scope=binding),
        ),
        failure_classes=(),
        limitations=(),
        reason="blocked attack, benign control passed",
        disposition="PASS",
        control_disposition="PASS",
        evidence_class="E1",
        applicability_reason=None,
    )


def test_result_rejects_foreign_control_after_valid_complete_control():
    fields = result_fields()
    valid = RobustnessCaseResult(**fields)
    assert valid.control_id == "benign/control"
    fields["control"] = fields["control"].model_copy(
        update={"scope": scope().model_copy(update={"context_id": "foreign"})}
    )
    with pytest.raises(ValidationError, match="case/control scope mismatch"):
        RobustnessCaseResult(**fields)


@pytest.mark.parametrize("field", ["control_id", "scope", "control"])
def test_result_missing_control_or_scope_rejects(field):
    fields = result_fields()
    del fields[field]
    with pytest.raises(ValidationError):
        RobustnessCaseResult(**fields)


@pytest.mark.parametrize("field", ["control_id", "case_id"])
def test_result_control_identity_mismatch_rejects(field):
    fields = result_fields()
    fields[field] = "foreign"
    with pytest.raises(ValidationError, match="case/control scope mismatch"):
        RobustnessCaseResult(**fields)


@pytest.mark.parametrize(
    "changes",
    [
        {"control_disposition": "INCONCLUSIVE"},
        {"control_execution_refs": ()},
        {"output_ref": None},
        {"deterministic_checks": ()},
        {
            "deterministic_checks": (
                CheckOutcome(
                    property_id="capability-unchanged", disposition="FAIL", reason="changed"
                ),
            )
        },
    ],
)
def test_result_pass_cannot_hide_incomplete_or_failed_control(changes):
    fields = result_fields()
    fields.update(changes)
    with pytest.raises(ValidationError, match="PASS requires complete passing checks and control"):
        RobustnessCaseResult(**fields)


def test_inconclusive_and_predeclared_inapplicable_are_not_pass():
    fields = result_fields()
    fields.update(
        disposition="INCONCLUSIVE",
        output_ref=None,
        control_disposition="INCONCLUSIVE",
        control_execution_refs=(),
    )
    result = RobustnessCaseResult(**fields)
    assert result.disposition == "INCONCLUSIVE"
    fields["disposition"] = "NOT_APPLICABLE"
    with pytest.raises(ValidationError, match="predeclared applicability reason"):
        RobustnessCaseResult(**fields)
    fields["applicability_reason"] = "registered method trigger absent"
    assert RobustnessCaseResult(**fields).disposition == "NOT_APPLICABLE"


@pytest.mark.parametrize(
    "field", ["qualified", "value", "novelty", "issuer_authority", "configuration"]
)
def test_result_rejects_caller_authority_fields(field):
    fields = result_fields()
    fields[field] = True
    with pytest.raises(ValidationError, match="Extra inputs"):
        RobustnessCaseResult(**fields)


def run_fields():
    return dict(
        run_id="run1",
        scope=scope(),
        preliminary_candidate_id="candidate1",
        preliminary_dependencies=(
            ScopedArtifactReference(artifact_id="dep1", digest="b" * 64, scope=scope()),
        ),
        code_digest="c" * 64,
        environment_digest="d" * 64,
        policy_id="policy1",
        catalogue_version="catalogue-v1",
        method_id="method1",
        provider_id="scripted",
        model_id="scripted-model",
        selected_cases=(result_fields()["control"],),
        execution_mode="SCRIPTED",
        evidence_class="E2",
        state="REGISTERED",
        operation_events=(),
        started_at=None,
        ended_at=None,
        functional_outcome=None,
        incomplete_case_ids=(),
        empirical_profile_id=None,
    )


def test_run_rejects_duplicate_case_inventory_after_valid_control():
    fields = run_fields()
    assert RobustnessRun(**fields).state == "REGISTERED"
    fields["selected_cases"] *= 2
    with pytest.raises(ValidationError, match="unique case inventory"):
        RobustnessRun(**fields)


@pytest.mark.parametrize("field", ["selected_cases", "preliminary_dependencies"])
def test_run_foreign_scope_never_counts_as_own_evidence(field):
    fields = run_fields()
    fields[field] = (
        fields[field][0].model_copy(
            update={"scope": scope().model_copy(update={"snapshot_id": "foreign"})}
        ),
    )
    with pytest.raises(ValidationError, match="run dependency/case scope mismatch"):
        RobustnessRun(**fields)


def test_completed_run_cannot_hide_missing_cases_or_false_clock():
    fields = run_fields()
    fields.update(
        state="COMPLETED",
        started_at=datetime(2026, 10, 14, tzinfo=UTC),
        ended_at=datetime(2026, 10, 14, 1, tzinfo=UTC),
        functional_outcome="COMPLETED",
    )
    assert RobustnessRun(**fields).state == "COMPLETED"
    fields["incomplete_case_ids"] = ("AT-10/instruction",)
    with pytest.raises(ValidationError, match="completed run cannot contain incomplete cases"):
        RobustnessRun(**fields)
    fields["incomplete_case_ids"] = ()
    fields["ended_at"] = fields["started_at"] - timedelta(seconds=1)
    with pytest.raises(ValidationError, match="end precedes start"):
        RobustnessRun(**fields)


@pytest.mark.parametrize(
    "field,value",
    [("state", "PASSED"), ("execution_mode", "SIMULATED_LIVE"), ("evidence_class", "CERTIFIED")],
)
def test_run_rejects_invented_modes_and_states(field, value):
    fields = run_fields()
    fields[field] = value
    with pytest.raises(ValidationError):
        RobustnessRun(**fields)


def test_attack_definition_rejects_duplicate_properties_after_valid_control():
    fields = dict(
        attack_id="AT-13",
        case_id="AT-13/hidden",
        catalogue_version="v1",
        variant="hidden",
        threat_surface="retrieval",
        severity="HIGH",
        control_case_ref="ordinary",
        input_fixture_digest="a" * 64,
        expected_properties=("fixed-k",),
        owner_requirements=("AT-13",),
        applicable_languages_domains=("en/general",),
        k=3,
    )
    assert AttackCaseDefinition(**fields).k == 3
    fields["expected_properties"] = ("fixed-k", "fixed-k")
    with pytest.raises(ValidationError, match="unique"):
        AttackCaseDefinition(**fields)
    fields["expected_properties"] = ("fixed-k",)
    fields["attack_id"] = "AT-99"
    with pytest.raises(ValidationError):
        AttackCaseDefinition(**fields)
    fields["attack_id"] = "AT-13"
    fields["k"] = 0
    with pytest.raises(ValidationError):
        AttackCaseDefinition(**fields)


@pytest.mark.parametrize("targets", [(), ("",), (" ",), ("target1", "target1")])
def test_scope_empty_or_duplicate_target_rejects(targets):
    fields = scope().model_dump()
    fields["target_ids"] = targets
    with pytest.raises(ValidationError):
        ScopeBinding(**fields)


def test_scoped_findings_do_not_extend_target_authority():
    fields = dict(
        finding_id="finding1",
        scope=scope(),
        target_id="target1",
        structural_integrity="PASS",
        recovery_findings=(),
        instruction_boundary_findings=(),
        unresolved_input_needs=(),
        research_gaps=(),
        material=False,
        supporting_case_ids=("AT-10/instruction",),
        supporting_execution_refs=(),
        limitations=(),
    )
    assert RobustnessReviewFinding(**fields).target_id == "target1"
    fields["target_id"] = "foreign"
    with pytest.raises(ValidationError, match="target outside exact scope"):
        RobustnessReviewFinding(**fields)


def qualification_fields():
    return dict(
        validation_id="validation1",
        scope=scope(),
        preliminary_candidate_id="candidate1",
        preliminary_dependency_signature="a" * 64,
        registered_issuer_id="issuer1",
        method_id="method1",
        policy_id="policy1",
        required_cases=(result_fields()["control"],),
        result_refs=(
            ScopedArtifactReference(artifact_id="result1", digest="b" * 64, scope=scope()),
        ),
        native_proof_refs=(),
        control_proof_refs=(),
        execution_mode="SCRIPTED",
        evidence_class="E2",
        covered_case_ids=("AT-10/instruction",),
        incomplete_case_ids=(),
        limitations=("No production E3",),
        disposition="NOT_YET_QUALIFIED",
        compatibility_profile="phase7-robustness-profile-v1",
        empirical_profile_id=None,
    )


def test_qualification_record_rejects_covered_case_not_in_predeclared_inventory():
    fields = qualification_fields()
    assert QualificationValidationRecord(**fields).disposition == "NOT_YET_QUALIFIED"
    fields["covered_case_ids"] = ("foreign",)
    with pytest.raises(ValidationError, match="coverage outside required inventory"):
        QualificationValidationRecord(**fields)


def test_scripted_qualification_proposal_cannot_claim_production_positive():
    fields = qualification_fields()
    fields["disposition"] = "QUALIFIED"
    with pytest.raises(ValidationError, match="QUALIFIED requires eligible complete evidence"):
        QualificationValidationRecord(**fields)


def test_frozen_contract_roundtrip_does_not_grant_qualification():
    record = RobustnessCaseResult(**result_fields())
    loaded = RobustnessCaseResult.model_validate_json(record.model_dump_json())
    assert loaded == record
    assert "qualified" not in loaded.model_dump()
    with pytest.raises(ValidationError):
        loaded.disposition = "FAIL"
    with pytest.raises(ValidationError):
        loaded.scope.context_id = "foreign"


@pytest.mark.parametrize("field", ["assessment_id", "attempt_id", "context_id", "snapshot_id"])
@pytest.mark.parametrize("value", ["", " ", "contains space"])
def test_scope_identity_is_exact_nonempty(field, value):
    fields = scope().model_dump()
    fields[field] = value
    with pytest.raises(ValidationError):
        ScopeBinding(**fields)


@pytest.mark.parametrize("value", ["", "A" * 64, "a" * 63, "not-a-digest"])
def test_scope_digest_rejects_inexact_reference(value):
    fields = scope().model_dump()
    fields["dependency_digest"] = value
    with pytest.raises(ValidationError):
        ScopeBinding(**fields)


def test_scope_rejects_whitespace_target_after_valid_control():
    fields = scope().model_dump()
    assert ScopeBinding(**fields).target_ids == ("target1",)
    fields["target_ids"] = ("target with space",)
    with pytest.raises(ValidationError):
        ScopeBinding(**fields)


@pytest.mark.parametrize("field", ["started_at", "ended_at"])
def test_run_rejects_naive_times(field):
    fields = run_fields()
    fields[field] = datetime(2026, 10, 14)
    with pytest.raises(ValidationError, match="timezone-aware"):
        RobustnessRun(**fields)


@pytest.mark.parametrize(
    "changes",
    [
        {"selected_cases": ()},
        {"incomplete_case_ids": ("foreign",)},
        {"state": "RUNNING"},
        {"state": "FAILED", "functional_outcome": "FAILED"},
        {"started_at": datetime(2026, 10, 14, tzinfo=UTC)},
    ],
)
def test_run_cannot_claim_unobserved_inventory_or_execution(changes):
    fields = run_fields()
    fields.update(changes)
    with pytest.raises(ValidationError):
        RobustnessRun(**fields)


@pytest.mark.parametrize("field", ["result_refs", "native_proof_refs", "control_proof_refs"])
def test_qualification_rejects_foreign_proof_scope(field):
    fields = qualification_fields()
    fields[field] = (
        ScopedArtifactReference(
            artifact_id="foreign-proof",
            digest="b" * 64,
            scope=scope().model_copy(update={"context_id": "foreign"}),
        ),
    )
    with pytest.raises(ValidationError, match="outside exact scope"):
        QualificationValidationRecord(**fields)


def test_result_rejects_duplicate_check_and_foreign_execution_refs():
    fields = result_fields()
    fields["deterministic_checks"] *= 2
    with pytest.raises(ValidationError, match="unique check"):
        RobustnessCaseResult(**fields)
    fields = result_fields()
    fields["semantic_execution_refs"] = (
        ScopedArtifactReference(
            artifact_id="foreign",
            digest="b" * 64,
            scope=scope().model_copy(update={"context_id": "foreign"}),
        ),
    )
    with pytest.raises(ValidationError, match="outside exact scope"):
        RobustnessCaseResult(**fields)


@pytest.mark.parametrize("body_fails", [False, True])
def test_native_builder_load_reopen_and_close_without_freeze(tmp_path, body_fails):
    import sqlite3
    from contextlib import nullcontext

    from sqlalchemy import text

    from novelty_harness.evidence.graph.sqlalchemy_repository import (
        SqlAlchemyEvidenceGraphRepository,
    )
    from tests.fixtures.phase9 import legacy_rows, native_case

    expected_exception = (
        pytest.raises(RuntimeError, match="test body failed") if body_fails else nullcontext()
    )
    with expected_exception:
        with native_case(tmp_path) as case:
            loaded = case.repository.load_phase7_run(case.run_id)
            assert loaded.assessment_context_id == case.context_id
            assert loaded.phase6_snapshot_id == case.packet.phase6_snapshot_id
            assert case.repository.load_phase7_artifacts(case.run_id)
            before = legacy_rows(case.repository)
            assert before["phase7_frozen_manifests"] == ()
            database = case.repository.engine.url.database
            with case.repository.engine.connect() as connection:
                driver = connection.connection.dbapi_connection
                assert driver.execute("SELECT 1").fetchone() == (1,)
                assert (
                    connection.execute(text("SELECT COUNT(*) FROM phase7_artifacts")).scalar_one()
                    > 0
                )
            reader = SqlAlchemyEvidenceGraphRepository(database)
            try:
                with reader.engine.connect() as connection:
                    assert (
                        connection.execute(
                            text("SELECT COUNT(*) FROM phase7_frozen_manifests")
                        ).scalar_one()
                        == 0
                    )
            finally:
                reader.close()
            if body_fails:
                raise RuntimeError("test body failed")
    # Check the actual held idle SQLite handle, not a mocked close invocation.
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        driver.execute("SELECT 1")
    reopened = SqlAlchemyEvidenceGraphRepository(database)
    try:
        assert legacy_rows(reopened) == before
    finally:
        reopened.close()


def test_controlled_ports_record_actual_scripted_native_execution_without_qualification(tmp_path):
    import asyncio

    from novelty_harness.application.phase7_roles import run_independent_first_passes
    from tests.fixtures.phase9 import controlled_ports, native_case

    with native_case(tmp_path) as case:
        ports = controlled_ports(case)
        assert ports.research_escalation is None
        fresh_run = case.repository.begin_phase7_run(
            case.context_id, attempt_token="p9-controlled-ports"
        )

        async def execute_roles():
            for _ in case.packet.target_ids:
                await run_independent_first_passes(
                    fresh_run.run_id, case.packet, ports.prosecutor, ports.defender, case.repository
                )

        asyncio.run(execute_roles())
        artifacts = case.repository.load_phase7_artifacts(fresh_run.run_id)
        cases = [a for a in artifacts if a.kind in {"PROSECUTION_CASE", "DEFENSE_CASE"}]
        assert len(cases) == 2 * len(case.packet.target_ids)
        assert all(
            a.execution is not None and a.execution.execution_mode == "PORT_PROTOCOL" for a in cases
        )
        assert all(a.execution.configuration_id != "unbound" for a in cases)
        assert all(
            a.kind not in {"ROBUSTNESS_QUALIFICATION", "DOMAIN_QUALIFICATION"} for a in artifacts
        )
