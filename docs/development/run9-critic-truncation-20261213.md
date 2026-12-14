# Run 9: critic answer cut off at the output limit (diagnosis, 2026-12-13)

Evidence (read only): `.novelty-harness/alpha-evidence/20261213/live-smoke-05/job`
(run 9), compared with `live-smoke-03` (run 7) and `live-smoke-04` (run 8). Code
references are to `537f2dd`.

## What the record shows

| item | value | source |
| --- | --- | --- |
| task / prompt | `criticize_search` / `search-critic-v3` (first, full critique) | `semantic-calls.jsonl` row 13 |
| outcome | `PROVIDER_FAILURE`, `DEEPSEEK_INVALID_RESPONSE` | same; `model-results.jsonl` last row |
| finish reason | `length` | `model-diagnostics.jsonl` last row |
| content | 107,221 characters, 84,728 non-whitespace (21 % whitespace) | same |
| usage | 13,064 input tokens, 32,768 output tokens (= the per-call `max_tokens`) | `model-observations.jsonl` |
| latency | 149,958 ms (timeout 180 s) | `runs/asm_*/trace.jsonl` |
| raw text | not stored (`raw_text: null`) | `model-results.jsonl` |

The run then ended: the provider failure surfaced as `SemanticOutputValidationError`
(`PROVIDER_FAILURE`), which `run_with_reask` re-raises unconditionally
(`runtime/semantic/reask.py`, the `except SemanticOutputValidationError` branch only
re-asks `INVALID` answers), so ADR-056 gave no retry.

### All 32,768 tokens were answer content

* The critic is built with `runner()` (`web/assessment.py:818-822`); `runner()`
  sets `deepseek_thinking` only when `thinking=True` (`web/assessment.py:690-692`),
  and the adapter defaults to `"disabled"` (`providers/deepseek.py:323`, sent as
  `"thinking": {"type": "disabled"}` at `:330`). Only the planner uses
  `runner(thinking=True)` (`web/assessment.py:816`).
* With thinking disabled DeepSeek returns no `reasoning_content`, so
  `completion_tokens` (stored as `output_tokens`) counts content only. The ratio
  107,221 / 32,768 = 3.27 characters per token matches the earlier thinking-off
  critic calls (run 7 first critic: 17,112 / 5,724 = 2.99) and not the thinking-on
  calls (run 9 `normalize_idea`: 1,092 characters for 2,373 tokens).
* The adapter rejects any `finish_reason` other than `stop` before parsing
  (`providers/deepseek.py:448-449`); a parse failure of the text would land in the
  same `except` (`:477-478`). Both give `DEEPSEEK_INVALID_RESPONSE`, and
  `result(failure=...)` keeps no text (`:479` is the only `raw=` path).

### The request is not stored

Only digests are stored: the semantic request hash
`04ae5208…c0ed` (`semantic-calls.jsonl`, computed over task, schema, context
blocks and config in `runtime/semantic/structured.py`) and the provider payload hash
`8c5c562f…a034` (`model-diagnostics.jsonl`, `trace.jsonl`; `canonical_hash(payload)`
in `providers/deepseek.py`). No request body, plan block or `phase3/research_plan`
artifact was written before the failure (`runs/asm_*/phase3/` holds only
`family_applicability.json`). The request is reconstructible in principle from the
persisted inputs (canonical idea, MCU graph, applicability, the five validated
`plan_research` answers in `model-results.jsonl`) and could be verified against the
two digests, but that was not done here.

### Comparison with runs 7 and 8

| run | critic call | prompt | input tok | output tok | content chars | issues | MATERIAL/WARNING/INFO | cited query IDs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 7 | full | v1 | 77,352 | 5,724 | 17,112 | 12 | 2/4/6 | 277 |
| 7 | scoped | changed-v1 | 60,831 | 8,848 | 24,118 | 13 | 0/6/7 | 476 |
| 7 | scoped | changed-v1 | 53,200 | 16,937 | 45,801 | 18 | 0/4/14 | 1,001 |
| 8 | full | v2 | 78,315 | 3,157 | 10,990 | 12 | 2/5/5 | 89 |
| 8 | full | v2 | 85,740 | 13,037 | 34,976 | 12 | 2/3/7 | 792 |
| 8 | scoped | changed-v2 | 49,575 | 7,331 | 20,648 | 9 | 2/4/3 | 477 |
| 9 | full | v3 | 13,064 | 32,768 (cut) | 107,221 | ? | ? | ? |

