"""ADR-092: the report keys a role case by role and target as well as its case_id.

Every live run 15 first pass (17, 18 and 19 Dec) set case_id of every item, for both
roles, to the packet's own case ID. Phase 7 accepts that; the report used to key role
cases by case_id alone and refused the run ("native field dependency has conflicting
content"). Two different contents under the same role, target and case_id are still
refused."""

import json

import pytest

from novelty_harness.evidence.graph import report_input
from novelty_harness.reporting.bundle import is_role_ref, role_path, role_ref
from novelty_harness.reporting.models import AuthorityKind
from novelty_harness.reporting.repository import ReportAuthorityError
from tests.unit.reporting.test_bundle import frozen_case  # noqa: F401  (fixture)

ROLE_KINDS = ("PROSECUTION_CASE", "DEFENSE_CASE")


def _rewrite(monkeypatch, change):
    """Serve the run's artifacts to the report reader through ``change``."""
    original = report_input.load_phase7_artifacts_in_session

    def load(session, run_id):
        return change(tuple(original(session, run_id)))

    monkeypatch.setattr(report_input, "load_phase7_artifacts_in_session", load)


def _with_document(artifact, **updates):
    document = json.loads(artifact.document_json) | updates
    return artifact.model_copy(update={"document_json": json.dumps(document)})


def test_the_fixture_has_both_roles(frozen_case):  # noqa: F811
    packet, repository, frozen = frozen_case
    bundle = repository.load_report_input_bundle(
        packet.assessment_id, adjudication_id=frozen.adjudication_id
    )
    cases = bundle.judge_resolutions_and_limitations.role_cases
    assert {role_path(c)[0] for c in cases} == {"PROSECUTION", "DEFENSE"}
    assert len({c.case_id for c in cases}) == len(cases)
    for case in cases:
        ref = role_ref(bundle, case)
        # A case_id used once keeps the empty path: the bundle is as before ADR-092.
        assert ref.path == () and ref.target is not None
        assert ref.target.id == case.target_id and is_role_ref(ref, case)


def test_one_case_id_shared_by_every_role_case_is_accepted(frozen_case, monkeypatch):  # noqa: F811
    """The live shape: the packet's case ID as every item's case_id, both roles."""
    packet, repository, frozen = frozen_case
    _rewrite(
        monkeypatch,
        lambda artifacts: tuple(
            _with_document(a, case_id=packet.case_id) if a.kind in ROLE_KINDS else a
            for a in artifacts
        ),
    )
    bundle = repository.load_report_input_bundle(
        packet.assessment_id, adjudication_id=frozen.adjudication_id
    )
    cases = bundle.judge_resolutions_and_limitations.role_cases
    assert len(cases) >= 2 and {c.case_id for c in cases} == {packet.case_id}
    refs = [role_ref(bundle, c) for c in cases]
    assert all(r.path == role_path(c) for r, c in zip(refs, cases, strict=True))
    assert len({(r.path, r.digest) for r in refs}) == len(cases)
    roles = [
        d.authority_ref
        for d in bundle.dependency_manifest
        if d.authority_ref is not None
        and d.authority_ref.kind == AuthorityKind.ROLE
        and len(d.authority_ref.path) == 2  # field references extend the path
    ]
    assert len(roles) == len(cases)


def test_two_contents_under_one_role_target_and_case_id_are_refused(
    frozen_case,  # noqa: F811
    monkeypatch,
):
    packet, repository, frozen = frozen_case

    def duplicate(artifacts):
        role = next(a for a in artifacts if a.kind == "PROSECUTION_CASE")
        twin = _with_document(role, limitations=["A different recorded limitation."])
        twin = twin.model_copy(update={"artifact_id": role.artifact_id + "_twin"})
        assert twin.document_json != role.document_json
        return (*artifacts, twin)

    _rewrite(monkeypatch, duplicate)
    with pytest.raises(ReportAuthorityError, match="native field dependency has conflicting"):
        repository.load_report_input_bundle(
            packet.assessment_id, adjudication_id=frozen.adjudication_id
        )


def test_a_role_ref_does_not_match_the_other_role_or_target(frozen_case):  # noqa: F811
    packet, repository, frozen = frozen_case
    bundle = repository.load_report_input_bundle(
        packet.assessment_id, adjudication_id=frozen.adjudication_id
    )
    cases = bundle.judge_resolutions_and_limitations.role_cases
    prosecution = next(c for c in cases if role_path(c)[0] == "PROSECUTION")
    defense_like = next(c for c in cases if role_path(c)[0] == "DEFENSE")
    ref = role_ref(bundle, prosecution).model_copy(update={"path": role_path(prosecution)})
    assert is_role_ref(ref, prosecution)
    other = ref.model_copy(update={"native_id": defense_like.case_id})
    assert not is_role_ref(other.model_copy(update={"path": role_path(defense_like)}), prosecution)
    moved = ref.model_copy(update={"path": ("PROSECUTION", "mcu_some_other_target")})
    assert not is_role_ref(moved, prosecution)
