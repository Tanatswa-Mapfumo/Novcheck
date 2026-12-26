# ADR-095: Gate A's answer is kept for identical packet and target

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1Fhm3hhXkipNFeZCGySnheMq96 answered 2026-12-26T18:57:05Z ("Done, try a fourth time, all changes": judges only, up to 16 calls, at most 1.50 dollars; a retry fixes only the faulty field, differences are picked by number, and a judge answer still refused is recorded while the run goes on). Merged into main at 35bc9a6 (claude/v5-card 70da2b4e). Independent Mac review 26 Dec of 42d91dbe..cfaeb089: CONFORMING WITH FINDINGS (minor: no test shows two packets that differ in content kept apart; only targets are varied). 50 passed.
- Date: 19 December 2026
- Follows: ADR-094 (the separate, zero-call report step).

## Context

The report step on run 15 took about 1 h 54 m on the cloud. A profile showed about 60% of that time inside `gates.evaluate_gate_a`. Its first line re-validates the whole sealed packet from its own JSON (`AdjudicationCasePacket.model_validate_json(packet.model_dump_json())`), and the report compile calls it again and again for the same packet and the same few targets.

## Decision

`evaluate_gate_a(packet, target)` passes the packet's and target's JSON to `_evaluate_gate_a_json`, which holds the original body under `functools.lru_cache(maxsize=64)`.

- The old body already began by re-parsing both inputs from exactly these JSON strings and read nothing else, so its answer was already a function of the two strings. The key is therefore complete: anything the JSON drops, the old body never saw.
- `model_dump_json()` still runs on every call, so a serialization error still fires each time.
- A refusal (a missing target, a validation error) is an exception and is never kept; it is raised again on every call.
- The answer is shared between callers. Every model in it is frozen with only immutable field types; a test locks this, so a later mutable field fails the test instead of leaking between callers.
- Memory: each entry keeps its packet JSON as key (run 15: about 0.4 MB), so at most about 25 MB per process.

## Evidence

- Unit tests (`tests/unit/adjudication/test_gate_a_memo.py`): identical inputs give one validation and one hit; a refusal is raised every time and never kept; each distinct target is validated on its own; the immutability lock. Adjudication tests: 349 passed before the lock test was added.
- Timing on the frozen run 15 replay store (zero calls; card set without ADR-090; both runs on this cloud machine under similar load):
  - with the memo: 3,811 s (63.5 min), peak 6.48 GB;
  - without (same base, card set without ADR-090): 7,458 s (124 min), peak 6.46 GB. The base run shared the machine with two test runs for most of its time, the memo run with fewer; the profile (about 60% of the time in Gate A) agrees with the size of the gain.
- Proof on the same frozen store (zero calls), memo vs no memo:
  - summary.md, evidence.md and report.md (48 MB) are byte-identical once the fresh report and invocation IDs and times are masked (one mask in each).
  - report.json and report.yaml also carry IDs and digests derived from those fresh IDs (compilation, artifact, block, claim IDs), and some lists are ordered by them, so a masked byte compare differs on any two report steps, memo or not. Compared with every hex identity, digest and time replaced and lists taken as multisets, the two report.json files have the same content hash (7cef2e4e…71ea); with list order kept they differ, as expected from ID-ordered lists.

## Consequences

- The report step is about twice as fast (124 to 63.5 minutes on this machine); its memory is unchanged (ADR-097 addresses memory).
- The remaining hot spot is `_validate_artifact_bindings`, which re-renders every saved fallback section after each new artifact (quadratic; about half the remaining time). A second memo there is possible but only if a proof stays byte-identical and no check is skipped; not part of this ADR.