All earlier critic calls finished with `stop`. Their explanations averaged 280-450
characters (max 742) and corrections 120-200 (max 430). The size driver in runs 7/8
was citation lists: one issue cited 225 query IDs and one answer 1,001 citations
(the plans then had 369-387 intents). Run 9's plan was much smaller (50 intents,
research-plan-v2, searchable families only), and its input was a sixth of the
earlier ones, yet the answer was at least three times longer than any earlier
critic answer. With only 50 query IDs to cite, citations cannot explain 107 k
characters; at the earlier 1.2-2 k characters per issue the answer held at least
55-90 issues, i.e. an enumeration (for example one issue per category per MCU: 13
categories x 5 MCUs = 65) or a degenerate repetition. The 21 % whitespace matches
earlier prose-heavy critic answers (21-28 %), so it was not a whitespace loop. Which
of the two it was cannot be decided without the text; task 1 below stores it.

## What invites a very long critic answer

Nothing in the critic contract bounds the answer:

* No maximum number of issues: `SearchPlanIssue` list in every critic proposal
  (`research/critique.py:98-124`, `issues: tuple[SearchPlanIssue, ...]`) and in
  `SearchPlanReview` (`research/models.py:104`).
* No length bound on the free-text fields `explanation` and `required_correction`
  (`research/models.py:95-96`, `NonBlankText` only), and no bound on `query_ids`
  (`:94`).
* No field for "further problems not listed", so the only way to report a problem
  is to write it out in full.
* The prompt asks for exhaustive listing: "Examine translation, concepts, ... and
  overreliance on user terminology" over thirteen categories, then "Record structured
  issues" (`research/critique.py:49-53`) and "still record every WARNING and INFO
  issue in full with faithful severity" (`:55-56`).
* The transport's critic grounding contract (applied to every `criticize_search`,
  `providers/deepseek.py:261-283`) adds "Retain every distinct MATERIAL, WARNING and
  INFO problem with faithful severity. Do not force PASS, suppress a real issue or
  lower its severity for brevity or budget" (`:271-273`), "retaining all affected
  actual query IDs" (`:277`) and "Keep distinct or branch-specific problems separate"
  (`:278-279`). Its one counterweight, "do not invent an issue per category, query or
  branch merely to show coverage" (`:270-271`), is about invented issues, not real
  ones; the generic "Keep rationales concise" and "Finish the complete JSON object
  within the configured output budget" (`:305-309`) give the model no number.
* Critic v3's design rules (`research/critique.py:80-88`) tell the critic not to
  raise MATERIAL issues for DIRECT_CANONICAL wording, declared ambiguity or
  unsearchable families. They lower severities, not the number of issues: problems
  the model still sees are kept as WARNING/INFO, which the status rule says to
  record "in full".
* Plan v2 input: the critic sees only searchable families' applicability rows
  (`research/critique.py:_shown`, `_plan_view`). With one searchable family per MCU
  a per-branch enumeration is the same as a per-MCU enumeration; nothing in the
  input asks for it, but nothing caps it either.
* Every per-issue enumeration multiplies by the checklist: `checked_categories` must
  list all thirteen categories (`_check_proposal`), and the grounding contract asks
  the critic to "Examine all checklist categories" per plan.

## Conclusion

The critic call was cut off by the 32,768-token per-call limit while writing
answer content (thinking was off), on a small input. The prompt and schema ask for
every problem in full with no cap on issue count, text length or citations, and
earlier critic answers were already growing (up to 16,937 tokens). The exact shape
of the 107 k-character answer is unknown because the adapter discards the text of
an unreadable answer and ADR-056 does not retry a provider failure.

Changes (this branch, reference profile only): store the text of an unreadable
answer (task 1); `search-critic-v4` with a stated and enforced issue cap, text
limits and unlisted-problem counts (task 2); one journaled retry of a cut-off
answer with the verdict guard (task 3); ADR-060.
