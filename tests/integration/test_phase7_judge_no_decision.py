"""ADR-099 end to end: a refused judge answer is recorded and the run freezes.

The 19 Dec live shape (a schema-invalid first answer, its one retry refused by the
retry guard) under ``phase7_judge_no_decision=record-v1``: the run goes on, freezes,
reloads, and the reader report states the part's refusal. A transport failure still
ends the run, and without the selector the live shape still ends it as before.
"""

import asyncio
import json
from dataclasses import replace

import pytest

from novelty_harness.adjudication.batch_prompts import SCHEMA_RULE
from novelty_harness.adjudication.judge_no_decision import (
    JUDGE_NO_DECISION_KEY,
    JUDGE_NO_DECISION_KIND,
    RECORD_NOTE,
    JudgeNoDecision,
    no_decision_code,
    with_record_id,
)
from novelty_harness.adjudication.models import Phase7RunState
from novelty_harness.adjudication.repository import Phase7AuthorityError
from novelty_harness.application.phase7 import run_phase7
from novelty_harness.application.phase7_model_adapter import (
    EvidenceJudgeModelAdapter,
    Phase7ModelOutputError,
)
from novelty_harness.domain.enums import VerdictState
from novelty_harness.evidence.graph.sqlalchemy_repository import SqlAlchemyEvidenceGraphRepository
from novelty_harness.ports.models import LLMCallConfig
from novelty_harness.runtime.semantic import reask
from novelty_harness.runtime.semantic.structured import SemanticRunner
from tests.fixtures.step_reask import QueuedLLM, blocks
from tests.integration.test_phase6_evidence_pipeline import graph_database
from tests.integration.test_phase7_slice import _real_ports
from tests.unit.adjudication.test_judge import _scripted_judge
from tests.unit.adjudication.test_judge_no_decision import FailingLLM
from tests.unit.adjudication.test_roles import build_packet, valid_case

RECORD = {JUDGE_NO_DECISION_KEY: RECORD_NOTE}
ORDERS = [("A", "B"), ("B", "A")]


def valid_answer(packet):
    return _scripted_judge(packet, valid_case(packet)).finding.model_dump(mode="json")


def uncertain_answer(packet):
    """A judge that settles nothing: every shown argument uncertain, no proposal."""

    def reply(context):
        shown = json.loads(blocks(("phase7_judge", None, context))["blinded_arguments"])
        return valid_answer(packet) | {
            "accepted_challenge_ids": [],
            "phase6_basis_ids": [],
            "proposed_gate_c": None,
            "proposed_gate_d": None,
            "uncertain_challenge_ids": [item["argument"]["argument_id"] for item in shown],
        }

    return reply


def live_shape(packet):
    answer = valid_answer(packet)
    return [answer | {"reason": 5}, answer | {"proposed_gate_c": "NO_DIRECT_IN_REVIEWED_SCOPE"}]


def run(tmp_path, *, default, queued=None, metadata=RECORD, provider_type=QueuedLLM):
    """``default`` and ``queued`` build the judge's answers from the run's packet."""
    packet = build_packet(tmp_path)
    repository = SqlAlchemyEvidenceGraphRepository(graph_database(tmp_path))
    provider = provider_type(
        {"phase7_judge": default(packet)},
        {"phase7_judge": list(queued(packet)) if queued is not None else []},
    )
    runner = SemanticRunner(provider, LLMCallConfig(metadata=metadata))
    judge = EvidenceJudgeModelAdapter(runner, reask=reask.StepReask())
    ports = replace(_real_ports(packet), judge=judge)
    try:
        frozen = asyncio.run(
            run_phase7(
                packet.assessment_id,
                context_id=packet.assessment_context_id,
                repository=repository,
                ports=ports,
            )
        )
    except Exception as error:  # noqa: BLE001 - the caller asserts what ended the run
        return packet, repository, error, provider, runner
    return packet, repository, frozen, provider, runner


def target_of(frozen, packet):
    return next(f for f in frozen.target_findings if f.target_id == valid_case(packet).target_id)


def gates(repository, frozen, target_id):
    return {
        a.kind: json.loads(a.document_json)["state"]
        for a in repository.load_phase7_artifacts(frozen.run_id)
        if a.kind in {"GATE_C", "GATE_D"} and a.target_id == target_id
    }


