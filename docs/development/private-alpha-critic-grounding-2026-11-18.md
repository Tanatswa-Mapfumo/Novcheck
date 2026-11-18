# Private alpha: terminal trial accounting and critic investigation

The latest native operation, `60a890dd675d48f2b6dc4e409cfc533a`, failed at
implementation source `f5bf0b212a9cd5c8def8e15a7ebe8d75de2fac18`. All 22 failed jobs
remain preserved. Their durable pre-dispatch journals contain **109 actual model
attempts against the approved 111 overall**, leaving two. Paid work is stopped;
two calls cannot cover the conservative ten-call minimum for a fresh operation.
There is no cross-job accepted-stage resume. No accepted report, export or
scientific verdict exists for any of these trials.

The exact owner decision, “Approve 32,768 tokens per call”, authorizes the output
ceiling; it does not increase the overall attempt allowance. The protected local
profile now allows only two calls, with 32,768 output tokens per call, zero model
report-generation calls and the unchanged 1,800-second native deadline. Its prior
15-call configuration was backed up with mode `0600`. No secret values are copied
into this document. AWS was not contacted or restarted.

## Actual terminal evidence

The operation used 13 actual dispatch reservations. Native supervision records
exit 1, `timed_out=false`, `cleanup_complete=true`, READY/dispatch authorization
and 1,013.044848 monotonic seconds. The global execution lock is free and no
execution fence exists. The initial plan and both revisions passed native
strategy validation, but neither completed independent critique passed:

| Artifact | Intents / omissions | Compact JSON characters | Result |
| --- | --- | --- | --- |
| Initial plan | 90 / 9 | 28,979 | Native strategy valid |
| Critique 1 | 10 issues | 12,270 | REVISE; two MATERIAL issues |
| Revision 1 | 108 / 9 | 54,929 | Native strategy valid |
| Critique 2 | 11 issues | 14,430 | REVISE; two MATERIAL issues |
| Revision 2 | 108 / 9 | 69,612 | Native strategy valid |
| Critique 3 | Unknown | 124,925 final-content characters | Provider rejected incomplete output |

The last response reported `finish_reason=length` and 32,768 output tokens.
Its partial content was not adopted or retained. The diagnostic counts cannot
establish what it repeated or why it grew. The earlier complete critic responses
and revisions remain available as structured model results. The semantic audit
journal is grouped by runner, so its final row is not the last chronological call.

The append-only-reviser hypothesis is unsupported: revision 1 retained all 90
original IDs and changed all 90 query texts, adding 18 queries; revision 2 retained
all 108 IDs and changed all 108 texts, adding none. Query IDs average about 22.6
characters, with a maximum of 36. Shorter IDs alone are not an established fix.

Critique 2 makes blanket absence claims for terms that appear in revision 1.
For example, `qry_scholarly_broader` contains “ferromagnetic attraction”, “magnetic
force on iron”, “magnetization of iron” and “magnetic attraction of ferromagnetic
materials”; `qry_scholarly_synonym` contains “ferromagnetic material”, “steel” and
“Fe”. This motivates investigating grounding of absence assertions. Lexical
occurrence does not establish meaningful coverage, and this observation does not
override either native REVISE result or independently adjudicate search adequacy.

Persistent ignored evidence under `.novelty-harness/alpha-evidence/20261115/`:

- `job22-terminal-reconciliation.json`: all 22 job counts, actual terminal
  supervision, final diagnostic, cleanup/lock checks and protected-profile bounds.
- `job22-offline-plan-review-shape.json`: hash-bound complete-response counts,
  revisions, reference sizes and exact query examples.
- `CONTINUE.md`: append-only continuation state, mirrored to
  `/private/tmp/NOVCHECK-CONTINUE-LOCAL-ALPHA.md`.

## Bounded investigation, not a success claim

The smallest hypothesis is fixed request guidance for `criticize_search` to check
the whole actual plan before claiming a missing perspective, distinguish an
actual search defect from a merely optional additional term, and represent the
review concisely without losing distinct substantive problems or affected query
references. `checked_categories` already records the complete checklist; issues
need not be invented to demonstrate checklist completion. Matching words alone
must never be treated as semantic equivalence. No forced PASS, severity reduction,
report fabrication, extra retry, native validator change or critic override is
proposed. Reviser mode, ID rewriting, batching and cross-job resume are deferred.

The first reviewer could not complete because its account usage limit was reached.
A separate independent reviewer then approved the bounded critic-only design and
test plan: `independentalpha-revision-shape-design-review.md`, SHA-256
`30983010b5c60bf580281a6cd526c9a516ea8738b499514c8986bde33cd76a53`.
This correction fits existing Tasks 1–2 under the owner's instruction to continue;
it introduces no material phase or product change. No additional execution
permission is needed for that scoped correction. New paid allowance remains a
separate explicit owner decision after the checked correction is ready.

Implemented sequence within approved Tasks 1–2:

1. Add recorded-HTTP tests that invoke the real native SearchPlanCritic through
   SemanticRunner and DeepSeekProvider. Verify emitted whole-plan grounding and
   faithful compact issue guidance, unchanged untrusted plan context, no native
   false PASS with either a model MATERIAL issue or deterministic plan defect,
   and no instruction leakage into planner/reviser/later tasks. Observe intended
   missing-guidance failures before changing production code.
2. Add only fixed application-owned guidance selected by the trusted task name
   `criticize_search`. Preserve all statuses, severities, substantive findings,
   affected references, complete checklist, native validators, request hashing,
   model configuration, recovery and operational bounds. Do not modify responses.
