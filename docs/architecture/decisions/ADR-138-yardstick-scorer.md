# ADR-138: Yardstick scorer and single-prompt baseline, fixed before any run

- Status: Proposed (29 Dec 2026). Tooling only: no verdict, gate, store or report change.
- Ref: `claude/v11-yardstick-score`, on main e49170a.

## Context

A 20-idea yardstick (10 development, 10 held back; exists, combination, exists in part,
new, three with cut-offs after 1 September 2026) was written outside the repository, with
two gold answers per part (the true answer and the answer reachable through OpenAlex and
Crossref before the cut-off). To keep the scores honest, how a run is scored, and the
baseline it is compared with, are fixed before any run exists. The idea texts, labels and
sources are the owner's project material and are never committed; the script reads them
from the project folder.

## Decision

1. `scripts/yardstick_score.py` reads the yardstick folder and a results folder, makes no
   model call and no network call, and refuses unless every file named in the folder's
   `MANIFEST.txt` (the 20 write-ups, `gold/GOLD.json`, `gold/LABELS.json`) still has its
   recorded sha256.
2. A result is one JSON file per idea and system: the verdict for each gold part it kept
   (by gold part id), and calls, dollars and minutes. A person maps a run's targets to gold
   parts before scoring. The report's VerdictState names are mapped: NOT_NOVEL_AT_CLAIMED_LEVEL
   to exists, STRONG_EVIDENCE_OF_NOVELTY and POTENTIALLY_NOVEL to new,
   MIXED_CONTRIBUTION_SPECIFIC to exists in part, UNASSESSABLE to undecided.
3. Scores per system, development and held back apart: share of parts right against the
   true answer and against the reachable answer (gold "uncertain" parts left out; a missing
   or undecided part is not right); count of wrong "already exists" (verdict exists where
   gold is new) against each answer; share of gold parts kept as targets; undecided count;
   summed calls, dollars and minutes; ideas without results listed.
4. The single-prompt baseline's instruction text is the constant `BASELINE_PROMPT`; a test
   pins its sha256 (50bcea72…). One call per idea, same model and price table as the run it
   is compared with. Running it is a paid step and needs its own card.

## Risks

- Mapping targets to gold parts is a human step and can be biased; whoever maps should not
  see the verdict while mapping where possible, and the mapping is kept with the results.
- Twelve gold parts have fewer than two confirmed sources; their reachable answer is weaker.
- Small numbers: 3 new ideas per half. Scores are reported as counts as well as shares.

## Tests

`tests/unit/test_yardstick_score.py` on a made-up two-idea yardstick: both answers, both
halves, wrong "already exists", kept share, costs; a result keyed by an unknown part and a
changed write-up are refused; the baseline prompt's digest is pinned.
