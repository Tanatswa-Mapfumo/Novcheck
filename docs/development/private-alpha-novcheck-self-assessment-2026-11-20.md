# Novcheck harness self-assessment — failed live trial and local correction

The owner approved the exact343word Novelty Assessment Harness description for one
paid assessment. Job25 `9925bc3bf76749a1bd39da8332e3a879` failed during normalization
after3actual model calls. **Research never started; there is no novelty verdict or
completed report.** Native supervisor exit1,cleanup complete,no timeout,342.300283s.
The failed trial and all original responses remain preserved.

Actual usage is now129/169calls,40unused. The one-submission approval is consumed;
no automatic resubmission or additional paid operation is authorized. Protected
configuration now enforces40remaining calls, with its original43call file backed
up privately. Output ceiling32768 and deadline1800seconds are unchanged. AWS was
not contacted or restarted.

## Exact observed failure

Every response passed the schema and contained matching verbatim attributions for
all35/34/34material values respectively. Each also attributed two
`explicit_unknowns` fields. The native validator requires exactly the material
field paths, excluding unknown/ambiguous metadata; all three failed that exact-set
check. Replaying the unchanged responses reproduces this failure. There were no
missing material paths, duplicate paths, unequal excerpts or material values absent
from the original input. A failed intake is not evidence about Novcheck's novelty.

The base and alpha recovery instructions said “material” without enumerating its
boundary. The local correction names the four scalar and six array material fields
in the existing alpha-owned first/retry instruction, requires exact excerpts and
numeric item paths, excludes unknown/ambiguous/metadata attribution paths, and
explicitly preserves uncertainty in its separate fields.

Only one fixed instruction string in `src/novelty_harness/web/semantic.py` changed.
Native models, grounding validator, base prompt, versions, retry counts/policy,
response data, source input, budgets, research, adjudication and reporting are
unchanged. No response repair, ignored extra attribution, retroactive acceptance,
new dependency, schema change or ADR. Master §§9/10 and INV05/12/15 remain intact.
Implementation checkpoint: `89b4fd144483c372e5b703ecb399c984c633df90`.

## Verification and review

Evidence: `.novelty-harness/alpha-evidence/20261115/novcheck-self-assessment-20261120/`.
The credential-checked third structured response is retained unchanged in
`tests/fixtures/alpha_novcheck_normalization_recording.json`, without provider
metadata/raw reasoning. Four new cases in
`tests/unit/web/test_normalization_attribution_guidance.py` exercise actual native
normalization and recovery instructions, retained uncertainty, untrusted rejected
content, native rejection of the original response and unrelated-task isolation.

The definitive RED02 had2intended instruction assertion failures and2passing native/
isolation controls. RED01 also found a test expectation error: the ordinary runner
adds its generic untrusted-data warning to all instructions. The isolation control
was corrected to check absence of normalization guidance without prohibiting that
existing warning. No production change occurred before RED02.

GREEN01 passed **50unique cases/150setup-call-teardown phases**, actual child exit0,
source unchanged,1.28pytest/1.809105coordinator seconds. Five complete owners:
normalization guidance, semantic recovery, critic recovery, native normalization
and Phase2 understanding pipeline. Additionally, the actual production-composed
recorded HTTP preparation-failure consumer passed. This selected consumer is not
completion of its full private-alpha owner or a new end-to-end assessment proof.
The native report proof retains its original identity; no heavy report campaign
was repeated for this instruction-only correction.

Exact verification commands from the repository root:

```text
.venv/bin/python .novelty-harness/alpha-evidence/20261115/alpha-mechanical-check.py .novelty-harness/alpha-evidence/20261115/novcheck-self-assessment-20261120/normalization-guidance-red-02 tests/unit/web/test_normalization_attribution_guidance.py
.venv/bin/python .novelty-harness/alpha-evidence/20261115/alpha-mechanical-check.py .novelty-harness/alpha-evidence/20261115/novcheck-self-assessment-20261120/normalization-guidance-green-01 tests/unit/web/test_normalization_attribution_guidance.py tests/unit/web/test_semantic_recovery.py tests/unit/web/test_critic_recovery.py tests/unit/intake/test_normalization.py tests/integration/test_phase2_understanding_pipeline.py tests/integration/test_private_alpha_assessment.py::test_real_provider_shape_diagnostics_persist_after_native_preparation_failure
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright
node --check src/novelty_harness/web/static/app.js
git diff --check
```

Final static checks all exited0: Ruff, formatting507files, configured strict
whole-application Pyright(0errors/warnings/information), node syntax and whitespace.
Tests use explicit offline/socket/plugin policy and finite supervision. No live
network calls occurred in these tests. All533application/test/runner/lock/config
file hashes/modes match the GREEN source manifest.

Independent architecture, plan and implementation reviews are distinct. Final
implementation review is PASS/noCritical-or-Important, SHA256
`a527aee117ee4ade0c32e80558024c0e573a5e14422ee9e93e6c96d63ae894ec`.
Design/plan are under `docs/superpowers/{specs,plans}/` with
`2026-11-20-private-alpha-normalization-attribution-` filenames. Documentation/status
and quickstart report the failed trial, actual budget and focused correction.

## Current state and limits

Owned loopback service PID47163 runs the correction at127.0.0.1:8765. The previous
owned34004 was identity-checked and stopped. Fresh login/page/recovery return200,
unauthenticated job access401 and all failed-job exports404. This refresh used
zero model calls; receipt `local-service-normalization-guidance-proof.json` remains
in the parent evidence directory. All25failed jobs and previous evidence survive.

Scoped local dependency/implementation review PASS does not prove future DeepSeek
compliance or assess the harness's novelty. Original prerequisite readiness remains
169/274 and Phase8/9/system formal acceptance remainsOPEN; no formal verification,
detached acceptance or broader scientific-quality claim was made. OpenAlex/Crossref
metadata/abstract coverage remains limited; web/software-product/patent gaps remain.
A fresh paid assessment requires another explicit one-submission decision within
40unused/169overall, using the same approved input unless separately revised.
