# Private alpha output-limit decision: pending

The current approved output ceiling remains **8,192 tokens per call**. No increase
has been applied. The owner has been asked to approve an explicit opt-in ceiling of
**32,768 tokens** for only the **46 remaining attempts**, preserving the existing
**111-attempt overall ceiling**, model, 30-minute independent worker deadline and
all native scientific/security/provenance gates. This permits up to four times the
maximum output tokens per remaining call; no dollar charge or success is inferred.
The ordinary default would remain8,192. No further live request is being launched
while this decision is pending.

The latest actual job `2db1ea1a946d4d06970bc33c19173453` at clean `edf5e26` failed
in the structural critic before reaching the newly configured planner. Its sixth
model response supplied output usage8,192, `finish_reason=length`, content characters0
and nonwhitespace characters0. The new version1 private diagnostics record this
without storing content or provider reasoning. It proves that this response exhausted
its generation ceiling before returning JSON, without inventing a token breakdown.
The actual native child exited1 after225.144seconds, cleanup completed and the
admission lock was confirmed free. All16 failed jobs remain preserved;65 actual
dispatch reservations are counted overall. No native verdict or accepted report exists.

DeepSeek documents larger explicit `max_tokens` values and defines `length` as an
output/context limit condition; this supports a larger opt-in request as a concrete
option, not a guarantee of a valid response. [DeepSeek Chat Completions API](https://api-docs.deepseek.com/api/create-chat-completion/).

The independent proposal/test-plan review is **READY CONDITIONAL ON EXPLICIT USER
APPROVAL**, not runtime permission. File:
`.novelty-harness/alpha-evidence/20261115/independentalpha-output-limit-proposal-review.md`,
SHA256 `fb44a778aa362813c12a180d8008b9429dd14e12d9a288de55be12e1186e92e4`.
AGENTS§2 permits an explicit user decision for this material operational-bound change;
a separate ADR is not additionally required. Previous “continue” messages do not
approve this newly proposed ceiling. A new direct response to this specific question
must arrive before enabling or using it.

Conditional implementation/test plan:

1. Preserve default8,192, allow a server-only explicit ceiling no greater than32,768,
   and test explicit opt-in/default preservation/rejection above the new ceiling.
2. Test the actual recorded HTTP payload carries exactly the configured allowance,
   with no hidden retry or change to actual-call bounds, native validation or privacy.
3. Complete affected development/static checks and independent implementation
   disposition; record the exact user decision and source/configuration identity.
4. Only after approval and those checks, opt the protected trial profile into32,768
   with at most46 remaining calls. Preserve all65 prior reservations, failed jobs,
   original approvals, default profile and protected configuration backups.

No batching, diagnostic schema change, retry expansion, relaxed scientific gate,
new phase or public deployment is proposed. The current planner/native scientific
pipeline remains live-unproven. Existing139-case development and final7-case changed
owner/static evidence stays attached to its actual source. Native prerequisite
readiness and comprehensive formal Phase8/9/system acceptance remain OPEN. AWS has
not been contacted or restarted.

## Superseding explicit decision and implementation verification

The owner answered **“Approve 32,768 tokens per call”** to the exact remaining46/111
overall/30-minute proposal. The immutable approval record is
`.novelty-harness/alpha-evidence/20261115/output-limit-approval.json`. Earlier pending
wording above preserves the original proposal; this explicit answer now supplies
the AGENTS§2 decision. No separate ADR was added.

Only `src/novelty_harness/web/config.py` changes production behavior: the opt-in upper
bound becomes32,768, while default8,192/minimum256 and all other bounds remain.
`tests/unit/web/test_config.py` adds private-file/default and upper/lower-bound
controls. `tests/contract/test_deepseek_provider.py` proves an actual recorded HTTP
payload carries32,768 and a one-dispatch budget still blocks the next call. No
provider implementation, native/core/schema/prompt/gate/deadline/retry changed.
This implements approved alpha Tasks1–2/Task4 operational bounds and the explicit
user decision; master§3 G-09 cost transparency plus FR-AUD-001/FR-OBS-002 remain.

Observed RED `output-limit-red-01`: two intended32,768 acceptance failures and two
existing bound controls pass. Complete affected development verification
`output-limit-full-green-01`:143passed in18.63seconds, actualexit0/sourceunchanged,
coordinator19.178seconds. Exact launched child command:

```sh
.venv/bin/python -B -m scripts.recovery.pytest_child \
  .novelty-harness/alpha-evidence/20261115/output-limit-full-green-01/job.json
```

The directory retains all13complete-owner selectors, exact source/environment,
phase evidence and receipt. Explicit offline plugins/default Internet block and
credential-scrubbed environment were preserved. The one expected warning confirms
non-loopback traffic is blocked. `output-limit-static-final.json` records exact
Ruff check/format (28files), configured strict DeepSeek+web Pyright and JavaScript
syntax commands: allactualexit0, strict0errors/warnings/info. These are development
checks; remaining native prerequisites and formal acceptance remain open. The
larger allowance does not guarantee another live run will produce an accepted report.

Independent implementation PASS, Critical0/Important0: `independentalpha-output-limit-implementation-review.md`, SHA256 `6ded3c0da383e8f3d27016baad0d23066248a3e7d075053f40b3c6e20841c6c1`. The protected trial profile is now explicitly32,768/maxcalls46/deadline1800/reportcalls0, mode0600 with its previous configuration preserved. No live request was sent by this configuration step.
