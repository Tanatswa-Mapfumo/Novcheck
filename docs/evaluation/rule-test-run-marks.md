# Pass marks for the element rule's first live run (ADR-144, shape B)

- **Status.** Frozen by the build thread on 1 January 2027 (12:06 UTC), before the owner's card. These marks are fixed from now on. Any change needs a new page, with its reason, before the run.
- **Code under test.** claude/v11-rule-test-join bafd038e24213c41b444a9ee37dd53fa2cb14b3b (tree 55a423bf).
- **The run.** One run of yardstick idea D04 (development half). It uses 3 sources a part, cap 100, a 5,400 s deadline, 4.00 USD, and stops after the freeze. The rules are the typed batch's nine plus typed-parts-v1 and element-test-v1. The answer-recovery rules are call-time-limit-v1, decomposition-unreadable-retry-v1 and duplicate-keys-identical-v1. It runs under source-guard-v1 with as_of 2024-03-01.
- **What the commands file adds.** next-card/RULE-TEST-COMMANDS.md in project files holds the record and the commands.
- **Where the labels come from.** Labels are the yardstick's gold labels for D04. The Mac labels independently, as for the batch. This page names ids and rules only.

## Hard marks (any failure fails the run)

**H1. The run ends as planned.** It reaches the Phase 7 freeze within cap 100, 5,400 s and 4.00 USD, with no run-ender. A refusal by the finish check, or a stop by the spend stop, is reported as NOT RUN or STOPPED. It does not count as a failure of the rule. Such a run is finished or rerun only on a new card.

**H2. Time journal.** Every call's journal row carries `whole_call_seconds`. A trip is recorded as DEEPSEEK_CALL_TIME_LIMIT and resent at most once.

**H3. No gold part lost.**
- Each of D04's gold parts is a target, or the statement of a target.
- There are at most 8 targets.
- There is no refusal at the split.

**H4. One mark per target, rebuilt the same.**
- Every target carries exactly one `element_test_` mark.
- The cloud rebuilds the chart and marks from the frozen store at 0 calls, twice. The two rebuilds give identical bytes, and their marks equal the frozen ones.
- The reader report renders, and its scope check passes.

**H5. No wrong "already exists".**
- (a) No part labelled new carries the rule's exists mark (`element_test_one_source_shows_all`) or is printed as already existing.
- (b) Every "already exists" the run prints must be backed:
  - Each labeller reads only the cited passages of that one source, working alone.
  - Each must find that the one source shows every material element.
  - Where the labellers differ, a third reader decides.
  - No reader sees another's answer before giving their own.

**H6. No part labelled existing is printed as "potentially new"** anywhere in the report.

## Measured (deciding nothing in this run)

These are fixed now, so they cannot be read another way later.

**M1. Floor-met "not found" marks on parts labelled existing and reachable.**
- Each such mark (`element_test_not_found_floor_met`) is listed with the known works that the run's own search returned and the ones it missed.
- Why it is not hard: it is condition B3's question, and the frozen fair-test page gives that question to runs with deep search and the share. On today's search, which reads too little, such a mark is evidence about the search. The budget block keeps it from any reader.

**M2. Each part's decision against gold.** The decisions are EXISTS, NOT_FOUND, BELOW_FLOOR, or UNDECIDED with its reason. Each is compared with the part's "true" and "reachable" labels.

**M3. Floor works and blocks, per target:**
- own, elsewhere and unrouted floor works;
- the planned searches run for each part;
- the budget_stopped and access-failure blocks seen.

**M4. Cost and time against the commands file's section 5:**
- calls;
- seconds per step;
- time to first token;
- real spend.

## What a pass means

A pass means the pipeline ran live under the rule at 3 sources and printed nothing wrong on one idea. It does not adopt the rule. Adopting the rule is a separate decision, made against the yardstick's pass marks.
