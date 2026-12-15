"""Phase 7 method registry: each (role, version) keeps its complete frozen method.

Frozen records are re-verified against the method named by their own stored version,
not against whichever version new runs currently use. An unregistered version is
rejected. Selecting the version for a *new* run is unchanged: it is always the
registry's current entry for the role, and registration paths still require it.

The registry is seeded only with today's methods. Their instruction hashes are pinned
here as literals and re-checked when the registry is built; their output schema hashes
are pinned here and checked against the live response models by unit tests. A later
version is added as a new entry; an existing entry is never edited.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from novelty_harness.adjudication.prompts import (
    BATCH_INSTRUCTION_SUFFIX,
    DEFENDER_INSTRUCTION,
    DEFENDER_PROMPT_VERSION,
    JUDGE_INSTRUCTION,
    JUDGE_RUBRIC_VERSION,
    PROSECUTOR_INSTRUCTION,
    PROSECUTOR_PROMPT_VERSION,
    REBUTTAL_INSTRUCTION,
    REBUTTAL_PROMPT_VERSION,
    SELECTED_TARGET_SUFFIX,
)
from novelty_harness.runtime.tracing.hashing import canonical_hash

Phase7MethodRole = Literal[
    "PROSECUTION_CASE",
    "DEFENSE_CASE",
    "REBUTTAL",
    "JUDGE_RUN",
    "BATCH_PROSECUTION",
    "BATCH_DEFENSE",
]
PHASE7_METHOD_ROLES: tuple[Phase7MethodRole, ...] = (
    "PROSECUTION_CASE",
    "DEFENSE_CASE",
    "REBUTTAL",
    "JUDGE_RUN",
    "BATCH_PROSECUTION",
    "BATCH_DEFENSE",
)
# The native validator rule sets a registered method may name. Today's validators are
# one rule set; a later rule change adds a new id rather than editing this one.
PHASE7_VALIDATION_RULE_SETS = frozenset({"p7-validators-v1"})
# Each batch role carries per-target items of exactly one single-role method.
BATCH_ITEM_ROLE: Mapping[Phase7MethodRole, Phase7MethodRole] = MappingProxyType(
    {"BATCH_PROSECUTION": "PROSECUTION_CASE", "BATCH_DEFENSE": "DEFENSE_CASE"}
)


@dataclass(frozen=True, slots=True)
class Phase7Method:
    """One complete frozen Phase 7 method; never edited once registered."""

    role: Phase7MethodRole
    version: str
    instruction: str
    instruction_hash: str
    output_schema_hash: str
    rule_set_id: str
    # Batch methods only: the task name and the per-target item prompt version.
    task_name: str | None = None
    item_prompt_version: str | None = None


class Phase7MethodRegistry:
    """Immutable (role, version) → method map plus the current version per role."""

    def __init__(
        self, methods: Iterable[Phase7Method], current: Mapping[Phase7MethodRole, str]
    ) -> None:
        by_key: dict[tuple[Phase7MethodRole, str], Phase7Method] = {}
        for method in methods:
            key = (method.role, method.version)
            if key in by_key:
                raise ValueError("Phase 7 method version is registered twice")
            if not method.version.strip():
                raise ValueError("Phase 7 method version is blank")
            if method.instruction_hash != canonical_hash(method.instruction):
                raise ValueError("Phase 7 method instruction differs from its pinned hash")
            if method.rule_set_id not in PHASE7_VALIDATION_RULE_SETS:
                raise ValueError("Phase 7 method names an unknown validation rule set")
            is_batch = method.role in BATCH_ITEM_ROLE
            if is_batch != (method.task_name is not None) or is_batch != (
                method.item_prompt_version is not None
            ):
                raise ValueError("Phase 7 batch method identity is incomplete")
            by_key[key] = method
        for method in by_key.values():
            if method.item_prompt_version is not None and (
                (BATCH_ITEM_ROLE[method.role], method.item_prompt_version) not in by_key
            ):
                raise ValueError("Phase 7 batch item method is not registered")
        if set(current) != set(PHASE7_METHOD_ROLES) or any(
            (role, version) not in by_key for role, version in current.items()
        ):
            raise ValueError("Phase 7 current methods must be registered for every role")
        for batch_role, item_role in BATCH_ITEM_ROLE.items():
            if by_key[(batch_role, current[batch_role])].item_prompt_version != current[item_role]:
                raise ValueError("Phase 7 current batch items must use the current role method")
        self._methods = MappingProxyType(by_key)
        self._current = MappingProxyType(dict(current))

    @property
    def methods(self) -> tuple[Phase7Method, ...]:
        return tuple(self._methods.values())

    @property
    def current_versions(self) -> Mapping[Phase7MethodRole, str]:
        return self._current

    def lookup(self, role: Phase7MethodRole, version: str) -> Phase7Method | None:
        return self._methods.get((role, version))

    def current(self, role: Phase7MethodRole) -> Phase7Method:
        return self._methods[(role, self._current[role])]


_VALIDATORS_V1 = "p7-validators-v1"

PHASE7_METHODS = Phase7MethodRegistry(
    (
        Phase7Method(
            role="PROSECUTION_CASE",
            version="p7-prosecutor-v3",
            instruction=PROSECUTOR_INSTRUCTION + SELECTED_TARGET_SUFFIX,
            instruction_hash="65a6cec34607a0107e4d5931ec49bf73d42c5755ca87b6ba3786f21c99bb0447",
            output_schema_hash="8061abe99e6a66fa70d61d9af183acef27e846f276cd177fc1d905b3f858988e",
            rule_set_id=_VALIDATORS_V1,
        ),
        Phase7Method(
            role="DEFENSE_CASE",
            version="p7-defender-v3",
            instruction=DEFENDER_INSTRUCTION + SELECTED_TARGET_SUFFIX,
            instruction_hash="265807595a5f898e493fedc6de8b9e709761f96c2cded82937ac2012c318249d",
            output_schema_hash="309b2b3dde2d34aebdd5b23896a9fb4491c6422f663d551a4a63c14557472d54",
            rule_set_id=_VALIDATORS_V1,
        ),
        Phase7Method(
            role="REBUTTAL",
            version="p7-rebuttal-v3",
            instruction=REBUTTAL_INSTRUCTION,
            instruction_hash="1007ccc8c52fda134e2b0c8ebfe51c484c8782001856624b13b6194dc322d32d",
            output_schema_hash="82316e26f18a34e81a9dbb76e0171611c1899e153f3560067e50b8cc7cdc8efd",
            rule_set_id=_VALIDATORS_V1,
        ),
        Phase7Method(
            role="JUDGE_RUN",
            version="p7-judge-rubric-v3",
            instruction=JUDGE_INSTRUCTION,
            instruction_hash="96ecdc6d07a494316fdac61448661b830e6404b6cb7b83e4e6c5d26b02c64ea2",
            output_schema_hash="ff78d47303090211234e54f956760e5b31d0fb8ff984a27ef97f2ede4c814d31",
            rule_set_id=_VALIDATORS_V1,
        ),
        Phase7Method(
            role="BATCH_PROSECUTION",
            version="p7-batch-prosecution-v2",
            instruction=PROSECUTOR_INSTRUCTION + BATCH_INSTRUCTION_SUFFIX,
            instruction_hash="2669a69a04154cd73d1d7fc0ca27e382b5f626462f517b7a699ada11f0a98289",
            output_schema_hash="6b65d39817c8b49a71f750cb397caf763196d526f6b5f49668fb1af3419b6053",
            rule_set_id=_VALIDATORS_V1,
            task_name="phase7_batch_prosecution",
            item_prompt_version="p7-prosecutor-v3",
        ),
        Phase7Method(
            role="BATCH_DEFENSE",
            version="p7-batch-defense-v2",
            instruction=DEFENDER_INSTRUCTION + BATCH_INSTRUCTION_SUFFIX,
            instruction_hash="307cc36fb34dfc327268763b9844f0440e145cbd2296276d5cbe35dd57386709",
            output_schema_hash="b6d4722043064d5080abccb6bc5e6caafc117ebb82b815a5b0f21c832792bdba",
            rule_set_id=_VALIDATORS_V1,
            task_name="phase7_batch_defense",
            item_prompt_version="p7-defender-v3",
        ),
    ),
    {
        "PROSECUTION_CASE": PROSECUTOR_PROMPT_VERSION,
        "DEFENSE_CASE": DEFENDER_PROMPT_VERSION,
        "REBUTTAL": REBUTTAL_PROMPT_VERSION,
        "JUDGE_RUN": JUDGE_RUBRIC_VERSION,
        "BATCH_PROSECUTION": "p7-batch-prosecution-v2",
        "BATCH_DEFENSE": "p7-batch-defense-v2",
    },
)


def registered_method(role: Phase7MethodRole, version: str) -> Phase7Method | None:
    """The frozen method a stored record names, or ``None`` when unregistered.

    Reads the module registry at call time so a test may substitute a registry.
    """
    return PHASE7_METHODS.lookup(role, version)


def require_registered_method(role: Phase7MethodRole, version: str) -> Phase7Method:
    """The registered method a stored record names; an unknown version is rejected."""
    method = registered_method(role, version)
    if method is None:
        raise ValueError("Phase 7 method version is not registered")
    return method


def current_method(role: Phase7MethodRole) -> Phase7Method:
    """The only method new Phase 7 runs, configurations and calls may use."""
    return PHASE7_METHODS.current(role)
