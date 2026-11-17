# Internal DeepSeek streamed-transfer supplement: reviewed implementation

Scope is the already approved Task1 LLMProvider wire adapter, not a new UI feature,
phase, scientific schema, provider, output cap, retry or acceptance policy. The user's
repeated instruction to finish the approved implementation delegates routine internal
transport choices. No new user preference is missing. Existing design/trust/native
contracts remain binding; seek independent scope/design/test-plan disposition before
implementation and a narrow implementation disposition after the tests.

Evidence: the last two decompose_a calls returned the same safe transport failure at
60.514814 and60.526598seconds, with client read timeout180. No proxy environment names
were present. GETmodels returned200. Exact exception subtype/root cause is unknown;
a fixed connection/first-byte/idle boundary is a hypothesis. No hidden retry or new
paid call is justified merely by the hypothesis. All71 actual prior attempts count,
40remain within111, output32768/deadline1800/modelpro unchanged.

Alternatives: keep non-streaming and risk the observed boundary; use documented SSE
transfer so tokens/keepalive bytes may arrive during generation (selected); broaden
retry/timeout/provider/batching policies (deferred). SSE is wire framing only. Ordinary
httpx.post consumes arriving response bytes into its normal buffer; only after a
complete response does the adapter decode protocol events. No partial model result is
adopted. This does not guarantee removal of an unidentified network boundary.

Request stream:true and stream_options.include_usage:true, preserve JSON mode/no tools,
actual request hashing, one real dispatch and all bounds. Strict UTF8 SSE data frames,
blank separators, CRLF/LF and documented keepalive comments; preserve Unicode content
exactly. Reconstruct only content deltas, without shortening, repairing JSON, changing
IDs/material, inferring fields or storing provider reasoning. Require one index0 choice,
assistant role, consistent completion ID/model, one terminal finish marker and exact
[DONE], no data/content after terminal/DONE. Reject malformed/duplicate JSON fields,
multiple choices, wrong indices, changed identity/model, tools/refusals, missing terminal
or DONE, bad UTF8, unsupported framing and error events. Model only the currently
documented final one-choice/finish/usage chunk with no new content; do not silently add
an obsolete empty-choices usage-only shape. Usage stays optional observational metadata;
if supplied, it belongs to the terminal event. Preserve explicit application/json (or
legacy no-content-type) complete-response compatibility, still strictly decoded.

Scan raw response, decoded events and reconstructed content for credentials before
adopting metadata/result. Split or escaped credential reflection is rejected with the
existing safe failure code and metadata reset. Ignore reasoning deltas and never
return/persist the SSE buffer or reasoning. Pass exact reassembled content through the
existing complete JSON-object/StructuredResult/native schema/grounding pipeline; retain
existing observations/diagnostic schema, safe failure states, actual token usage only
when supplied and all audit joins. Provider/budget/deadline/cancellation failures remain
terminal; no retry/fallback-to-weaker-provider or recovery expansion.

Test-first steps:
1. Add real HTTP MockTransport/AsyncByteStream framing cases and observe missing-stream
   RED. Shared provider contract and exact fragmented UTF8/Unicode content, CRLF/comments,
   hidden reasoning exclusion, complete final usage and unchanged32768/one-attempt cap.
2. Add negative protocol table: missing DONE/finish, length, malformed/duplicate event,
   extra/wrong choice, identity/model changes, tools/refusal, post-terminal/post-DONE
   content, bad UTF8 and unsupported usage frame. Add split/escaped credential cases.
3. Implement the minimal decoder and payload switch; re-run complete provider owner.
4. Complete all affected alpha owners (same offline/explicit plugin/native/loopback
   discipline), Ruff/format/configured strict Pyright and JavaScript syntax; reconcile
   exact source and preserve all failures. Independent implementation review before
   another explicitly counted same-idea continuation. Formal/native prerequisite
   acceptance remains separate and OPEN; no historical campaign restart.

Primary protocol sources:
[Chat Completions API](https://api-docs.deepseek.com/api/create-chat-completion/)
[Keep-alive protocol](https://api-docs.deepseek.com/quick_start/rate_limit/)

## Implementation and actual development verification

Independent bounded design/test-plan review READY, Critical0/Important0:
`independentalpha-stream-transport-design-review.md`, SHA256
`53a703e5d16cd1c686f135f70c66d49bba7c5c7d4d083cff3060b1e445487678`.
This fits already approved Tasks1–2; no new ADR/user decision, paid allowance or
scientific policy was introduced. The agent selected the internal transport choice
under delegated implementation authority; it is not represented as a new user choice.

Changed implementation: `src/novelty_harness/providers/deepseek.py`. New complete
contract owner: `tests/contract/test_deepseek_streaming.py`,22cases. Four intended
missing-feature REDs and17 existing fail-closed controls in `stream-transport-red-01`
were observed. Positive fragmented UTF8/Unicode/shared-contract and final usage,
sixteen malformed protocol controls, split/escaped credential checks, actual length
diagnostics and interrupted-transfer/no-retry are covered. Existing complete-JSON
provider contracts remain supported and tested explicitly.53provider/stream checks
passed at `stream-transport-green-01` before the additional interruption control.

The complete14-owner development set passed165cases. The first static check found
two strict unknown-list-type diagnostics, preserved at
`stream-transport-static-first-failed.json`. An explicit list[object] cast after
validation corrected typing without changing protocol behavior. Fresh complete
165cases/495phases passed20.06seconds, coordinator20.616seconds, actualexit0 and
sourceunchanged at `stream-transport-full-green-02`. Exact launched child command:

```sh
.venv/bin/python -B -m scripts.recovery.pytest_child \
  .novelty-harness/alpha-evidence/20261115/stream-transport-full-green-02/job.json
```

All complete-owner selectors/source/environment/phase/receipt bindings are retained
there. Offline explicit plugins/default Internet blocking remain; one expected warning
proves non-loopback sockets are blocked. Final `stream-transport-static-final.json`
records exact Ruff check/format29files, configured strict DeepSeek+web Pyright and
JavaScript syntax commands: allactualexit0, strict0errors/warnings/info. Initial
complete165PASS before the cast remains a distinct valid earlier-source receipt.

Requirements: approved alpha Task1 strict bounded structured transport and Tasks2/4
real native wiring/proof; master FR-AUD-001/FR-OBS-002 provenance and safe operational
failure remain. No streamed partial data becomes a scientific artifact/result; exact
completed content still crosses the original native schema/grounding/freeze/report
accept/load/export gates. The public response and diagnostic schemas remain unchanged.
No dependencies, provider fallback, retries, B batching, domain/core/prompt version,
worker deadline or memory policy changed. The current source is not proof that a
60.5-second network condition was fixed.

All18failed jobs and71actual reservations are preserved.40remain within the existing
111 envelope; approved output32768/modelpro/deadline1800 unchanged. Native prerequisite
readiness and comprehensive formal acceptance remain OPEN, and no accepted live report
has been produced. AWS has not been contacted/restarted.

Independent implementation PASS, Critical0/Important0: `independentalpha-stream-transport-implementation-review.md`, SHA256 `9abaf36d6cbdd5e9d309a0589dff1f03a0c713e4fa7965804c842df78b7cb5cc`. Actual transport effect and accepted-report proof remain unproven; this is scoped implementation closure only.
