# ADR-124: Under the scoped rule, a candidate's own question holds back only its part

- Status: **Accepted** after the Mac's independent review (CONFORMING WITH FINDINGS, no material finding open) and the owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmFMspJyVJpyJDXxQcamXjo5, answer cmsg_013vPvbKqECnSwXDG4Wp1FhmFhMALWK5RTVS9V2jJeQEgX at 2026-12-28T23:00:15Z, option "Yes, adopt the rules, then run"; merged squashed on main. Earlier: Built at 0 paid calls on the build thread's ruling of 28 Dec 2026 (18:00 UTC); NOT approved. It belongs to the scoped rule ("a question blocks only its parts") on the open owner card; the Mac reviews it with the stack.
- Branch: `claude/v10-run18-sweep`, one commit after ADR-123 on the stack ref `claude/v10-run18-stack-v3` (b8ec37ad).
- Amends: ADR-117 (which left candidate questions blocking every target), ADR-121 (the live scope).
- Date: 28 December 2026.

## Context

Under ADR-117 and ADR-121 a question that one reading attached to one of its candidates (`unresolved_questions`) is copied into the reconciliation's unresolved list as bare text, with no part named, so under scoped-v1 at g0 it holds back every target. A mock run showed this: one question on one candidate left every part Undecided.

## Decision

Only in the live run's own scope (ADR-121), which is derived with the run's own reconciliation construction and structural review:

1. The construction, the review and the construction's source inventory must be the ones the reconciliation names by digest (`construction_digest`, `review_digest`, `inventory_digest`), and the construction's resolutions must equal the reconciliation's. Otherwise nothing is traced (as before).
2. A candidate's question then always counts as one source of its text, beside any other source (a pair, a failed test, a combination-links item); the widest wins, as for every item. A text that is also a stated unknown of the idea stays as before.
3. The question reaches PARTS only if it is no plan or review item and no reading's global unknown, word for word, and every candidate (of either reading, in the inventory the reconciliation used, after any set-aside) that carries it, and every candidate the alignment paired with one of those under any relation but DISTINCT, was resolved to exactly one graph part. It then reaches all those parts, and so every combination holding one of them. Otherwise (a carrier or partner that became no part, several parts or a context-only entry) it holds back every target, as before.

The after-freeze re-adjudication script passes no construction, so it is unchanged. Default `every-target` runs are unchanged. The report lists the question with the part it held back.

## Risks

- A reading can attach a question about the whole idea to one candidate. It then holds back only that candidate's part. The rule follows the reading's own placement and has no further check.
- Only word-for-word equality ties a question to the plan, the review or an unknown. A reworded copy of the same question elsewhere is a separate item, and it is traced or held globally on its own terms.

## Review

Cloud adversarial review: CONFORMING WITH FINDINGS. F1 (material): the trace ignored alignment, so a question on one reading's candidate freed the part the other reading's matching candidate became; fixed by rule 3 (aligned partners). F2: a question colliding with a failed-test or pair text added only the other source; fixed by rule 2. F3: resolutions are now checked against the construction's. F4: tests added for each.

## Tests

`tests/unit/adjudication/test_question_tracing.py`, run through the real reference reconciliation:
- a question reaches its own part only;
- the same question on two candidates reaches both;
- it is untraced without the bound construction and review, or with a forged review;
- it holds back every target when it is also a plan item, a review item or a global unknown;
- it also reaches the part an aligned partner became (F1);
- a question equal to a failed test's text adds its own part (F2);
- it is not traced when the reconciliation's resolutions differ from the construction's;
- a stated unknown stays as it was.

The mock live run (recorded transport, part-scope-v3, scoped-v1) traced one question to its part. The other part was not held back.
