# Private alpha: revised-plan validity instructions

The single expressly approved fresh trial, job
`a6de36906dca40d8a47f669b9bd326e9`, failed after ten model calls at source
`339334c703e2d6e1bf2d08887f47f8ffad3ce042`. Native supervision confirms exit 1,
cleanup complete, no timeout and 275.098181 monotonic seconds. All 23 failed jobs
are preserved: **119 actual dispatch reservations against the 169 overall cap**.
The remaining 50 calls do not authorize a second submission. Paid calls stopped
at that terminal outcome; no report, exports or scientific verdict were produced.

The owner-approved single-trial question/answer remains preserved in
`critic-grounding-next-trial-approval.json`. Its exact answer was “Approve one
trial: up to 60 further calls, 169 overall”. No additional numerical allowance,
second trial, native gate override or cross-job resume is inferred.

## Reproduced defect and bounded correction

The initial plan passed native strategy validation. The critic returned a valid
REVISE review. The reviser returned complete JSON, 90 intents and nine omissions;
schema and reference validation passed. Reconstructing the actual native plan
and applying unchanged `validate_strategy` reproduced:

```text
historical queries require changed terminology
```

Three revised historical queries, in SOFTWARE, STANDARDS and
REGULATORY_GOVERNMENT, listed every historical term among their unchanged
concepts. Consequently, none added a word beyond the concept set under the
existing native lexical guard. Historical-term arrays were present. This was a
native strategy rejection, not truncation or malformed JSON. Neither the output,
concept lists nor the validator was edited to make it pass.

The existing fixed full accounting/native-validity instructions were previously
sent only to `plan_research`, although the native reviser must satisfy the same
final contract. The correction changes one production line: those same
instructions now apply to the exact allowlist `{plan_research, revise_search}`.
The instruction text itself, independent critic, native rules, schemas, modes,
recovery, limits and all other tasks remain unchanged. It already prohibits
concept gaming, padding and invented terms or branches. No output repair or new
retry mechanism is introduced.

Independent design/test-plan review approved this precise extension within
existing alpha Tasks 1–2 and master §§15–16/FR-SRCH-001–004:
`independentalpha-reviser-contract-design-review.md`, SHA-256
`61bda325dce36c96fd742a43f48ef782f11eb4353a2f08c6b6777873a8e49521`.
The user's continuing implementation instruction authorizes this scoped
correction; it introduces no new product or phase requirement and needs no ADR.
Previously deferred reasoning-mode, ID-shortening and clone changes remain
deferred. Prompting cannot prove future model compliance or report completion.

Persistent ignored evidence under `.novelty-harness/alpha-evidence/20261115/`:

- `job23-terminal-reconciliation.json`: actual counts, terminal supervision,
  lock/fence checks and protected configuration reduced from 60 to 50 calls,
  with the earlier configuration backed up at mode `0600`.
- `job23-offline-native-revision-reproduction.json`: original plan/native
  revision reconstruction and exact native failure, without new inference.
- `job23-historical-perspective-detail.json`: the three actual failing queries.
- Original per-job input, structured results, audits, diagnostics, research
  attempts and supervision remain unchanged.

## Verification and outcomes

Recorded HTTP tests invoke the real SearchPlanReviser, SemanticRunner and
DeepSeekProvider. Eight invalid proposals reach and fail native accounting,
reference, relationship, missing-history, historical/concept collision,
combination, filter or duplicate-ID validation. A valid native revision retains
the applicability/input contract and stays unreviewed until independent critic
PASS. Task isolation permits the full plan guide for exactly the planner/reviser;
understanding, critic, Phase 6/7/8 and unrelated tasks retain their prior modes
and instructions. Supplied plan/review data remains untrusted and unchanged.

Exact pytest child commands, run through the existing finite coordinator:

```sh
.venv/bin/python -B -m scripts.recovery.pytest_child .novelty-harness/alpha-evidence/20261115/reviser-contract-red-01/job.json
.venv/bin/python -B -m scripts.recovery.pytest_child .novelty-harness/alpha-evidence/20261115/reviser-contract-full-green-01/job.json
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright
node --check src/novelty_harness/web/static/app.js
```

RED: ten intended missing-request-guidance assertions failed after native safety
checks succeeded; seven isolation controls passed. Actual exit 1, source unchanged.
Final GREEN: **235 passed across all 19 complete affected owners, 705 passing
setup/call/teardown phases**, 20.76 pytest seconds, 21.297673 coordinator seconds,
actual exit 0, source unchanged. The one expected warning confirms internet socket
rejection in the loopback browser fixture. Native critic/reviser, strategist,
planning, screening authority and real understanding/planning/screening composition
owners are included; explicit later-stage fixtures are not live report evidence.

Exact selectors, parameter collection, source/environment and every phase are
preserved in each directory's `job.json`, `source.json`, `pytest.jsonl`, log and
receipt. The existing credential-scrubbed offline environment, explicit asyncio
and socket plugins, socket/marker policy and qualified native child permissions
remain enforced. No new test runner, memory cap or historical campaign was used.
`reviser-contract-static-final.json` records full Ruff lint exit 0, 502 files
already formatted, configured whole-project strict Pyright zero errors/warnings/
information, and JavaScript syntax exit 0.

Independent scoped implementation review PASS, no Critical or Important findings:
`independentalpha-reviser-contract-implementation-review.md`, SHA-256
`fe3274445242f5f148938c382bdaad7d2c761fa0254e508d7edabfc6515397c6`.
All 526 application/test/runner/lock/config byte hashes and modes match final GREEN.
Clean checkpoint, restore and zero-inference runtime bindings are retained under
`reviser-contract-final-source-binding.json` and
`local-service-reviser-contract-proof.json`. Dependency readiness remains incomplete at
169/274 original required nodes, with 105 remaining. The original user bypass
permits development before closure; it does not mark them passed. Phase 8/9/system
formal acceptance, including `uv run python scripts/verify.py`, detached
verification and independently required reviews, remains OPEN. AWS was neither
contacted nor restarted.

Files changed for this correction: `src/novelty_harness/providers/deepseek.py`,
`tests/contract/test_deepseek_provider.py`, this record, maintained development
and alpha status, and the quickstart. No dependency or persisted schema changed.

## Subsequent explicit trial decision

The owner answered the concrete follow-up proposal: “Approve one more trial
within the remaining 50 calls”. Exact question/answer are preserved in
`reviser-contract-one-retrial-approval.json`. This authorizes exactly one fresh
submission at the reviewed correction, retaining all119prior actual calls within
169overall,32,768outputtokens/call,the1,800seconddeadline and every native gate.
It supersedes the earlier no-second-submission state; it does not authorize an
automatic third submission or increase the existing overall allowance.