def test_live_shape_is_recorded_and_the_run_freezes(tmp_path):
    from tests.unit.reporting.test_ir import build_ir, compiled_shape

    packet, repository, frozen, provider, runner = run(
        tmp_path, default=valid_answer, queued=live_shape
    )
    try:
        assert not isinstance(frozen, Exception), frozen
        # Frozen; with every part unassessable the run is recorded as ABSTAINED.
        assert repository.load_phase7_run(frozen.run_id).state in {
            Phase7RunState.FROZEN,
            Phase7RunState.ABSTAINED,
        }
        # Stores verify on load: the record is re-checked with the whole frozen run.
        assert frozen == repository.load_frozen_adjudication(
            packet.assessment_id, adjudication_id=frozen.adjudication_id
        )
        artifacts = repository.load_phase7_artifacts(frozen.run_id)
        records = [
            JudgeNoDecision.model_validate_json(a.document_json)
            for a in artifacts
            if a.kind == JUDGE_NO_DECISION_KIND
        ]
        assert len(records) == 1
        record = records[0]
        assert record.order == ("A", "B")
        assert record.refusal.kind == "GUARD"
        assert record.refusal.first_rule == SCHEMA_RULE
        assert record.refusal.final_rule == reask.STEP_VERDICT_CHANGED
        judge_audits = [a for a in runner.audits if a.task_name == "phase7_judge"]
        assert [a.response_hash for a in record.refusal.attempts] == [
            a.response_hash for a in judge_audits[:2]
        ]
        # The other order was still asked and is kept, unused: no comparison, no
        # resolution, and the target is order-unstable, so nothing can rise from it.
        assert len(provider.requests) == 3
        assert len(frozen.judge_run_ids) == 1
        assert not frozen.counterbalance_comparison_ids
        assert not frozen.judge_resolution_ids
        assert record.record_id not in frozen.judge_run_ids
        finding = target_of(frozen, packet)
        assert finding.verdict == VerdictState.UNASSESSABLE
        assert no_decision_code(record.refusal) in finding.limiting_factors

        # The store refuses a record it cannot bind: a rule that is not a fixed
        # constant, or a configuration without the selector.
        from novelty_harness.evidence.graph.phase7_store import (
            _check_judge_no_decision,
            _committed_dispute_arguments,
        )

        dispute, arguments = _committed_dispute_arguments(artifacts, packet, record.dispute_id)
        _check_judge_no_decision(
            record, frozen.run_id, packet, dispute, arguments, artifacts, frozen=True
        )
        forged = (
            record.model_copy(
                update={"refusal": record.refusal.model_copy(update={"first_rule": "x"})}
            ),
            with_record_id(record.model_copy(update={"order": ("B", "A")})),
            with_record_id(record.model_copy(update={"configuration_id": "p7arg_other"})),
        )
        for bad in forged:
            with pytest.raises(Phase7AuthorityError):
                _check_judge_no_decision(
                    bad, frozen.run_id, packet, dispute, arguments, artifacts, frozen=True
                )

        # The report states it for that part, in plain words.
        bundle = repository.load_report_input_bundle(
            packet.assessment_id, adjudication_id=frozen.adjudication_id
        )
        data = _ir_data(repository, bundle, frozen)
        case = type("Case", (), {"bundle": bundle})
        report = compiled_shape(build_ir(case, data), data)
        from novelty_harness.reporting import reader

        renditions = reader.render_reader_report(report)
        reader.validate_reader_renditions(report, renditions)
        sentence = (
            "The judge's answer for this part could not be used: the answer did not "
            "match the required answer format, and its one retry was refused because the "
            "retry changed the decision the first answer had given, which a retry may not do"
        )
        assert sentence in renditions.summary
        assert sentence in renditions.evidence
    finally:
        repository.close()


