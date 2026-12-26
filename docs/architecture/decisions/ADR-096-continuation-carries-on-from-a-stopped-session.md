# ADR-096: A continuation can carry on from a stopped paid session

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1Fhm3hhXkipNFeZCGySnheMq96 answered 2026-12-26T18:57:05Z ("Done, try a fourth time, all changes": judges only, up to 16 calls, at most 1.50 dollars; a retry fixes only the faulty field, differences are picked by number, and a judge answer still refused is recorded while the run goes on). Merged into main at 35bc9a6 (claude/v5-card 70da2b4e). Independent Mac review 26 Dec of cfaeb089..b3b8166b: CONFORMING WITH FINDINGS (minor: no end-to-end test that a saved refused answer is replayed, refused again and leads to the same retry; no chaining test; requests_after_walk is read from render.json unchecked, so an edited render could let calls go early, still counted and charged; a stopped request may go any number of times before the walk ends, fail-safe). 19 passed; the end-to-end carry-on test (-k reproduces_the_recorded_workflow) 1 passed.
- Date: 19 December 2026
- Follows: ADR-093 (reuse of accepted first passes) and ADR-094 (the paid step ends at freeze).

## Context

The paid part of a continuation runs rebuttals, then judges, then the freeze. If it stops part-way, every answer received so far is lost: a new try pays for all of them again. The stop could be the deadline, a refused answer after its retry, a transport failure or a lid close. ADR-093 can reuse only the two opening cases, and only when both were accepted.

Two facts make reuse exact:
- **Requests are deterministic.** A zero-call replay of run 15 on 19 Dec (08:15 UTC, card set without ADR-090) sent 14 requests. All 14 were byte for byte those of the 03:26 UTC replay, which ran on older code.
- **Every saved answer names its request.** Each line of `work/model-results.jsonl` carries `call.request_hash`, the canonical hash of the request it answered, and `sent/` keeps every request body. The two rebuttals run together and can finish in either order, so position is no key. The request hash is.

## Decision

`scripts/job_continuation.py --reuse-session <earlier paid directory>` (tooling only):

1. **Loading.** The source must be a paid continuation of the same job, packet and kind, with a start time. Its sent bodies are indexed by canonical request hash, and so are its saved answers.
   - It is refused if one request was sent twice with different bytes, or if one request hash has two different answers.
   - Only requests with both a sent body and a saved answer are reusable. Both opening cases must be among them.
   - A failed call (transport failure, timeout, unreadable answer) is saved with no answer. Its request counts as unanswered and becomes the first call of the carried-on run. If it was resent and answered, the answer is kept.
   - Refused answers are reusable too: replaying a refused answer leads to the same retry request as before, whose saved answer is reused in turn.
2. **Matching.** A request is answered in process only when its canonical hash equals a saved request's and its bytes are identical. The same canonical JSON with other bytes is refused before anything is sent.
3. **Render.** The render walks the saved answers and stops at the first request with no saved answer. It records:
   - the walk, as task, request sha256 and answer sha256 in order;
   - the requests after the walk;
   - the session record, which pins the saved requests' and answers' hashes.
   A render is complete under the usual rule (ADR-094).
4. **Paid gate and guard.**
   - The paid run needs a render of the same saved session.
   - The opening cases are pinned to the render as always.
   - The render's walk must show this session's own answers (answer hashes checked).
   - A saved request is answered in process, with no ledger row and no live-usage row, only if the rendered walk still has an unused use of it. The use is reserved when the guard passes it, so two requests in flight together cannot take one use.
   - Any other request is a call, allowed only if the render also stopped at it (the two rebuttals run together) or once the whole walk is done.
   - Everything else is refused before it is sent.
   - The call cap, spend stop, deadline and ledger count only real calls. The wire budget allows the rendered walk on top, as ADR-093 does.
   - The paid summary states `walk_as_rendered` (whether the paid walk equals the render's).
5. **Shown plainly.**
   - The render and the paid summary carry `reused_session`, the `walk` and `walk_calls: 0`.
   - Sent files of reused requests are named `*.reused-not-sent.json`.
   - The reader report, through the ADR-094 report step, opens with "How this run was made", carried on from an earlier session, with the count of reused answers. Appendix G, "Reused earlier answers", lists each reused request with both hashes and 0 calls.
   - The ADR-093 wording and bytes are unchanged; the notice gains a `scope` field whose default keeps them.
6. **Chaining.** The carried-on session records the reused bodies in `sent/` and their answers in its own `model-results.jsonl`. A later stop can therefore be carried on from it alone.
7. `--reuse-session` and `--reuse-first-passes` cannot be combined. The session option already covers the opening cases. A carried-on session cannot be an ADR-093 source, since its opening cases were never sent.

## What does not change

No product code, prompt, validator, guard, store rule or limit changes. Phase 7 sees the same answers in the same order as the earlier session saw them, so it accepts or refuses them exactly as it did then. Any difference shows as a refused request before a call.

## Tests

- **Fast** (`tests/unit/web/test_job_continuation_session_reuse.py`, 19):
  - only answered requests are reusable;
  - refusals of another job, packet, mode or start time;
  - both opening answers required;
  - two answers for one request refused;
  - an identical-bytes match only;
  - the walk check: the render's stop request may go during the walk, another call before the walk is done is refused, a saved request twice or outside the walk is refused, and new requests after the walk are calls;
  - the transport sends only unanswered requests;
  - the render walks then stops;
  - the session wording of the notice;
  - the command line refuses both reuse options together;
  - a failed call row leaves its request unanswered, and a resend answer is kept;
  - a render showing other answers is refused;
  - two in-flight requests cannot take one walk use;
  - a carried-on session is refused as an ADR-093 source.
- **Slow** (the equivalence test, `check_session`):
  - a paid run stops at its first judge request (a transport failure);
  - the render walks exactly the answered requests and stops at the judge;
  - the carried-on paid run sends only the remaining requests, writes ledger and usage rows only for those, and freezes the same findings as the uninterrupted run (the frozen ID itself differs, as it does after an ADR-093 reuse, because every run draws its own batch invocation, outcome, item and wire identities; the test compares the frozen document with those masked);
  - the report step's reader report states the reuse and lists it in G.

## Limits

- It helps only while the request-building code is unchanged between the tries. Any change to a prompt, display or rule changes the bytes, and nothing after that point is reused. That is the intent.
- An answer that arrived after a deadline cut is not in `model-results.jsonl` and is lost, as today.
- Reusing a refused answer replays the refusal and its retry request. If the earlier session's retry was never answered, that retry becomes the first call.
