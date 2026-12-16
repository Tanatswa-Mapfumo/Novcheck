# ADR-077: Journal the full re-ask note in the reference profile

- Status: **Proposed**. Independent review CHANGES REQUIRED (2 blocking: write order and error masking; Phase 7/8 markers; tests), all fixed. Branch `claude/p6-no-citation-fix` on 2de53ec. Not merged.
- Date: 16 December 2026

## Context

In run 13 one named re-ask fired (revise_search, RESEARCH_RELATIONSHIP_TERMS) and the run recovered. The journals (`recovery-attempts.jsonl`, `step-recoveries.jsonl` and `phase3/plan_recoveries.jsonl`) kept only the category, so nobody can read what the model was actually told.

## Decision

In the reference profile, the job's audited model provider (`web/assessment.py`, `_AuditedModelProvider`) appends one row to `reask-notes.jsonl` in the job folder for every request whose trusted instruction carries a re-ask note. A re-ask note is the text from the first "\nRecovery policy " on. Each row holds:
- the policy `alpha-reask-note-journal-v1`;
- the task;
- the provider request hash (null if the call raised);
- the note's sha256 and length;
- the note itself, capped at 8,000 characters, with a truncated flag.

This one hook covers every re-ask path that goes through the job's provider: `run_with_reask` and `run_step_reask`, the native recovery of `AlphaSemanticRunner`, and the research-plan re-asks.

## Safety

- The journal is best effort: it is written after the `model-results.jsonl` row, and a write failure (disk, symlink) is counted in `journal_failures` and never fails the call or replaces an error.

- The note is application-authored by design: fixed notes, schema paths, positions, enum values and fixed phrases (ADR-073 to ADR-075).
- Only trusted instruction blocks are read. The rejected proposal travels in an untrusted context block and is never journaled.
- Request bytes, `model-results.jsonl` and every existing journal and hash binding are unchanged. The legacy profile writes nothing new.

## Tests

`tests/unit/web/test_reask_note_journal.py`:
- run 6's alignment re-ask is journaled whole and holds no feature ID from the rejected answer;
- requests and `model-results.jsonl` are byte-identical with the journal on and off.
