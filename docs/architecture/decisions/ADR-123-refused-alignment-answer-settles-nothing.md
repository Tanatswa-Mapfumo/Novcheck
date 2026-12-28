# ADR-123: A refused alignment answer settles nothing instead of ending the run (call-confirmed-v1 only)

- Status: **Accepted** after the Mac's independent review (CONFORMING WITH FINDINGS, no material finding open) and the owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmFMspJyVJpyJDXxQcamXjo5, answer cmsg_013vPvbKqECnSwXDG4Wp1FhmFhMALWK5RTVS9V2jJeQEgX at 2026-12-28T23:00:15Z, option "Yes, adopt the rules, then run"; merged squashed on main. Earlier: Built at 0 paid calls during a run-ender sweep of the steps that run live for the first time under part-scope-v3; NOT approved. Needs the owner's own card before any merge or use.
- Branch: `claude/v10-run18-sweep`, one commit on the stack ref `claude/v10-run18-stack-v3` (b8ec37ad).
- Amends: ADR-120 (call-confirmed pairing), ADR-056 (the alignment re-ask).
- Date: 28 December 2026.

## Context

Under ADR-120 the alignment call (alignment-v3) is shown more pairs than before (SUBSUMES and OVERLAPPING as well as UNRESOLVED), so a mapping the reference check refuses is more likely: an ID the pairs do not hold, one part mapped in two pairs, two copies of one pair that differ. A mock sweep through the live runner (`AlphaSemanticRunner`, step guards on) showed every such answer ends the whole run after one re-ask: either the retry is refused again, or the step guard refuses a retry that maps a pair the first answer left out. A version echo that differs ends it at once. Every paid try so far has died at its newest live step.

ADR-120 already states that a call which maps nothing changes nothing: the pairs stay as the deterministic rule judged them, and an UNRESOLVED pair stays a disagreement item.

## Decision

Under alignment rule `call-confirmed-v1` only, when the call's answer is still refused after its one re-ask (the reference check's "invalid semantic alignment references", the step guard's verdict-changed refusal) or names another prompt version (that answer is never re-asked), alignment goes on with no mapping, exactly as if the call had mapped nothing. `mcu_alignment.json` records `call_refused` with the reason; the key is left out when unset, so every other alignment record is byte-identical.

- Nothing is settled by a refused answer, so it can only leave more pairs unresolved, never fewer (the safe side).
- Provider failures, budget denials and any other error still end the run.
- `exact-scope-v1` and `mutual-best-v1` are unchanged (a refused answer still ends the run).
- The re-ask itself is unchanged (at most one, faults named), so the call count is unchanged.

## Risks

- A run whose call is refused loses the call's pairing, so its parts are likelier to be held back by pair items; the report says so only through the record (the reader list of pair items already names those parts under the scoped rule).

## Review

Cloud adversarial review: CONFORMING WITH FINDINGS (nothing material). Fixed: the note no longer says every refusal followed a re-ask; tests compare with a real empty call, check the recorded reason, and cover a provider failure and a version mismatch under other rules. Stated: the note (fixed text, never model-authored) is part of the alignment record that the critic and plan calls are shown; without step guards a first refusal is not re-asked, but call-confirmed-v1 runs only in the reference profile, which always sets them.

## Tests

`tests/unit/mcu/test_alignment_call_refused.py`: five refused shapes settle nothing and record the reason; an accepted answer records nothing (key absent); the other rules still end; a budget denial still ends.
