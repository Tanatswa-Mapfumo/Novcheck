# What a 33-call live run could still cover (2026-12-12)

Context: per-unit research planning (ADR-054, owner-approved 23:31Z) is expected to take 37 calls for a run the size of run 04 (5 MCUs, 9 families), with no retries. With one critique-and-revision round it takes 41. The per-run live-smoke cap is 33. Raising it to 45 is the owner's decision, and I won't raise it unless they allow it.

## Keeping 33: expected coverage on the reference idea

These counts come from the ADR-054 table, where "expected" means no retries.

| Calls | Through |
|---|---|
| 1-4 | intake (normalize, sufficiency, two decompositions) |
| 5-6 | reference plan and structural review (both passed first try in run 04) |
| 7 | family applicability |
| 8-12 | per-unit research planning (5) |
| 13 | search critique (more if a revision is needed) |
| — | live OpenAlex/Crossref retrieval (no model calls; counted separately) |
| 14-23 | Phase 6 evidence mapping and support verification (about 2 per target) |
| 24-27 | Phase 7 first pass and rebuttals |
| 28-37 | Phase 7 judges, about 10 |

- **The run stops early.** With 33 calls it stops before the judges finish. The BEFORE_PHASE7 budget gate may refuse earlier if its known mandatory work is more than the calls left. Either way the job fails and no report is accepted or exported.
- **What it would still prove live:** per-unit planning within the output cap, the search critique, real literature retrieval, Phase 6 mapping and verification on real sources, and the Phase 7 planning gate. Each of these would be running live for the first time.
- **What it cannot prove:** judges, report compilation and the exported summary.

Other ways to fit 33 without raising the cap:
- **Smaller idea.** A smaller test idea, such as the 2-MCU recorded fixture idea at about 26 calls, would fit. It is a different input from the approved reference idea, so it needs owner approval of the input.
- **Run in two halves.** Not available: jobs do not resume across runs.

## Proposals to lower the common-case call count (not built)

1. **Revise only the units the critique named.** Already done: ADR-054 revises only the MCUs named by non-INFO issues. A first-pass PASS costs no revisions. Nothing more to save here.
2. **Batch Phase 6 evidence mapping across targets.** Today it is one map call plus one verify call per target, about 10 calls for 5 targets. One map call for all targets, keeping per-target verification, would save about 4 calls, bringing the common case to about 33.
   - This is a design change to Phase 6 that needs an ADR, tests and independent review.
   - It has the same output-size risk as research planning on larger ideas, so it would need a size check.
3. **Single judge order for non-high-impact disputes.** Already the rule: two orders only for HIGH_IMPACT. Nothing to save without weakening the order-bias check.
4. **Skip the search critique when the merged plan passes native checks.** Not recommended. The independent critique is the semantic coverage check, and removing it weakens coverage.

## Recommendation

Raise the per-run cap to 45 for this idea. 45 is less than the 56 approved calls left, and the spend stop stays at the remaining $4.52. If the owner keeps 33, the most useful 33-call run is the reference idea as planned. It would show the first live retrieval and Phase 6, but it cannot reach an accepted report.
