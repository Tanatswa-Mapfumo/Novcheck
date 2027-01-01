"""ADR-135 (Proposed): pure report checks are reused only on identical input."""

from types import SimpleNamespace
from typing import Any

import pytest

from novelty_harness.reporting import bundle as bundle_module
from novelty_harness.reporting.check_memo import (
    active,
    bundle_key,
    keyed,
    memoized,
    model_key,
    report_check_memo,
)
from tests.unit.reporting.test_obligations import report_case as _report_case
from tests.unit.reporting.test_plan import compilation as _compilation

report_case = _report_case
compilation = _compilation


def _counter() -> tuple[list[int], Any]:
    calls: list[int] = []

    def compute() -> int:
        calls.append(1)
        return len(calls)

    return calls, compute


def test_off_by_default_every_call_computes(request: pytest.FixtureRequest) -> None:
    if request.config.getoption("--report-check-memo"):
        pytest.skip("this run opens the memo for every test")
    calls, compute = _counter()
    assert not active()
    assert bundle_key(SimpleNamespace(bundle_digest="x")) is None  # type: ignore[arg-type]
    memoized("k", ("a",), compute)
    memoized("k", ("a",), compute)
    assert len(calls) == 2


def test_one_computation_per_key_while_open() -> None:
    calls, compute = _counter()
    with report_check_memo() as memo:
        assert memoized("k", ("a",), compute) == 1
        assert memoized("k", ("a",), compute) == 1
        assert memoized("k", ("b",), compute) == 2
        assert memoized("other", ("a",), compute) == 3
        assert (memo.hits, memo.misses) == (1, 3)
    assert not active()
    memoized("k", ("a",), compute)
    assert len(calls) == 4


def test_an_unknown_key_part_means_no_reuse() -> None:
    calls, compute = _counter()
    with report_check_memo():
        memoized("k", keyed("a", None), compute)
        memoized("k", keyed("a", None), compute)
    assert len(calls) == 2


def test_a_failure_is_never_stored() -> None:
    def fail() -> None:
        raise ValueError("differs")

    with report_check_memo():
        for _ in range(2):
            with pytest.raises(ValueError, match="differs"):
                memoized("k", ("a",), fail)


def test_a_bundle_is_keyed_by_its_recomputed_content(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[object] = []

    def digest(bundle: Any) -> str:
        seen.append(bundle)
        return bundle.content

    monkeypatch.setattr(bundle_module, "report_bundle_digest", digest)
    honest = SimpleNamespace(bundle_digest="d1", content="d1")
    stale = SimpleNamespace(bundle_digest="d1", content="d2")
    with report_check_memo():
        assert bundle_key(honest) == "d1"  # type: ignore[arg-type]
        assert bundle_key(honest) == "d1"  # type: ignore[arg-type]
        assert seen == [honest]
        # its digest field claims d1, but its content is d2: never reused
        assert bundle_key(stale) is None  # type: ignore[arg-type]


def test_different_inputs_are_different_keys() -> None:
    calls, compute = _counter()
    with report_check_memo():
        for key in (
            ("r1", "b1", "c1", ("x",)),
            ("r1", "b1", "c2", ("x",)),
            ("r1", "b1", "c1", ("x", "y")),
        ):
            memoized("report_ir", key, compute)
    assert len(calls) == 3


def test_real_fallback_checks_are_reused_and_a_forgery_still_fails(
    report_case, compilation
) -> None:
    """Reaches the memoized checks: the fallback section, directly and through the store."""
    from novelty_harness.reporting.artifacts import ReportArtifactKind, make_report_artifact
    from novelty_harness.reporting.fallback import (
        FallbackRecord,
        render_fallback_section,
        validate_fallback_section,
    )
    from novelty_harness.reporting.models import ReportProposalError
    from novelty_harness.reporting.repository import ReportAuthorityError

    bundle = report_case.bundle
    section = render_fallback_section(bundle, compilation, question_id=1)
    forged_text = section.model_copy(
        update={
            "draft": section.draft.model_copy(
                update={
                    "blocks": (
                        section.draft.blocks[0].model_copy(update={"text": "Definitely novel"}),
                        *section.draft.blocks[1:],
                    )
                }
            )
        }
    )
    with report_check_memo() as memo:
        validate_fallback_section(section, bundle, compilation)
        validate_fallback_section(section, bundle, compilation)
        assert (memo.hits, memo.misses) == (1, 1)
        # the expected value is reused; the comparison is not, so a forgery still fails
        for _ in range(2):
            with pytest.raises(ReportProposalError):
                validate_fallback_section(forged_text, bundle, compilation)

        record = FallbackRecord(
            scope=compilation.scope,
            compilation_id=compilation.compilation_id,
            question_id=1,
            bundle_digest=bundle.bundle_digest,
            section=section,
        )
        artifact = make_report_artifact(
            compilation, ReportArtifactKind.FALLBACK, record, method_version="p8-fallback-v1"
        )
        repository = report_case.repository
        before = memo.hits
        repository.record_report_artifact(compilation.compilation_id, artifact)
        assert artifact in repository.load_report_artifacts(compilation.compilation_id)
        assert memo.hits > before  # the store's rebuilt bundle has the same content
        forged = make_report_artifact(
            compilation,
            ReportArtifactKind.FALLBACK,
            record.model_copy(update={"section": section.model_copy(update={"claims": ()})}),
            method_version="p8-fallback-v1",
        )
        for _ in range(2):
            with pytest.raises(ReportAuthorityError):
                repository.record_report_artifact(compilation.compilation_id, forged)


def test_model_key_is_the_runtime_canonical_hash_and_is_never_written(
    report_case, compilation
) -> None:
    """The memo key is built with the standard library only (Phase 1 reporting guard). On
    real report data it equals the runtime's canonical_hash of the same JSON-mode dump,
    and no stored artifact carries it."""
    from novelty_harness.reporting.artifacts import ReportArtifactKind, make_report_artifact
    from novelty_harness.reporting.fallback import FallbackRecord, render_fallback_section
    from novelty_harness.runtime.tracing.hashing import canonical_hash

    bundle = report_case.bundle
    section = render_fallback_section(bundle, compilation, question_id=1)
    models = (bundle, compilation, section, *bundle.language_envelopes, *bundle.target_findings)
    assert len(models) > 3
    for model in models:
        assert model_key(model) == canonical_hash(model.model_dump(mode="json"))

    record = FallbackRecord(
        scope=compilation.scope,
        compilation_id=compilation.compilation_id,
        question_id=1,
        bundle_digest=bundle.bundle_digest,
        section=section,
    )
    artifact = make_report_artifact(
        compilation, ReportArtifactKind.FALLBACK, record, method_version="p8-fallback-v1"
    )
    key = model_key(compilation)  # the key the memo builds from a model (fallback, store)
    with report_check_memo() as memo:
        report_case.repository.record_report_artifact(compilation.compilation_id, artifact)
        stored = report_case.repository.load_report_artifacts(compilation.compilation_id)
        held = {part for k in memo.values for part in k if isinstance(part, str)}
    assert key in held
    written = "".join(a.model_dump_json() for a in stored)
    assert stored and key not in written
