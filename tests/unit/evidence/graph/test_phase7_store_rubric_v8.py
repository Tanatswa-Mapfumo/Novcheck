"""ADR-107: a frozen adjudication whose judge pair ran under rubric v8 re-verifies.

The stable witness carries a counterfactual that cannot set Gate D, so v8's order check
normalizes it away; the store must re-derive the resolved semantics the same way."""

import pytest

from novelty_harness.adjudication.method_registry import (
    DEFAULT_METHOD_SET,
    PHASE7_METHODS,
    registered_method,
)
from novelty_harness.adjudication.prompts import JUDGE_RUBRIC_VERSION_V8
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from tests.unit.adjudication import test_judge
from tests.unit.evidence.graph.test_phase7_store import _freeze_fixture


# Only v8: after the ADR-107 switch no method set makes v7 current, so a new v7 run is
# refused at registration (v7 frozen records still re-verify).
@pytest.fixture(params=[JUDGE_RUBRIC_VERSION_V8])
def v8_judge(monkeypatch, request):
    from novelty_harness.adjudication import gates, judge
    from novelty_harness.adjudication.counterfactual import (
        CounterfactualLocalization,
        counterfactual_choices,
    )
    from novelty_harness.evidence.graph import phase7_store
    from tests.unit.adjudication.test_roles import scope

    # The fixture's protocol judge port uses the default method set; select v8 there
    # for the judge only, everywhere current_method is asked (runs and the store).
    current = PHASE7_METHODS.current

    def judge_v8(role, method_set=DEFAULT_METHOD_SET):
        if role == "JUDGE_RUN" and method_set == DEFAULT_METHOD_SET:
            method = registered_method("JUDGE_RUN", request.param)
            assert method is not None
            return method
        return current(role, method_set)

    monkeypatch.setattr(PHASE7_METHODS, "current", judge_v8)
    # This Phase 6 fixture holds only direct matches, so no real counterfactual can name
    # a localized difference. Accept this one where it is validated (judge, gates,
    # store); the test is about the order check and the store's re-verification.
    for module in (judge, gates, phase7_store):
        monkeypatch.setattr(module, "validate_counterfactual", lambda packet, target, cf: cf)
    scripted = test_judge._scripted_judge

    def with_counterfactual(packet, prosecution, **changes):
        nearest = sorted(counterfactual_choices(packet, prosecution.target_id))[0]
        localization = CounterfactualLocalization(
            **scope(packet, prosecution.target_id),
            localization_id="p7cf_not_gate_capable",
            nearest_comparison_id=nearest,
            removed_element="a difference the comparison does not localize",
            substantial_equivalence_after_removal=False,
            reason="Removing it does not make the comparison equivalent",
        )
        return scripted(packet, prosecution, counterfactual=localization, **changes)

    monkeypatch.setattr(test_judge, "_scripted_judge", with_counterfactual)
    return request.param


def test_unusable_counterfactual_pair_reverifies(tmp_path, v8_judge) -> None:
    _, repository, run, proposed = _freeze_fixture(tmp_path)
    runs = [a for a in repository.load_phase7_artifacts(run.run_id) if a.kind == "JUDGE_RUN"]
    assert runs and all(f'"{v8_judge}"' in a.document_json for a in runs)
    assert all('"p7cf_not_gate_capable"' in a.document_json for a in runs)
    path = repository.engine.url.database
    repository.freeze_phase7_adjudication(run.run_id, proposed)
    repository.close()
    reopened = SqlAlchemyEvidenceGraphRepository(path)
    try:
        assert (
            reopened.load_frozen_adjudication(
                proposed.assessment_id, adjudication_id=proposed.adjudication_id
            )
            == proposed
        )
    finally:
        reopened.close()
