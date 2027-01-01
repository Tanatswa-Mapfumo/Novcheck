# ADR-148: Each structural test lists the parts it finds; "passed" follows from the list

- Status: **Proposed**. Built at 0 paid calls on the build thread's ruling of 1 January 2027 (about 21:50 UTC, review change (a) of the typed batch's findings). A verdict rule, off by default; without it every request and record is byte-identical. It needs the cloud's separate review, the Mac's read and Tanatswa's card before use. A replay cannot test it (the saved answers are in the old shape); its first paid test is the next batch.
- Ref: `claude/v11-review-failed-parts`, on ADR-146's tip `claude/v11-reask-faults` (0316110d).
- Rule name (verdict rule, named by the approval record under `verdict_rules`): `review-failed-parts-v1`. Reference reconciliation profile with part-scope-v3 only.
- Date: 1 January 2027.

## Context

The structure review answers the six structural tests (master spec, "Required decomposition tests") with `passed` true, false or null and a list `mcu_ids`. A test that is not passed blocks the parts it names, or every target when it names none. In the typed batch of 1 January, 13 tests failed over 6 reviews; each named parts (none was a bare "no"), but one REMOVAL test answered false while its own explanation said every part is needed, and named all six parts, so it blocked every component. The answer shape lets `passed` and the reasoning disagree.

## Decision

With `review-failed-parts-v1`, the review is asked for a different answer shape (`mcu-structural-review-lists-v1`). Every test gives `judged` (false only when the test cannot be decided) and exactly one list, named for what it lists:

| Test | List | What it lists |
|---|---|---|
| REMOVAL | `removable_without_loss_mcu_ids` | parts that could be removed without losing a claimed contribution |
| INDEPENDENCE | `not_comparable_alone_mcu_ids` | parts that cannot be compared with prior work by themselves |
| RELATIONSHIP_PRESERVATION | `mechanism_broken_mcu_ids` | parts whose split destroys the mechanism (an essential link is lost) |
| MERGE | `bundles_independent_units_mcu_ids` | parts that bundle independent units |
| PARAPHRASE_STABILITY | `differs_between_views_mcu_ids` | parts not materially equivalent between the two readings |
| SPECIFICITY | `context_detail_only_mcu_ids` | parts whose apparent novelty rests only on contextual detail |

The answer has no `passed` field. The native view derives it: not judged gives null (the listed parts, or every target when none, as today); judged with an empty list gives passed; judged with parts listed gives failed, naming exactly those parts. So a failed test always names its parts, and a "no" that contradicts an empty list cannot occur. Everything else of the review (digests, context binding judgments, evidence rule, the six tests once each) is unchanged.

The native view (`StructuralReviewListedV1`) is a `StructuralReviewV2` with the derived tests and the model's own lists kept beside them. Validation, the fixed-note re-ask and its notes, the ADR-056 guard that a re-ask may not change a verdict (now the derived verdict, read from the lists also for schema-rejected answers), the reconciliation result, the disagreement scope and the question tracing all read it exactly as they read a review today. The result's `prompt_version` is the lists version, and the stored `mcu_structural_review_v2.json` is the native view.

### After the separate review (CONFORMING WITH FINDINGS)

- A re-ask may not move a failed test onto other parts: the ADR-053 guard pins each test's judged state, its severity AND the set of construction parts its own list names (under this rule the list is the judgment). An id that is no part of the construction is not pinned, so the REVIEW_TEST_REFERENCE re-ask can still correct it (the confirmation review's finding); when a test listed no construction part at all (a lone misspelled id), its set is not pinned, so the id can be replaced, but emptying the list is still a change from failed to passed and ends the step. Across schema re-asks, the web runner's step guard pins the derived verdict and severity only, as for the old shape, so a malformed id can be corrected there too; so across those schema re-asks a failed test could still move onto other parts (a stated limit); the set is pinned by the ADR-053 guard on every validator re-ask.
- The re-ask notes speak the lists shape (`REVIEW_LISTS_NOTES`: the same messages and categories as the review's notes, in terms of `judged` and each entry's own list, never `passed` or `mcu_ids`), and the instruction says "Unknown is judged false" instead of the old "Unknown is null".
- A test that is not judged lists the parts its undecided question concerns, not parts it finds; the prompt says so.
- The pipeline refuses the rule without the structural scope as well as without the reference profile; the web runner takes the lists version from the rule's own module.
- Not done: the report has no sentence of its own for the rule (the generic "Research rule ... was in use" line stands, as for typed-decomposition-v1), and the fault paths still name `structural_tests[k].mcu_ids[j]` of the derived view.

## Consequences and limits

- A test that fails names the parts it finds, so only those parts are blocked; a test the model reasons through to "nothing fails" passes.
- The meaning of each list follows the master spec's question. Whether the model fills the lists as intended is unmeasured; the next batch is the test (compare the failed tests and their parts with the explanations).
- The re-ask's fault list for a wrong part id still names the path `structural_tests[k].mcu_ids[j]` of the native view, not the list's own name.
- The frozen scorer of the typed batch loads `mcu_structural_review_v2.json` as the old contract; with this rule on it must load the native view (`StructuralReviewListedV1`) instead. That change goes with the next batch's marks, not here.
- Like the other research rules, the adjudication port's own pair checks do not name it.

## Tests

`tests/unit/mcu/test_review_lists.py`: each test gives exactly its own list and no `passed`; `passed` is derived (four cases); verdict facts are read from the lists, unreadable rows refused; the instruction names every list; on, the review is asked for lists and read through the derived view; a listed part fails the test for that part only; a re-ask may not change a derived verdict; off, the review request is unchanged; the rule is known to the scope, the kit and the pipeline.
