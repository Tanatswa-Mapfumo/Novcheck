# Private alpha: planner configuration and response diagnostics

The latest real run, `1369abb3d7414d26afce1ca6709a2c38` at clean `f46a5ba`,
passed native understanding/reconciliation and family applicability. Its eighth
model dispatch (`plan_research`) returned `DEEPSEEK_INVALID_RESPONSE` with supplied
output usage of 8,192 tokens. The response body and finish reason were discarded by
the existing strict adapter, so truncation versus blank output remains UNKNOWN.
The actual child exited1, cleanup completed, and no report was accepted.
All15 failed jobs remain intact:59 actual dispatch reservations overall,52 remaining
within the approved111 ceiling. No billing cost is inferred.

The narrow correction changes these files:

- `src/novelty_harness/web/assessment.py`: configure only the fresh ordinary native
  SearchStrategist runner with explicit DeepSeek enabled/low reasoning. All other
  later runners, native validators, independent whole-plan critique/revision,
  provenance/configuration hashes and the8,192-token bound remain unchanged.
- `src/novelty_harness/providers/deepseek.py`: add separate immutable version1
  response-shape diagnostics. Only request hash, fixed outcome, allowlisted finish
  reason (or `unknown`) and character/nonwhitespace counts are retained. No response
  text, provider reasoning, dynamic error text or credential is included. Existing
  StructuredResult, error codes and observations are unchanged. Reflection metadata
  is not adopted, including after inner decoded-JSON detection.
- `tests/contract/test_deepseek_provider.py`: five added recorded-HTTP cases cover
  length, blank, unknown reason, Unicode character counts and credential reflection.
- `tests/integration/test_private_alpha_assessment.py`: planner mode/other-role
  isolation, and a real provider over mocked HTTP verifies all three diagnostics
  persist when unchanged native grounding rejects preparation. The separate private
  `model-diagnostics.jsonl` uses version1, mode0600 and O_NOFOLLOW. Old jobs lacking
  this artifact stay unknown; no historical diagnostic is invented.

Requirements: approved alpha Tasks1–2 and Task4 honest proof; master§§15–16,
FR-SRCH-001–004 remain enforced, and §44/FR-AUD-001 plus §54/FR-OBS-002 gain safe
operational evidence. All nine plausible/unresolved evidence-family branches and
all eleven query-family accounting obligations remain. No batching, excluded-family
invention, row filtering, ID repair, JSON repair, native schema/prompt-version/core
change or scientific threshold weakening is implemented. The independently discussed
batching alternativeB is deferred; the global reviser's output pressure also remains
unproven. Enabled/low is a tested configuration change, not proof that the next live
planner reply will fit or succeed.

Independent design/test-plan review READY: `independentalpha-planner-budget-diagnostic.md`,
SHA256 `88484bd8f22f27b1e9b219057bfa72c4c681e3dac5707fa445be9cdc0eda89ab`, under
`.novelty-harness/alpha-evidence/20261115/`. No new ADR or semantic user decision is
required for this bounded correction. Independent implementation disposition is
recorded separately; it does not grant paid usage or formal acceptance.

Six intended REDs are preserved in `planner-shape-red-01`. The extra persistence
regression was re-proved RED against the exact pre-change assessment file in
`planner-shape-persistence-red-01`, then the preserved implementation was restored
byte-for-byte by SHA256. Recorded provider/composition owners passed37 cases in
`planner-shape-green-01`. Complete affected development verification passed139 cases
and417 setup/call/teardown phases, actualexit0/sourceunchanged,18.61seconds
(coordinator19.159seconds), in `planner-shape-full-green-01`. Following test-only Ruff
line formatting, the complete changed integration owner passed7/7 and21 phases in
`planner-shape-final-owner-green`. Application code bytes did not change after the
complete139-case run. The earlier Ruff long-line findings are preserved in tool output
and were corrected; they were not test failures or a product defect.

Exact full-run child command (within the finite120-second coordinator):

```sh
.venv/bin/python -B -m scripts.recovery.pytest_child \
  .novelty-harness/alpha-evidence/20261115/planner-shape-full-green-01/job.json
```

The source/environment/phase bindings, all13 complete owner selectors and coordinator
receipt are in that directory. Default Internet blocking, explicit socket/asyncio
plugins, `UV_OFFLINE=1` and credential-scrubbed environment were retained. Required
host permissions allow only the actual native sandbox/loopback controls; no live
provider test ran. One expected warning verifies that a non-loopback connection is
blocked. Exact Ruff check/format, configured strict DeepSeek+web Pyright and JavaScript
commands/results are in `planner-shape-static-final.json`: all actualexit0, strict
0errors/warnings/info and28 files formatted.

The user's17November “continue” follows the explicit diagnosed-continuation plan with
59used/52left. `additional-trial-continuation-approval.json` records that steering and
preserves the earlier narrower operator one-submission interpretation rather than
rewriting it as a user quote. The corrected same-idea operation may use at most52
remaining attempts; all prior59 still count toward111. It is a new full native
operation, not a resumed accepted assessment. The original and additional allowance
records, old single-use controllers and failed job artifacts remain preserved.

AWS has not been contacted or restarted. Native prerequisite readiness remains
incomplete under the explicit implementation bypass; comprehensive Phase8/9/system
acceptance, `uv run python scripts/verify.py`, detached scientific verification and
actual accepted-report/export proof remain OPEN. This development receipt is not
formal acceptance or a claim of a usable live report.

Independent implementation PASS, Critical0/Important0: `independentalpha-planner-shape-implementation-review.md`, SHA256 `d91b3e6910e7d972d420ffba325df0ee792700569a6ef687ad523d3431297594`. Full139-case application bytes, final7-case formatted integration owner and static hashes reconciled. No new ADR; no additional paid envelope.
