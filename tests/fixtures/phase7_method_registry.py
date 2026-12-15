"""Test-only Phase 7 method registries. Never shipped; nothing here is a real method.

``SHIPPED`` is captured at import, before any test substitutes the module registry.
A synthetic method copies a shipped entry's schema and rule set under a new version
with visibly synthetic instruction text, so its request bytes differ from today's.
"""

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace

from novelty_harness.adjudication import method_registry
from novelty_harness.adjudication.method_registry import (
    Phase7Method,
    Phase7MethodRegistry,
    Phase7MethodRole,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash

SHIPPED = method_registry.PHASE7_METHODS


def synthetic_method(
    role: Phase7MethodRole, version: str, *, item_prompt_version: str | None = None
) -> Phase7Method:
    shipped = SHIPPED.current(role)
    instruction = f"SYNTHETIC TEST METHOD {version}. " + shipped.instruction
    return replace(
        shipped,
        version=version,
        instruction=instruction,
        instruction_hash=canonical_hash(instruction),
        item_prompt_version=(
            shipped.item_prompt_version if item_prompt_version is None else item_prompt_version
        ),
    )


def registry_with(
    *extra: Phase7Method, current: Mapping[Phase7MethodRole, str] | None = None
) -> Phase7MethodRegistry:
    # The shipped non-default method sets (ADR-065) are kept unchanged.
    return Phase7MethodRegistry(
        (*SHIPPED.methods, *extra),
        {**SHIPPED.current_versions, **(current or {})},
        {name: members for name, members in SHIPPED.method_sets.items() if name != "default"},
    )


@contextmanager
def substituted(registry: Phase7MethodRegistry) -> Iterator[None]:
    """Substitute the module registry; restore the shipped one even on failure."""
    method_registry.PHASE7_METHODS = registry
    try:
        yield
    finally:
        method_registry.PHASE7_METHODS = SHIPPED
