# ADR-077: Journal the full re-ask note in the reference profile

- Status: **Accepted**. Owner cards: cmsg_013vPvbKqECnSwXDG4Wp1FhmD7qu39mSiHcFhhDnVz2Mny answered 2026-12-16T23:44:05Z ("At 4 AM, normal price") and cmsg_013vPvbKqECnSwXDG4Wp1FhmTtypQqeyrVXUMaLeR8JWRE answered 2026-12-17T05:26:46Z ("Done, the file is downloaded"): the Mac reviews the fix file and run 14 uses what passes. Independent Mac review 17 Dec: CONFORMING WITH FINDINGS (minor: journal_failures never surfaced; no test of the reference-profile wiring; broad except counts programming bugs). 107 focused tests passed. Merged into main as 72879cc (with ADR-078 excluded). Earlier history: Independent review CHANGES REQUIRED (2 blocking: write order and error masking; Phase 7/8 markers; tests), all fixed; re-review CONFORMING. Branch `claude/p6-no-citation-fix` on 2de53ec. Not merged.
- Date: 16 December 2026

## Context

In run 13 one named re-ask fired (revise_search, RESEARCH_RELATIONSHIP_TERMS) and the run recovered. The journals (`recovery-attempts.jsonl`, `step-recoveries.jsonl` and `phase3/plan_recoveries.jsonl`) kept only the category, so nobody can read what the model was actually told.

## Decision

In the reference profile, the job's audited model provider (`web/assessment.py`, `_AuditedModelProvider`) appends one row to `reask-notes.jsonl` in the job folder for every request whose trusted instruction carries a re-ask note. A re-ask note is the text from the first re-ask marker on. Each row holds:
- the policy `alpha-reask-note-journal-v1`;
- the task;
- the provider request hash (null if the call raised);
- the note's sha256 and length;
- the note itself, capped at 8,000 characters, with a truncated flag.

The markers are "\nRecovery policy " (`run_with_reask` and `run_step_reask` including the unreadable-answer retry, the native recovery of `AlphaSemanticRunner`, the research-plan re-asks) and the fixed Phase 7 and Phase 8 recovery instructions (a Phase 7 batch retry adds its allowed rule constant after it). All steps of a job use this one provider. When a step re-ask runs through the native runner, one note can hold both policies' feedback and the fixed protocol text after it; all of it is application text.

## Safety

- The journal is best effort: it is written after the `model-results.jsonl` row, and a write failure (disk, symlink) is counted in the in-memory `journal_failures` attribute (not yet surfaced) and never fails the call or replaces an error.
- The note is application-authored by design: fixed notes, schema paths, positions, enum values and fixed phrases (ADR-073 to ADR-075).
- Only trusted instruction blocks are read. The rejected proposal travels in an untrusted context block and is never journaled.
- Request bytes, `model-results.jsonl` and every existing journal and hash binding are unchanged. The legacy profile writes nothing new.

## Tests

`tests/unit/web/test_reask_note_journal.py`:
- run 6's alignment re-ask is journaled whole and holds no feature ID from the rejected answer;
- requests and `model-results.jsonl` are byte-identical with the journal on and off.
