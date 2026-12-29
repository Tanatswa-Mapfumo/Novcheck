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
    report_check_memo,
)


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