def _ir_data(repository, bundle, frozen):
    """As tests/unit/reporting/test_ir.ir_case, for this bundle."""
    from novelty_harness.reporting.artifacts import ReportArtifactKind, make_report_artifact
    from novelty_harness.reporting.citations import build_citation_registry
    from novelty_harness.reporting.execution import ReportCompilationConfiguration
    from novelty_harness.reporting.fallback import FallbackRecord, render_fallback_section
    from novelty_harness.reporting.models import ReportOptions
    from novelty_harness.reporting.plan import build_coverage_plan

    c = repository.begin_report_compilation(
        bundle.scope.assessment_id,
        adjudication_id=frozen.adjudication_id,
        options=ReportOptions(compact_summary=True),
        configuration=ReportCompilationConfiguration(),
        attempt_token="judge-no-decision",
    )
    plan = build_coverage_plan(bundle, c)
    repository.record_report_artifact(
        c.compilation_id,
        make_report_artifact(
            c, ReportArtifactKind.PLAN, plan, method_version="p8-plan-firewall-v1"
        ),
    )
    for question in range(1, 10):
        section = render_fallback_section(bundle, c, question_id=question)
        document = FallbackRecord(
            scope=c.scope,
            compilation_id=c.compilation_id,
            question_id=question,
            bundle_digest=bundle.bundle_digest,
            section=section,
        )
        repository.record_report_artifact(
            c.compilation_id,
            make_report_artifact(
                c, ReportArtifactKind.FALLBACK, document, method_version="p8-fallback-v1"
            ),
        )
    artifacts = repository.load_report_artifacts(c.compilation_id)
    sections = tuple(
        sorted(
            (a.document.section for a in artifacts if isinstance(a.document, FallbackRecord)),
            key=lambda section: section.draft.question_id,
        )
    )
    return c, sections, build_citation_registry(sections, bundle), artifacts


def test_no_judge_decision_is_never_stronger_than_an_uncertain_judge(tmp_path):
    p1, uncertain_repo, uncertain, _, _ = run(tmp_path / "uncertain", default=uncertain_answer)
    p2, undecided_repo, undecided, _, _ = run(
        tmp_path / "undecided", default=valid_answer, queued=live_shape
    )
    try:
        assert not isinstance(uncertain, Exception), uncertain
        assert not isinstance(undecided, Exception), undecided
        with_judge = target_of(uncertain, p1)
        without = target_of(undecided, p2)
        # The weakest verdict and language, whatever the uncertain judge allowed.
        assert without.verdict == VerdictState.UNASSESSABLE
        assert [p.value for p in without.language_permission] == ["ABSTENTION"]
        assert not without.decisive_phase6_ids and not without.supporting_phase6_ids
        assert set(without.limiting_factors) >= set(with_judge.limiting_factors) - {
            c for c in with_judge.limiting_factors if c.startswith("judge_")
        }
        # Gates C and D take nothing from either judge: the same Phase 6 states.
        assert gates(undecided_repo, undecided, without.target_id) == gates(
            uncertain_repo, uncertain, with_judge.target_id
        )
    finally:
        uncertain_repo.close()
        undecided_repo.close()


@pytest.mark.parametrize("case", ["transport", "default-selector"])
def test_transport_failure_and_default_selector_still_end_the_run(tmp_path, case):
    if case == "transport":
        kwargs = {"default": valid_answer, "provider_type": FailingLLM}
    else:
        kwargs = {"default": valid_answer, "queued": live_shape, "metadata": {}}
    given, repository, outcome, _, _ = run(tmp_path, **kwargs)
    try:
        assert isinstance(outcome, Phase7ModelOutputError)
        assert outcome.refusal is None
        run_id = _failed_run_id(repository, given)
        assert repository.load_phase7_run(run_id).state == Phase7RunState.FAILED
        artifacts = repository.load_phase7_artifacts(run_id)
        assert any(a.kind == "DISPUTE" for a in artifacts)  # it did reach the judges
        assert not any(a.kind == JUDGE_NO_DECISION_KIND for a in artifacts)
    finally:
        repository.close()


def _failed_run_id(repository, packet):
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from novelty_harness.evidence.graph.phase7_models import Phase7ArtifactRow

    with Session(repository.engine) as session:
        ids = set(
            session.scalars(
                select(Phase7ArtifactRow.run_id).where(
                    Phase7ArtifactRow.context_id == packet.assessment_context_id
                )
            )
        )
    (run_id,) = ids
    return run_id
