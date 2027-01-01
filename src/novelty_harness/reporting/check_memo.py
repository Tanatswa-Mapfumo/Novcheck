"""ADR-135 (Proposed): inside one report step, a pure check is not repeated on identical input.

Off unless a caller opens ``report_check_memo()``; then nothing changes but time.
Every store read, every upstream (Phase 6/7 freeze) revalidation and every
artifact binding check still runs in its own transaction, as ADR-041 requires.
Only a pure derivation or comparison is reused, and only when every input it
reads is identified by a full content digest that was just recomputed:

- the bundle by ``report_bundle_digest`` recomputed from the bundle object itself
  (a bundle whose stored digest field differs from its content is never reused);
- the compilation record by the canonical hash of its whole JSON form;
- a compiled report by the canonical hash of its whole JSON form;
- report artifacts by their ids, which the binding check proves equal to their
  content hash before any reuse.

A failing check is never stored, so it fails again on every call.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Generator, Hashable
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pydantic import BaseModel

    from novelty_harness.reporting.bundle import ReportBundle

RULE = "report-check-memo-v1"
_BUNDLES_KEPT = 2


class _Memo:
    def __init__(self) -> None:
        self.values: dict[tuple[Hashable, ...], object] = {}
        # Recently verified bundle objects, held so their ids cannot be reused.
        self.bundles: list[tuple[object, str]] = []
        self.hits = 0
        self.misses = 0


_MEMO: ContextVar[_Memo | None] = ContextVar("report_check_memo", default=None)


@contextmanager
def report_check_memo() -> Generator[_Memo, None, None]:
    """Reuse pure report checks on identical input until the block ends."""
    memo = _Memo()
    token = _MEMO.set(memo)
    try:
        yield memo
    finally:
        memo.values.clear()
        memo.bundles.clear()
        _MEMO.reset(token)


def active() -> bool:
    return _MEMO.get() is not None


def bundle_key(bundle: ReportBundle) -> str | None:
    """The bundle's content digest, recomputed; None when it differs from its field."""
    memo = _MEMO.get()
    if memo is None:
        return None
    for held, digest in memo.bundles:
        if held is bundle:
            return digest
    from novelty_harness.reporting.bundle import report_bundle_digest

    digest = report_bundle_digest(bundle)
    if digest != bundle.bundle_digest:
        return None
    memo.bundles = [*memo.bundles[-(_BUNDLES_KEPT - 1) :], (bundle, digest)]
    return digest


def forget_bundles() -> None:
    """Release the held bundle objects (before a large render, so they can be freed)."""
    memo = _MEMO.get()
    if memo is not None:
        memo.bundles.clear()


def model_key(model: BaseModel) -> str:
    """A full-content digest of the model's JSON-mode dump. The standard library only, as
    the Phase 1 reporting guard asks: for a JSON-mode dump this equals the runtime's
    canonical_hash (same json.dumps arguments), which a test checks on real report data.
    The key lives only in the open memo and is never written anywhere."""
    text = json.dumps(
        model.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def memoized[T](kind: str, key: tuple[Hashable, ...] | None, compute: Callable[[], T]) -> T:
    """compute() once per key while the memo is open; always compute when key is None."""
    memo = _MEMO.get()
    if memo is None or key is None:
        return compute()
    full = (kind, *key)
    if full in memo.values:
        memo.hits += 1
        return memo.values[full]  # type: ignore[return-value]
    value = compute()
    memo.values[full] = value
    memo.misses += 1
    return value


def keyed(*parts: Any) -> tuple[Hashable, ...] | None:
    """A key only when every part is known; one unknown part means no reuse."""
    return None if any(p is None for p in parts) else tuple(parts)
