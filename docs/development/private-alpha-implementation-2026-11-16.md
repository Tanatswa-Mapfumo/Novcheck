# Local-alpha implementation receipt, 16 November 2026

Authority: the approved private-browser design and Tasks2–4 plan, plus the explicit
[prerequisite scheduling override](private-alpha-gate-override-2026-11-16.md).
Dependency readiness remains incomplete. This is development verification, not formal
Phase8/Phase9/system acceptance.

The web composition now prepares actual native understanding once, preserves each
stage's original result and separate audit/finalization update, constructs immutable
target-specific Phase7 roles, and calls the real research/adaptive/evidence/Phase6/7/8
pipeline. All nine legacy component fields are supplied; unused legacy methods fail
closed. No production test-fixture continuation or adjudicator is supplied.

DeepSeek is shared only within a request; semantic runners/model adapters are scoped
independently. HTTP attempt reservations are fsynced before dispatch and survive lost
responses/restarts. Research is restricted to OpenAlex/Crossref and provider abstracts
or metadata. The existing native coverage and adjudication/report validators remain
authoritative. Report downloads require actual accepted-report export, clean worker
exit and safe owned output registration.

The shared JobStore race has two regression tests: a late failure cannot overwrite
terminal success, and restart recovery cannot race a completion past a stale read.
All transitions use a separate per-job OS lock. The Darwin worker has a real fixed
entry, requires the installed native guard, and runs behind READY/ACK, an independent
deadline, inherited admission ownership, sole-child reaping and persistent fencing.
Malformed/missing result data becomes an accounted failure. Linux production entry is
explicitly unavailable; the older Linux supervisor findings remain open.

Verification evidence is under `.novelty-harness/alpha-evidence/20261115/`:

- `prepared-red-01` → `prepared-green-01`: 7 intended failures → 7 passes, native
  supervisor exit0, 21 passing phases, cleanup confirmed.
- `composition-red-01` → `composition-green-02`: 3 intended failures → 3 passes,
  exit0, 9 passing phases, cleanup confirmed. The first green attempt exposed a test
  double missing the adapter observation contract; that double was corrected.
- `job-race-red-01` → `job-race-green-01`: 2 reproduced races → 2 passes, exit0,
  6 passing phases, cleanup confirmed.
- `live-worker-red-01` → `live-worker-green-01`: 7 failures → 7 passes, including
  the actual guarded production entry's no-network configuration failure.
- `entry-red-01` → `entry-green-01`: missing entry failures → 3 passes.
- `config-binding-red-01`: exact credential-source mismatch reproduced; included
  in the final complete affected owner below after its correction.
- `alpha-focused-green-01`: all 91 selected cases passed in 17.35 seconds; actual
  coordinator exit0, unchanged source identity. Complete owners: DeepSeek contracts;
  config; credential setup; jobs; prepared understanding; startup; native Mac guard,
  supervisor and worker; production composition; actual loopback HTTP/browser routes.
  The expected socket-block warning confirms the browser fixture denied a nonlocal
  address. Test coordinators remove live credentials and keep explicit socket/asyncio
  plugins, default Internet blocking and the `not network` marker policy.

Exact test commands and source identities are in each `job.json`, `source.json` or
`batch.json`, `pytest.jsonl`, log and supervision/coordinator receipt. The focused
mechanical coordinator is bounded to120 seconds; each child control retains its own
finite owner. It is not scientific report acceptance evidence.

Static checks run after the relevant source changes:

```sh
.venv/bin/ruff check src/novelty_harness/web tests/unit/web/test_jobs.py tests/unit/web/test_launch.py tests/unit/web/test_macos_live_worker.py tests/integration/test_private_alpha_assessment.py
.venv/bin/ruff format --check src/novelty_harness/web tests/unit/web/test_jobs.py tests/unit/web/test_launch.py tests/unit/web/test_macos_live_worker.py tests/integration/test_private_alpha_assessment.py
.venv/bin/pyright src/novelty_harness/web
```

Ruff lint passes; formatter applied its configured style; strict Pyright reports
0 errors, 0 warnings and 0 informations. Final source verification and independent
scoped implementation review are recorded separately before any live proof claim.

Requirements: approved alpha design Adapter/live execution, Operational bounds and
persistence, Browser/security, Verification/delivery; master §2 governing semantics,
§38 reporting, §44/FR-AUD-001 and §54/FR-OBS-002 trace integrity. No verdict/schema
change or new dependency was introduced. The explicit user scheduling decision is
documented; no new ADR was required. Deferred prerequisite owners and comprehensive
formal acceptance remain open, and recorded transport/composition tests do not prove
a successful live report.
