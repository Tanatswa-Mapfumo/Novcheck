# Phase 7 method version registry, part 1 (15 December 2026)

> **Build note, awaiting independent review.** Implements part 1 of §4 option (a) of
> `docs/development/p7-compact-display-proposal-20261215.md` (branch
> `claude/p7-compact-display-proposal`). It adds no new prompt version, changes no
> instruction text, schema, request byte, golden file or recorded hash, and accepts
> no ADR. ADR-065 stays Proposed.

## What changed

`src/novelty_harness/adjudication/method_registry.py` maps
`(role, version)` → `Phase7Method(instruction, instruction_hash, output_schema_hash,
rule_set_id[, task_name, item_prompt_version])` for the six Phase 7 roles
(`PROSECUTION_CASE`, `DEFENSE_CASE`, `REBUTTAL`, `JUDGE_RUN`, `BATCH_PROSECUTION`,
`BATCH_DEFENSE`), plus the current version per role.

- **Seeded only with today's methods**: `p7-prosecutor-v3`, `p7-defender-v3`,
  `p7-rebuttal-v3`, `p7-judge-rubric-v3`, `p7-batch-prosecution-v2`,
  `p7-batch-defense-v2`, all with rule set `p7-validators-v1`.
- Instruction hashes are literals; the registry refuses to build if a text no longer
  matches its hash. Schema hashes are literals checked against the live models by
  `tests/unit/adjudication/test_phase7_method_registry.py`.
- The batch suffix and the selected-target suffix moved verbatim into `prompts.py`
  (`BATCH_INSTRUCTION_SUFFIX`, `SELECTED_TARGET_SUFFIX`); tests pin the bytes.

## Reverification vs new work (fail-closed)

Every validator defaults to today's current method. Only the reverification of
committed records passes the record's own version (`frozen=True`,
`frozen_method_version=`, `frozen_batch_version=`); new-work code never passes them.

| Check | Default (new work) | Reverification of committed records only |
|---|---|---|
| `validate_semantic_configuration` / `validate_semantic_execution` | current method | `frozen=True` (`phase7_store` frozen check): own registered version; hash must equal that entry's; allowed invocation hashes from that entry |
| `validate_prosecution_case` / `validate_defense_case` | current version | `frozen_method_version=<record's own>`: must equal it and be registered |
| `material_disputes` / `neutral_review_issues` / `classify_dispute_impact` | current | `frozen=True` from the frozen check |
| `validate_role_batch_response` | current batch method; items carry the current role version | `frozen_batch_version=`: items carry that batch method's item version |
| batch store `_config` / `_attempt` / `_validate_outcome` / `_items` / `_derive_items` | current (registration, begin attempt, record outcome, pair) | `frozen=True` only from `load_role_batch_closure_in_session` (closure reload, batch freeze, report input) and the frozen wire-checkpoint check (`validate_wire_prefix_in_session(frozen=True)` from `phase7_batch_freeze`; the live dispatch journal stays strict) |
| `role_batch_request` / `batch_instruction` / `rejected_rule` | — | rebuilt from the configuration's own registered method, so old request bytes reproduce |
| frozen judge rubric (`phase7_store`) | registration requires the current rubric | `rubric_version` must equal `committed_judge_rubric`: JUDGE_RUN artifact → `execution.configuration_id` → SEMANTIC_CONFIGURATION `prompt_version`, which must be registered; the run-id hash uses that rubric |

The registry also refuses a current batch method whose item version is not the
current role version. An unregistered version is rejected everywhere. New runs pick
versions exactly as before (`current_method`, equal to today's constants). A
config-metadata selector (ADR-049) is a later part. A run in progress across an
upgrade fails closed (its stored cases are not current).

## Other points

- `application/phase7.py` frozen-trace `rubric_version` now labels the run's own judge
  rubric; a run without judge calls keeps the current label. Today every judge run
  carries `p7-judge-rubric-v3`, so the bytes are unchanged.
- `SEMANTIC_METHODS` is a snapshot, taken at import, of the shipped registry's
  current single-role methods, byte-identical to the former table. Reverification
  never reads it.
- The adapters read their version, instruction and judge rubric from
  `current_method` (same bytes).
- No `-v4` / batch `-v3` entry, no ADR-065 rules, no second rule set.

## Tests

- `tests/unit/adjudication/test_phase7_method_registry.py`: the registry holds only
  today's methods with byte-identical texts and hashes; `SEMANTIC_METHODS` and
  `batch_method` are unchanged; incoherent registries are refused; unknown versions
  are rejected; a synthetic registered old version re-verifies but, with no pin, is refused
  for new-work registration, role validation, dispute derivation and batch binding;
  batch items are bound to their batch method's item version; an old batch
  configuration rebuilds its own request bytes while today's bytes are unchanged.
- `tests/unit/evidence/graph/test_phase7_method_registry_reverify.py` (slow tier):
  "time travel". A batch run and a judge run are frozen while a synthetic method is
  current. They reload equal under a registry where today's method is current again,
  and fail under the shipped registry. An old registered batch method cannot register
  a configuration or begin an attempt. A registered judge rubric that is not the
  committed configuration's is refused.
- The synthetic registry lives only in `tests/fixtures/phase7_method_registry.py`.

## For the reviewer to attack

- Every `frozen=True` / `frozen_*_version=` call site: each must reverify committed
  records only. `load_role_batch_closure_in_session` is also used when freezing a new
  run and when reading report input.
- On frozen reverification, role cases are validated under their own version. The
  binding of that version comes from the execution record (single role) or the batch
  closure (batch items). Confirm that no frozen path skips that binding.
- Tests substitute the module global `method_registry.PHASE7_METHODS`. Values copied at
  import (`SEMANTIC_METHODS`) do not follow a substitution.
