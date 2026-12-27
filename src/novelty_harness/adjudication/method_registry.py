"""Phase 7 method registry: each (role, version) keeps its complete frozen method.

Frozen records are re-verified against the method named by their own stored version,
not against whichever version new runs currently use. An unregistered version is
rejected. A *new* run uses the registry's current entry for the role in its method
set; registration paths still require it. The method set is chosen by the call's
packet projection (ADR-065): the default set is today's methods, and the
``compact-role-display-v1`` set holds the ADR-065 versions. A configuration without
the projection setting therefore keeps today's methods and request bytes.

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
    DEFENDER_INSTRUCTION_V4,
    DEFENDER_INSTRUCTION_V5,
    DEFENDER_PROMPT_VERSION,
    DEFENDER_PROMPT_VERSION_V4,
    DEFENDER_PROMPT_VERSION_V5,
    JUDGE_INSTRUCTION,
    JUDGE_INSTRUCTION_V4,
    JUDGE_INSTRUCTION_V5,
    JUDGE_INSTRUCTION_V6,
    JUDGE_INSTRUCTION_V7,
    JUDGE_INSTRUCTION_V8,
    JUDGE_RUBRIC_VERSION,
    JUDGE_RUBRIC_VERSION_V4,
    JUDGE_RUBRIC_VERSION_V5,
    JUDGE_RUBRIC_VERSION_V6,
    JUDGE_RUBRIC_VERSION_V7,
    JUDGE_RUBRIC_VERSION_V8,
    PROSECUTOR_INSTRUCTION,
    PROSECUTOR_INSTRUCTION_V4,
    PROSECUTOR_INSTRUCTION_V5,
    PROSECUTOR_PROMPT_VERSION,
    PROSECUTOR_PROMPT_VERSION_V4,
    PROSECUTOR_PROMPT_VERSION_V5,
    REBUTTAL_INSTRUCTION,
    REBUTTAL_INSTRUCTION_V4,
    REBUTTAL_INSTRUCTION_V5,
    REBUTTAL_INSTRUCTION_V6,
    REBUTTAL_INSTRUCTION_V7,
    REBUTTAL_PROMPT_VERSION,
    REBUTTAL_PROMPT_VERSION_V4,
    REBUTTAL_PROMPT_VERSION_V5,
    REBUTTAL_PROMPT_VERSION_V6,
    REBUTTAL_PROMPT_VERSION_V7,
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
# The native validator rule sets a registered method may name. A rule change adds a
# new id rather than editing one: v2 is v1 plus the ADR-065 rules.
VALIDATORS_V1 = "p7-validators-v1"
VALIDATORS_V2 = "p7-validators-v2"
PHASE7_VALIDATION_RULE_SETS = frozenset({VALIDATORS_V1, VALIDATORS_V2})
# Method sets: the default set (no projection setting) and the ADR-065 set, selected
# only by the compact-role-display-v1 projection (batch_packet_projection for batch
# roles, role_packet_projection for single-role, rebuttal and judge calls).
Phase7MethodSet = Literal["default", "compact-role-display-v1"]
DEFAULT_METHOD_SET: Phase7MethodSet = "default"
COMPACT_METHOD_SET: Phase7MethodSet = "compact-role-display-v1"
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
    """Immutable (role, version) → method map plus the current version per role for
    each method set. ``current`` is the default set; ``other_sets`` adds named sets."""

    def __init__(
        self,
        methods: Iterable[Phase7Method],
        current: Mapping[Phase7MethodRole, str],
        other_sets: Mapping[Phase7MethodSet, Mapping[Phase7MethodRole, str]] | None = None,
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
        if other_sets is not None and DEFAULT_METHOD_SET in other_sets:
            raise ValueError("Phase 7 default method set is given twice")
        sets: dict[Phase7MethodSet, Mapping[Phase7MethodRole, str]] = {
            DEFAULT_METHOD_SET: current,
            **(other_sets or {}),
        }
        for members in sets.values():
            if set(members) != set(PHASE7_METHOD_ROLES) or any(
                (role, version) not in by_key for role, version in members.items()
            ):
                raise ValueError("Phase 7 current methods must be registered for every role")
            for batch_role, item_role in BATCH_ITEM_ROLE.items():
                batch = by_key[(batch_role, members[batch_role])]
                if batch.item_prompt_version != members[item_role]:
                    raise ValueError("Phase 7 current batch items must use the current role method")
            if len({by_key[item].rule_set_id for item in members.items()}) != 1:
                raise ValueError("Phase 7 method set must use one validation rule set")
        for role in PHASE7_METHOD_ROLES:
            versions = [members[role] for members in sets.values()]
            if len(set(versions)) != len(versions):
                raise ValueError("Phase 7 method version is current in two method sets")
        self._methods = MappingProxyType(by_key)
        self._current = MappingProxyType(dict(current))
        frozen_sets: dict[Phase7MethodSet, Mapping[Phase7MethodRole, str]] = {
            name: MappingProxyType(dict(members)) for name, members in sets.items()
        }
        self._sets: Mapping[Phase7MethodSet, Mapping[Phase7MethodRole, str]] = MappingProxyType(
            frozen_sets
        )

    @property
    def methods(self) -> tuple[Phase7Method, ...]:
        return tuple(self._methods.values())

    @property
    def current_versions(self) -> Mapping[Phase7MethodRole, str]:
        """The default method set (no projection setting)."""
        return self._current

    @property
    def method_sets(self) -> Mapping[Phase7MethodSet, Mapping[Phase7MethodRole, str]]:
        return self._sets

    def lookup(self, role: Phase7MethodRole, version: str) -> Phase7Method | None:
        return self._methods.get((role, version))

    def current(
        self, role: Phase7MethodRole, method_set: Phase7MethodSet = DEFAULT_METHOD_SET
    ) -> Phase7Method:
        if method_set not in self._sets:
            raise ValueError("Phase 7 method set is not registered")
        return self._methods[(role, self._sets[method_set][role])]

    def is_current(self, role: Phase7MethodRole, version: str) -> bool:
        """Whether ``version`` is the current method of ``role`` in some method set."""
        return any(members[role] == version for members in self._sets.values())


_VALIDATORS_V1 = VALIDATORS_V1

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
        # ADR-065 (p7-validators-v2): selected only by the compact-role-display-v1
        # projection. The v4 role and batch-v3 response models differ from today's only
        # in the default item prompt_version, hence their own schema hashes.
        Phase7Method(
            role="PROSECUTION_CASE",
            version=PROSECUTOR_PROMPT_VERSION_V4,
            instruction=PROSECUTOR_INSTRUCTION_V4 + SELECTED_TARGET_SUFFIX,
            instruction_hash="a2c1bb9f9d4073a1a1d49334e0327754142b96eb29a7dc0958a9c9d3f42fd017",
            output_schema_hash="7623af790d47511c3ed6836dcaed60add95b9cd2f64e831809a18fb29db4ba70",
            rule_set_id=VALIDATORS_V2,
        ),
        Phase7Method(
            role="DEFENSE_CASE",
            version=DEFENDER_PROMPT_VERSION_V4,
            instruction=DEFENDER_INSTRUCTION_V4 + SELECTED_TARGET_SUFFIX,
            instruction_hash="a1af93e49b17956a42fc90caddd53e07cd3477d59bc819a6a36e81a9647a0d52",
            output_schema_hash="08b4934001ef26eccb85a328fb0d837633dae7096c9ff238d058676ded74838a",
            rule_set_id=VALIDATORS_V2,
        ),
        Phase7Method(
            role="REBUTTAL",
            version=REBUTTAL_PROMPT_VERSION_V4,
            instruction=REBUTTAL_INSTRUCTION_V4,
            instruction_hash="5f9974a28b7fa58bf79ef1630446ad9dbf2151bf82c0dc7e975325c03c72a81f",
            output_schema_hash="82316e26f18a34e81a9dbb76e0171611c1899e153f3560067e50b8cc7cdc8efd",
            rule_set_id=VALIDATORS_V2,
        ),
        Phase7Method(
            role="JUDGE_RUN",
            version=JUDGE_RUBRIC_VERSION_V4,
            instruction=JUDGE_INSTRUCTION_V4,
            instruction_hash="c6d7e90813f4fd9db94eeac84168cfad18013264e4e2d57448ab4e491369508d",
            output_schema_hash="ff78d47303090211234e54f956760e5b31d0fb8ff984a27ef97f2ede4c814d31",
            rule_set_id=VALIDATORS_V2,
        ),
        Phase7Method(
            role="BATCH_PROSECUTION",
            version="p7-batch-prosecution-v3",
            instruction=PROSECUTOR_INSTRUCTION_V4 + BATCH_INSTRUCTION_SUFFIX,
            instruction_hash="ccb85a8aa5f9c2ba7c32055d198baaf5fa58eb1ee10eae972ab041b46ffe49d3",
            output_schema_hash="a66a00ea951166ca00947936b36984a1ae4989a713167cbcd58452503beb8e07",
            rule_set_id=VALIDATORS_V2,
            task_name="phase7_batch_prosecution",
            item_prompt_version=PROSECUTOR_PROMPT_VERSION_V4,
        ),
        Phase7Method(
            role="BATCH_DEFENSE",
            version="p7-batch-defense-v3",
            instruction=DEFENDER_INSTRUCTION_V4 + BATCH_INSTRUCTION_SUFFIX,
            instruction_hash="04acd320e1835c685efdb06dc0508026dfa90eb8c1ace8696138bdac949d0a8d",
            output_schema_hash="2e176855e09c95e239b36c0a2cc188918f6f5e55b01a149662a6e04621932b5e",
            rule_set_id=VALIDATORS_V2,
            task_name="phase7_batch_defense",
            item_prompt_version=DEFENDER_PROMPT_VERSION_V4,
        ),
        # p7-*-v5 (stated output rules, output_rules.py): the compact set's current
        # methods. Same rule set (p7-validators-v2); only the instructions and the
        # default item prompt_version differ from v4 / batch-v3.
        Phase7Method(
            role="PROSECUTION_CASE",
            version=PROSECUTOR_PROMPT_VERSION_V5,
            instruction=PROSECUTOR_INSTRUCTION_V5 + SELECTED_TARGET_SUFFIX,
            instruction_hash="317eaead6a81708ba4d2697818e815dec4ef896fa13cef0b9b9e5c29f35c46a5",
            output_schema_hash="7b9fca65a6878f4eff7c632ab4f23336e9085e339dd8f55315e9c7553f716796",
            rule_set_id=VALIDATORS_V2,
        ),
        Phase7Method(
            role="DEFENSE_CASE",
            version=DEFENDER_PROMPT_VERSION_V5,
            instruction=DEFENDER_INSTRUCTION_V5 + SELECTED_TARGET_SUFFIX,
            instruction_hash="f7d003d1ff240ed9ed7126665258e406d1d1f57b3056d5abbd089e88fb85304e",
            output_schema_hash="00b24d75cf68e967871aeb1a4f1c9189439a4bf2905b055fc3013012518cebf5",
            rule_set_id=VALIDATORS_V2,
        ),
        Phase7Method(
            role="REBUTTAL",
            version=REBUTTAL_PROMPT_VERSION_V5,
            instruction=REBUTTAL_INSTRUCTION_V5,
            instruction_hash="a85ba195f5d651083dd7256070d3ccc6eb7da36e0f92c83775e7f5b52108a669",
            output_schema_hash="82316e26f18a34e81a9dbb76e0171611c1899e153f3560067e50b8cc7cdc8efd",
            rule_set_id=VALIDATORS_V2,
        ),
        Phase7Method(
            role="JUDGE_RUN",
            version=JUDGE_RUBRIC_VERSION_V5,
            instruction=JUDGE_INSTRUCTION_V5,
            instruction_hash="9c340b0c9e26e708554289a728ecfb7fe0dd6238e28b7cc399d8c56c18b5198d",
            output_schema_hash="ff78d47303090211234e54f956760e5b31d0fb8ff984a27ef97f2ede4c814d31",
            rule_set_id=VALIDATORS_V2,
        ),
        # ADR-100: v5 with the judge-gates sentence split per field (gate C never
        # UNRESOLVED, gate D never DISPUTED); same schema and validators.
        Phase7Method(
            role="JUDGE_RUN",
            version=JUDGE_RUBRIC_VERSION_V6,
            instruction=JUDGE_INSTRUCTION_V6,
            instruction_hash="81eee7523d174822308031a87cf9ed1d3848da38fc1137c3d7beaffe12fdcc0e",
            output_schema_hash="ff78d47303090211234e54f956760e5b31d0fb8ff984a27ef97f2ede4c814d31",
            rule_set_id=VALIDATORS_V2,
        ),
        # ADR-101: v6 with the counterfactual named by number ("choice N"); the
        # application writes the text before the same schema and validators.
        Phase7Method(
            role="JUDGE_RUN",
            version=JUDGE_RUBRIC_VERSION_V7,
            instruction=JUDGE_INSTRUCTION_V7,
            instruction_hash="239d9584a0fe1fce491852b80a649d1573775da7b14d00f18d13b04714ba51a0",
            output_schema_hash="ff78d47303090211234e54f956760e5b31d0fb8ff984a27ef97f2ede4c814d31",
            rule_set_id=VALIDATORS_V2,
        ),
        # ADR-107: v7's instruction (same hash), schema and validators; its order check
        # counts only a counterfactual difference that could set Gate D.
        Phase7Method(
            role="JUDGE_RUN",
            version=JUDGE_RUBRIC_VERSION_V8,
            instruction=JUDGE_INSTRUCTION_V8,
            instruction_hash="239d9584a0fe1fce491852b80a649d1573775da7b14d00f18d13b04714ba51a0",
            output_schema_hash="ff78d47303090211234e54f956760e5b31d0fb8ff984a27ef97f2ede4c814d31",
            rule_set_id=VALIDATORS_V2,
        ),
        Phase7Method(
            role="BATCH_PROSECUTION",
            version="p7-batch-prosecution-v4",
            instruction=PROSECUTOR_INSTRUCTION_V5 + BATCH_INSTRUCTION_SUFFIX,
            instruction_hash="47f88a648bd303b3d6e5def948bd879cbdd819900ad8e2dff37391c6219ba8bc",
            output_schema_hash="623ed4691da66900ab8c3c3162ea588566720f6d81ea9fca19054ac6a951fd57",
            rule_set_id=VALIDATORS_V2,
            task_name="phase7_batch_prosecution",
            item_prompt_version=PROSECUTOR_PROMPT_VERSION_V5,
        ),
        Phase7Method(
            role="BATCH_DEFENSE",
            version="p7-batch-defense-v4",
            instruction=DEFENDER_INSTRUCTION_V5 + BATCH_INSTRUCTION_SUFFIX,
            instruction_hash="6ae859181abb4df5a4d6a068d9e07a599b03b7b7b2d05982a402c8304d0390b5",
            output_schema_hash="d44438ba28f5ed9f38a4d7c3b576f9031ea965e04c973ef7a85c79a7327c3bdf",
            rule_set_id=VALIDATORS_V2,
            task_name="phase7_batch_defense",
            item_prompt_version=DEFENDER_PROMPT_VERSION_V5,
        ),
        # ADR-091: the rebuttal request shows selected_dispute_arguments. The
        # instruction is v5's (same hash); v5 stays registered so frozen records
        # reverify.
        Phase7Method(
            role="REBUTTAL",
            version=REBUTTAL_PROMPT_VERSION_V6,
            instruction=REBUTTAL_INSTRUCTION_V6,
            instruction_hash="a85ba195f5d651083dd7256070d3ccc6eb7da36e0f92c83775e7f5b52108a669",
            output_schema_hash="82316e26f18a34e81a9dbb76e0171611c1899e153f3560067e50b8cc7cdc8efd",
            rule_set_id=VALIDATORS_V2,
        ),
        # Rebuttal v7 (Proposed): v6 plus a rebuttal_scope block naming role and target.
        Phase7Method(
            role="REBUTTAL",
            version=REBUTTAL_PROMPT_VERSION_V7,
            instruction=REBUTTAL_INSTRUCTION_V7,
            instruction_hash="5b4c4d62ec02952236188943af3ba14351e50efd19af589fc28ecabc31b5daab",
            output_schema_hash="82316e26f18a34e81a9dbb76e0171611c1899e153f3560067e50b8cc7cdc8efd",
            rule_set_id=VALIDATORS_V2,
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
    {
        COMPACT_METHOD_SET: {
            "PROSECUTION_CASE": PROSECUTOR_PROMPT_VERSION_V5,
            "DEFENSE_CASE": DEFENDER_PROMPT_VERSION_V5,
            "REBUTTAL": REBUTTAL_PROMPT_VERSION_V7,
            # PROPOSED (ADR-107, needs Tanatswa's card): v8, same request bytes as v7.
            "JUDGE_RUN": JUDGE_RUBRIC_VERSION_V8,
            "BATCH_PROSECUTION": "p7-batch-prosecution-v4",
            "BATCH_DEFENSE": "p7-batch-defense-v4",
        }
    },
)


# The trace label of a frozen run with no judge call, keyed by the validation rule set
# its committed configurations name. Fixed: it never follows a later rubric bump; a
# new rule set adds an entry.
NO_JUDGE_RUBRIC_LABELS: Mapping[str, str] = MappingProxyType(
    {VALIDATORS_V1: "p7-judge-rubric-v3", VALIDATORS_V2: "p7-judge-rubric-v4"}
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


def current_method(
    role: Phase7MethodRole, method_set: Phase7MethodSet = DEFAULT_METHOD_SET
) -> Phase7Method:
    """The only method new Phase 7 runs, configurations and calls of ``method_set``
    may use."""
    return PHASE7_METHODS.current(role, method_set)


def is_current_version(role: Phase7MethodRole, version: str) -> bool:
    """Whether new work may carry ``version``: it is current in some method set. Where
    a configuration is known, callers check it against that configuration's own set."""
    return PHASE7_METHODS.is_current(role, version)


def method_set_for_projection(projection: str | None) -> Phase7MethodSet:
    """The method set a packet projection selects (ADR-065). Only
    compact-role-display-v1 selects the ADR-065 set; absent, legacy-json-v1 and
    canonical-typed-v2 keep today's set."""
    return COMPACT_METHOD_SET if projection == COMPACT_METHOD_SET else DEFAULT_METHOD_SET


def rule_set_of(role: Phase7MethodRole, version: str) -> str:
    """The validation rule set of a registered version; unknown is rejected."""
    return require_registered_method(role, version).rule_set_id
