# Run 11 Phase 7 offline replay

Live smoke run 11 (evidence `20261215/live-smoke-01`) stopped in Phase 7 first passes:

| call | task | outcome |
|---|---|---|
| 31 | `phase7_batch_prosecution` attempt 1 | `PHASE7_NATIVE_REJECTED` "Role citation requires a packet comparison ID" (target `mcu_ref_8d2b…` cites source `src_9cf7…` with no comparison ID; `adjudication/roles.py` `_validate_citations`) |
| 32 | `phase7_batch_defense` | accepted |
| 33 | `phase7_batch_prosecution` attempt 2 (named rule) | `STEP_VERDICT_CHANGED` (ADR-056 batch guard), terminal; the worker reports `ASSESSMENT_OPERATION_FAILED` |

## What the replay showed

- **Request bytes match.** For all three calls the replay rebuilds run 11's provider
  request hash, wire request digest (SHA-256 of the body bytes), semantic request
  hash, run ID and configuration IDs. This holds only with `max_output_tokens = 32768`.
  That is run 11's private setting, which was not read here. It was found as the only
  value whose payload hash equals call 31's recorded hash. The `AlphaSettings` default
  of 8192 gives different hashes.
- **The guard's first difference.** Target `mcu_comb_bfa46c7a…`: attempt 1 has a
  `COVERAGE` research gap (`FIRST_PASS`), and attempt 2 drops it. The same target also
  changes from `DIRECT_CHALLENGE` to `UNRESOLVED_CHALLENGE`. Target `mcu_ref_8d2b…`
  (the one with the rejected citation) changes in the same way.
- **The real stop is not `StepVerdictChanged`.** Attempt 2 passes the native
  validators. The adapter therefore records its guard rejection as `NATIVE_REJECTED`,
  and the batch store refuses that outcome (`phase7_batch_store.py`, "Native rejection
  contains a valid exact batch response"). `run_independent_batched_first_passes`
  then raises `Phase7AuthorityError` from `record_role_batch_outcome`
  (`phase7_batches.py:274`) before it can re-raise `StepVerdictChanged`. Run 11's graph
  agrees: it holds no attempt-2 outcome. The step-recovery journal still records
  `STEP_VERDICT_CHANGED`, because the adapter writes it first. The job outcome is the
  same either way (`ASSESSMENT_OPERATION_FAILED`). However, a guard rejection of a
  natively valid batch retry cannot be stored as an outcome.
- **Fixed (ADR-056 amendment, 15 Dec 2026).** The adapter now labels the outcome
  `GUARD_REJECTED` with the guard's first difference. The store re-runs the guard
  itself and records that outcome. The replay now ends on `StepVerdictChanged`, with
  attempt 2 stored as `GUARD_REJECTED` (difference: `needs` of `mcu_comb_bfa46c7a…`).

The replay re-runs those three calls offline against the real answers, so a Phase 7
fix can be tested before paying for another live run.

## What is real and what is recorded

Real: the saved Phase 6 graph, the Phase 7 context and packet (rebuilt from the
sqlite), `run_independent_batched_first_passes`, the production batch composition
(`web.assessment._ReferenceBatchRolesFactory`: guarded batch adapters,
`canonical-typed-v2` projection, `named-rule-v1` attempt 2, `StepReask`), the
`WireBudget` journal hook and native dispatch journal, `DeepSeekProvider` request
building and stream parsing, and all validators.

Recorded: only the HTTP transport. `httpx.MockTransport` answers each request with
the saved `raw_text` for that task and order (as a server-sent event stream). It
refuses any other URL and any unrecorded request. There is no network path: the
client has only the mock transport, the provider holds a placeholder rather than
a credential, and pytest runs with `--disable-socket`.

The same Phase 7 run is begun again with run 11's attempt token, so the run ID,
configuration IDs and semantic request hashes are run 11's own.

## Files

- `tests/fixtures/run11/phase6.sqlite3.gz`: run 11's evidence graph with the Phase 7
  run rows removed (about 190 KB).
- `tests/fixtures/run11/answers.json`: calls 31–33 (task, raw text, provider and wire
  request hashes, configuration and semantic hashes), run 11's step recoveries.
- `tests/fixtures/run11/attempts-prefix.jsonl`: metadata-only wire-journal rows 1–30.
- `tests/fixtures/run11/make_fixture.py`: rebuilds the three files from the evidence
  directory. Run it by hand. Tests never read evidence paths.
- `tests/fixtures/run11_replay.py`: `replay_run11`, `saved_answers`, `patched`.
- `tests/integration/test_run11_phase7_replay.py`: the replay tests. They are slow and
  listed in `tests/slow_tests.txt`.

## Replaying a changed answer

```python
from tests.fixtures.run11_replay import ATTEMPT_ONE, patched, replay_run11, saved_answers

answers = list(saved_answers())
answers[ATTEMPT_ONE] = patched(answers[ATTEMPT_ONE], [
    {"op": "replace", "path": "/items/4/challenges/0/effect", "value": "UNRESOLVED_CHALLENGE"},
])
replay = await replay_run11(tmp_path, answers=answers)
replay.stop, replay.recoveries, replay.outcome_status(...), replay.guard_difference()
```

`patched` applies the RFC 6902 operations `add`, `remove`, `replace` and `test`. Answers
are matched by task and order, so an answer that is not needed (for example attempt 2
after an accepted attempt 1) is not used. A request that has no recorded answer fails
the replay. To test a change to the request itself, compare
`replay.exchanges[i].request_hash` with `saved_answers()[i].request_hash`. Any change to
the prompt, packet projection or configuration changes those hashes, and this is
expected.

`guard_difference()` reports the first fact the batch guard finds changed between
attempt 1 and attempt 2. It uses the guard's own fact reader, and the replay checks it
against `guard.keep`. The guard itself raises `StepVerdictChanged` without details.

## Runtime

Each replay takes about 9–10 minutes on an M-series Mac: the main test took 555 s and
the swapped-answer test 603 s (19 minutes in total). The test itself is cheap. Almost
all the time goes to the production batch store, which re-validates the closure and
re-hashes the large Phase 7 packet (about 370 KB) on every load and record. Run 11's
own gaps between calls were similar. Run one replay at a time:

    PYTHONPATH=src:. .venv/bin/python -m pytest tests/integration/test_run11_phase7_replay.py -k recorded_stop
