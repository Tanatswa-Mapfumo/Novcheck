"""ADR-092: the report keys a role case by role and target as well as its case_id.

Every live run 15 first pass (17, 18 and 19 Dec) set case_id of every item, for both
roles, to the packet's own case ID. Phase 7 accepts that; the report used to key role
cases by case_id alone and refused the run ("native field dependency has conflicting
content"). Two different contents under the same role, target and case_id are still
refused."""

import json

import pytest

from novelty_harness.adjudication.roles import DefenseCase, ProsecutionCase
from novelty_harness.evidence.graph import report_input
from novelty_harness.reporting.bundle import (
    is_role_ref,
    native_ref,
    report_bundle_digest,
    role_path,
    role_ref,
)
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


# --- review fixes (19 Dec, Mac) -------------------------------------------------------


def _bundle(packet, repository, frozen):
    return repository.load_report_input_bundle(
        packet.assessment_id, adjudication_id=frozen.adjudication_id
    )


def _fallback(bundle):
    from novelty_harness.reporting.fallback import FALLBACK_VERSION, _render_fallback_for_run

    return [
        _render_fallback_for_run(bundle, "p8run_identity", q, version=FALLBACK_VERSION)
        for q in range(1, 10)
    ]


def test_is_role_ref_accepts_only_the_forms_the_report_builds(frozen_case):  # noqa: F811
    """The case's reference (empty path, or role and target for a repeated case_id) and
    its accepted-challenge field reference (that path, "challenges", an index)."""
    packet, repository, frozen = frozen_case
    bundle = _bundle(packet, repository, frozen)
    cases = bundle.judge_resolutions_and_limitations.role_cases
    prosecution = next(c for c in cases if isinstance(c, ProsecutionCase) and c.challenges)
    defense = next(c for c in cases if isinstance(c, DefenseCase))
    ref = role_ref(bundle, prosecution)
    base = role_path(prosecution)
    for path in ((), base, ("challenges", 0), (*base, "challenges", 0)):
        assert is_role_ref(ref.model_copy(update={"path": path}), prosecution), path
    count = len(prosecution.challenges)
    refused = (
        ("x",),  # any other first element (accepted before this fix)
        ("limitations",),
        ("challenges",),
        ("challenges", "0"),  # an index is an int
        ("challenges", count),  # no such challenge
        ("challenges", 0, "argument_id"),  # deeper than the report builds
        ("points", 0),
        ("PROSECUTION",),
        (base[0], base[1], "points", 0),
        ("DEFENSE", prosecution.target_id),
        ("DEFENSE", prosecution.target_id, "challenges", 0),
        ("PROSECUTION", "mcu_some_other_target", "challenges", 0),
        (*base, *base),
        ("challenges", 0, *base),
    )
    for path in refused:
        assert not is_role_ref(ref.model_copy(update={"path": path}), prosecution), path
    # A defence case has no challenge field reference.
    defense_ref = role_ref(bundle, defense)
    assert is_role_ref(defense_ref, defense)
    for path in (("challenges", 0), ("points", 0), (*role_path(defense), "points", 0)):
        assert not is_role_ref(defense_ref.model_copy(update={"path": path}), defense), path


def test_unique_case_ids_build_the_same_report_with_and_without_adr092(
    frozen_case,  # noqa: F811
    monkeypatch,
):
    """Cross-version: with distinct case_ids, ADR-092's keying changes nothing. The
    pre-ADR-092 code is restored in place (empty role path, lookup by case_id alone,
    obligation match by native_id) and the bundle digest, the bundle and every
    fallback section are identical."""
    from novelty_harness.reporting import bundle as bundle_module
    from novelty_harness.reporting import fallback

    packet, repository, frozen = frozen_case
    cases_before = _bundle(packet, repository, frozen).judge_resolutions_and_limitations
    assert len({c.case_id for c in cases_before.role_cases}) == len(cases_before.role_cases)
    now = _bundle(packet, repository, frozen)
    now_sections = _fallback(now)

    def old_role_ref(bundle, case):
        return native_ref(bundle, AuthorityKind.ROLE, native_id=case.case_id)

    def old_is_role_ref(ref, case):
        return ref.native_id == case.case_id

    with monkeypatch.context() as patch:
        patch.setattr(report_input, "role_ref_path", lambda case, repeated: ())
        patch.setattr(bundle_module, "role_ref", old_role_ref)  # obligations, uncertainty
        patch.setattr(fallback, "role_ref", old_role_ref)
        patch.setattr(fallback, "is_role_ref", old_is_role_ref)
        before = _bundle(packet, repository, frozen)
        before_sections = _fallback(before)
    assert report_bundle_digest(before) == report_bundle_digest(now) == now.bundle_digest
    assert before.bundle_digest == now.bundle_digest and before == now
    assert any(o.requirement_kind == "ACCEPTED_CHALLENGE" for o in now.coverage_obligations)
    assert [s.model_dump(mode="json") for s in before_sections] == [
        s.model_dump(mode="json") for s in now_sections
    ]