3. Run the complete affected provider/alpha owners plus the native strategist and
   search-critique/revision owners under the existing finite offline coordinator;
   run applicable Ruff lint/format, configured strict Pyright and JavaScript syntax
   checks. Obtain independent scoped implementation review, reconcile final
   source/evidence and preserve a restorable checkpoint before requesting any new
   paid allowance. No documentation/test receipt alone proves model compliance.

## Verification and scope

The terminal accounting change performed no inference. It reconciled every job's
actual status, dispatch journal and native supervision, validated the private
settings after reducing its remaining call bound, and checked the real execution
lock/fence. The subsequent application change adds only fixed trusted guidance
for the exact `criticize_search` task. Native source, schemas, runners, modes,
recovery, limits, outputs and scientific gates are unchanged. Twelve new recorded
contract cases cover emitted guidance, trust separation, MATERIAL/native filter
rejection, actual invalid native revisions, actual later-role task isolation and
wire settings. The existing composition test additionally checks both research
critic and reviser ordinary runners and default modes.

Exact development verification and preserved results:

```sh
.venv/bin/python -B -m scripts.recovery.pytest_child .novelty-harness/alpha-evidence/20261115/critic-grounding-red-01/job.json
.venv/bin/python -B -m scripts.recovery.pytest_child .novelty-harness/alpha-evidence/20261115/critic-grounding-green-01/job.json
.venv/bin/python -B -m scripts.recovery.pytest_child .novelty-harness/alpha-evidence/20261115/critic-grounding-full-green-01/job.json
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright
node --check src/novelty_harness/web/static/app.js
```

The pytest commands above are the actual child argv recorded by the existing
`alpha-mechanical-check.py` finite coordinator. Each immutable `job.json` preserves
the exact selectors; `source.json`, `pytest.jsonl`, `pytest.log` and `receipt.json`
preserve source/environment, actual parameter collection, every phase, real exit
and source stability. Environment: credential-scrubbed, `UV_OFFLINE=1`,
`PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`, explicit socket/asyncio plugins and configured
non-network/socket policy. The affected native guard/browser tests retain their
qualified child/loopback permissions. No historical campaign was restarted.

RED: exactly two missing-guidance assertion failures, nine existing-gate/isolation
controls passed, actual exit 1, source unchanged. Narrow GREEN: 11 passed, exit 0;
the final suite additionally uses actual Phase 6/7/8 task names and verifies both
Phase 6 mapping and support verification. Final GREEN: **228 passed across 19
complete owners, all 684 setup/call/teardown phases passed**, 19.65 pytest seconds,
20.185396 coordinator seconds, actual exit 0, source unchanged. One expected warning
confirms that an internet socket is blocked while the browser fixture permits only
loopback. Native strategist, critic/reviser, planning, screening and composed real
understanding/planning/screening owners are included; the latter's explicit later
fixtures do not establish real report acceptance.

`critic-grounding-static-final.json` records all static commands above: Ruff lint
exit 0, 502 files already formatted, configured whole-project Pyright zero errors,
warnings or information, JavaScript syntax exit 0. Independent scoped
implementation review PASS, no Critical or Important findings:
`independentalpha-critic-grounding-implementation-review.md`, SHA-256
`a8a548283ba0e5fadf94d33681c4b3724a3b068433615c0de48ce4ff9007588f`.
The reviewer independently matched all 526 application/test/runner/lock/config
file hashes and modes to final GREEN. Final checkpoint/runtime bindings are
preserved in the evidence directory after the clean commit.

The previous source-bound development receipt is
`planner-native-contract-full-green-01/receipt.json`: 184 complete affected cases,
552 setup/call/teardown phases, exit 0, source unchanged. Exact selectors and child
command are preserved in its `job.json` and receipt. The corresponding
`planner-native-contract-static-final.json` records Ruff lint/format, configured
strict Pyright and JavaScript syntax checks, each exit 0. These are preserved
development results, not a new run or formal acceptance claim.

Files changed: `src/novelty_harness/providers/deepseek.py`,
`tests/contract/test_deepseek_provider.py`,
`tests/integration/test_private_alpha_assessment.py`, this record,
`docs/development/private-alpha-status.yaml`, `docs/development/status.yaml` and
`docs/private-alpha-quickstart.md`. No dependencies changed.

This work concerns approved alpha Tasks 1–2 and 4, master §§15–16
(`FR-SRCH-001`–`004`) and honest provenance/auditing (`FR-AUD-001`, `FR-OBS-002`).
Original dependency readiness remains 169/274 required nodes, with 105 remaining;
the owner's pre-implementation bypass does not mark them passed. Implementation
review at `f5bf0b2` remains scoped to that checked code. Native dependency readiness
and Phase 8/9/system formal acceptance remain OPEN. No new ADR, wider phase work,
AWS access, or restart of the historical prerequisite campaign is authorized here.

## Explicit additional usage decision, 18 November

The owner answered the concrete proposal: “Approve one trial: up to 60 further
calls, 169 overall”. Exact question/answer are preserved in
`critic-grounding-next-trial-approval.json`. This supersedes the earlier stopped
111-overall state for exactly one fresh operation, retaining all 109 prior actual
calls, the 32,768 output-token ceiling, 1,800-second deadline and every native
check. No paid call was made before this answer. No second fresh submission or
scientific gate waiver is inferred. The earlier stopped records remain intact.
