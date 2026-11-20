# Private alpha report latency correction — development receipt

The local reporting correction is complete at implementation checkpoint
`20e9e4ea4931268b1cc54925b6948833b929e361`. The profiled authoritative reload of the
same saved native report fell from **446.898670 to 182.813584 seconds**: 59.09% less
time, or 2.44 times faster for this operation. This is a local profiled comparison,
not a new end-to-end live assessment measurement. Additional normal rendering took
29.693296 seconds. All 122 selected cases passed, with native exit/cleanup receipts.

The owned service now runs this implementation at http://127.0.0.1:8765, PID34004.
Page/login/recovery return200; unauthenticated job access401; preserved failed-job
exports404. The refresh dispatched zero model calls. AWS was not contacted or
restarted. All previous work, failed jobs, archives and evidence remain preserved.
Paid calls remain126/169, 43unused, with no new submission authorized.

## Change and requirements

The same Python SafeDumper now reuses scalar analysis within a single emitter,
keyed by exact text and Unicode setting, and clears it on disposal including
failure. All original quoting, wrapping, encoding and temporary-file cleanup stay
intact. The optional installed CSafeLoader uses safe constructors; known parse/
Unicode/value rejection or missing C support retains the original safe reader on
identical text. No C writer, output repair, shared native authority cache, new
schema, renderer version, dependency or ADR was introduced.

Every strict snapshot, native input/artifact/frozen-finding recomputation,
expected-format byte/digest check, safe parse, complete mapping equality,
acceptance/reload/export authority gate remains. This implements an execution-cost
correction under master §§34/37/38, Phase8 D8/F8 and ADR040–044. It preserves report
semantics rather than introducing a new product phase.

Files changed:

- `src/novelty_harness/reporting/yaml_io.py`: isolated safe I/O helpers and cache lifecycle.
- `src/novelty_harness/reporting/rendering.py`: use those helpers at the existing write/read points.
- `tests/unit/reporting/test_yaml_io.py`:49new deterministic cases for bytes, parser compatibility, safety and lifecycle.
- `tests/unit/reporting/test_rendering_yaml.py`: existing emitter-failure interception follows the actual safe call; closure assertions retained.
- `tests/integration/test_private_alpha_saved_report.py`: one opt-in real native archive reload/output/frozen-authority proof.
- Reviewed design/plan: `docs/superpowers/specs/2026-11-19-private-alpha-report-latency-design.md` and `docs/superpowers/plans/2026-11-19-private-alpha-report-latency-plan.md`.
- This receipt and maintained `docs/development/{status,private-alpha-status}.yaml`.

## Exact output and authority proof

Original immutable archive SHA256:
`6889d68a296ae7b0f4ab2b0073c093567f1be55a910ca2b612a8a42c1af814d0`.
A fresh hash-verified database copy passed real authoritative repository load,
all Q1–Q9/limitations, original UNASSESSABLE/frozen authority and normal rendering.
The copied database remained byte-identical after the read. All exact original
output lengths and SHA256 fingerprints matched:

| Format | Bytes | SHA256 |
| --- | ---: | --- |
| JSON | 203093111 | a77bc8a02a5f14226ccc8cb8e7cc6a466aa9936e15c6821c238750b17c5d2cb7 |
| YAML | 176539337 | 38dc269aa2cce2429c714ebcabbbaf5569d947c85c9006d22f524e301ea478dc |
| Markdown | 6357774 | 3e852aa55026fb376b31bd854cc6c36af41217ff6f4f078810d57223607fbbb3 |

## Verification and source accounting

Evidence directory: `.novelty-harness/alpha-evidence/20261115/latency-profile-20261119/`.
Fresh collection selected122unique nodes. The new regression RED recorded two
intended failures (repeated analysis and absent fast-reader helper). A preliminary
61case helper/YAML GREEN passed; overlapping runs are not added to the unique count.
Final qualified checks passed121cases/363phases in1157.547724seconds; the separate
single saved-native case passed all3phases in216.423818seconds. Both actual native
children exited0 with cleanup complete, no timeout or skips. Complete affected
owners: new YAML I/O, rendering, YAML lifetime, parity, digest, payload and report
goldens. Three additional native controls proved accepted reopen/replay, fallback
recomputation rejection and revoked Phase6 authority rejection.

Exact executed commands (from repository root; node inventories and command/source
receipts are retained in the evidence directory):

```text
.venv/bin/python .novelty-harness/alpha-evidence/20261115/alpha-mechanical-check.py .novelty-harness/alpha-evidence/20261115/latency-profile-20261119/red-01 tests/unit/reporting/test_yaml_io.py::test_repeated_scalars_are_analyzed_once_per_write_and_freshly_next_write tests/unit/reporting/test_yaml_io.py::test_safe_reader_uses_available_c_backend
.venv/bin/python .novelty-harness/alpha-evidence/20261115/alpha-mechanical-check.py .novelty-harness/alpha-evidence/20261115/latency-profile-20261119/helper-green-01 tests/unit/reporting/test_yaml_io.py tests/unit/reporting/test_rendering_yaml.py
.venv/bin/python .novelty-harness/alpha-evidence/20261115/latency-profile-20261119/collect_checks.py
.venv/bin/python .novelty-harness/alpha-evidence/20261115/latency-profile-20261119/run_checks.py
.venv/bin/python .novelty-harness/alpha-evidence/20261115/latency-profile-20261119/run_saved_check.py
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright
node --check src/novelty_harness/web/static/app.js
.venv/bin/python .novelty-harness/alpha-evidence/20261115/alpha-report-latency-service-restart.py
git diff --check
```

The first qualified batch itself PASSED. Its local orchestration wrapper then
returned1 because it compared the successful state `PASSED` to the wrong literal
`COMPLETE`. This happened after the complete native receipt; it launched no saved
proof. `affected-orchestration-disposition.json` preserves that distinction. Only
the remaining single node was subsequently launched; no121case repeat or assertion
relaxation occurred. Initial strict typing found one constant-name reassignment;
using a lowercase optional-backend variable resolved it. Final Ruff/format(506files),
whole configured strict Pyright(0errors/warnings/information) and node syntax all
exited0. Locked dependencies, explicit plugins/offline/socket policy, source byte/
mode manifests, qualified sequential guard, finite deadlines and owned cleanup
were retained; no memory cap or veto was added.

Independent architecture, plan and implementation reviews are distinct artifacts
in the evidence directory. Final implementation review SHA256
`ab09552cab3afc92611ae3d17752d6938fc4223ce88fd1417724ce614a565508` is
PASS with no Critical/Important issue in this scope. It reconciled all531current
application/test/runner/lock/config byte+mode entries with both native receipts.
Final checkpoint/source comparison and restore-bundle receipts remain in the same
evidence directory; documentation-only handoff changes are separately identified.

## Outcomes and remaining work

Scoped dependency readiness and implementation review for this correction PASS.
Overall original prerequisite readiness remains169/274, with105remaining; its
historical campaign was not restarted. Phase8/9/system formal acceptance remains
OPEN. `uv run python scripts/verify.py`, clean detached formal verification and
comprehensive independent acceptance were not performed or waived by this work.

Report payload size remains large, and Python scalar emission is the main remaining
profile cost. Full live idea-to-report quality/latency remains unproven:24failed
live jobs remain preserved. The prior recorded full-workflow proof retains its
original source identity; this run adds current native report compatibility proof
without rerunning research or invoking paid models. A new paid submission requires
a new explicit decision within the remaining43/169capacity. No further design
change, ADR or budget increase is requested by this correction.