def test_a_case_and_argument_id_repeated_across_targets_and_roles_stay_apart(
    frozen_case,  # noqa: F811
    monkeypatch,
):
    """Every role case on two targets shares one case_id, and both targets' cases carry
    the same prosecution argument ID and the same defence point ID. The report keeps one
    reference per role and target, binds the judge's accepted challenge only to its own
    target's prosecution case, and renders that case's challenge."""
    packet, repository, frozen = frozen_case
    bundle = _bundle(packet, repository, frozen)
    cases = bundle.judge_resolutions_and_limitations.role_cases
    accepted = next(
        r
        for r in bundle.judge_resolutions_and_limitations.judge_resolutions
        if r.resolved_semantics is not None and r.resolved_semantics.accepted_challenge_ids
    )
    home = accepted.target_id
    source = next(c for c in cases if isinstance(c, ProsecutionCase) and c.target_id == home)
    point_source = next(c for c in cases if isinstance(c, DefenseCase) and c.points)
    assert point_source.target_id == home
    other = next(c.target_id for c in cases if c.target_id != home)
    argument = source.challenges[0]
    point = point_source.points[0]

    def repeat(artifacts):
        changed = []
        for artifact in artifacts:
            if artifact.kind not in ROLE_KINDS:
                changed.append(artifact)
                continue
            document = json.loads(artifact.document_json) | {"case_id": packet.case_id}
            if document["target_id"] == other and artifact.kind == "PROSECUTION_CASE":
                copy = argument.model_copy(update={"target_id": other}).model_dump(mode="json")
                document["challenges"] = [copy]
            if document["target_id"] == other and artifact.kind == "DEFENSE_CASE":
                copy = point.model_copy(update={"target_id": other}).model_dump(mode="json")
                document["points"] = [copy]
            changed.append(artifact.model_copy(update={"document_json": json.dumps(document)}))
        return tuple(changed)

    _rewrite(monkeypatch, repeat)
    bundle = _bundle(packet, repository, frozen)
    cases = bundle.judge_resolutions_and_limitations.role_cases
    assert {c.case_id for c in cases} == {packet.case_id}
    twins = [c for c in cases if c.target_id in (home, other)]
    assert len(twins) == 4
    assert {
        a.argument_id for c in twins if isinstance(c, ProsecutionCase) for a in c.challenges
    } == {argument.argument_id}
    assert {p.defense_id for c in twins if isinstance(c, DefenseCase) for p in c.points} == {
        point.defense_id
    }
    refs = {(role_path(c), role_ref(bundle, c)) for c in twins}
    assert {path for path, _ in refs} == {
        ("PROSECUTION", home),
        ("PROSECUTION", other),
        ("DEFENSE", home),
        ("DEFENSE", other),
    }
    assert all(ref.path == path for path, ref in refs)
    assert len({ref.digest for _, ref in refs}) == 4
    # Each reference matches its own case only.
    for case in twins:
        own = role_ref(bundle, case)
        assert [c for c in twins if is_role_ref(own, c)] == [case]
    # The accepted challenge binds to its own target's prosecution case only.
    bases = [
        r
        for o in bundle.coverage_obligations
        if o.requirement_kind == "ACCEPTED_CHALLENGE"
        for r in o.authority_refs
        if r.kind == AuthorityKind.ROLE
    ]
    assert [r.path for r in bases] == [("PROSECUTION", home, "challenges", 0)]
    assert [r.target.id for r in bases if r.target is not None] == [home]
    assert [c for c in cases if is_role_ref(bases[0], c)] == [
        next(c for c in twins if isinstance(c, ProsecutionCase) and c.target_id == home)
    ]
    # Uncertainty items of the two targets' cases keep distinct references.
    from novelty_harness.reporting.uncertainty import project_uncertainty

    role_items = [
        r
        for item in project_uncertainty(bundle)
        for r in item.authority_refs
        if r.kind == AuthorityKind.ROLE and r.native_id == packet.case_id
    ]
    assert {tuple(r.path[:2]) for r in role_items} <= {path for path, _ in refs}
    sections = _fallback(bundle)
    texts = [b.text for s in sections for b in s.draft.blocks]
    assert any("Independently accepted challenge" in t for t in texts)
