# ADR-060: Bounded critic answer (search-critic-v4) and one retry of an unreadable answer

- Status: DRAFT. Needs owner acceptance and an independent review before any paid run uses it.
- Date: 13 December 2026
- Input: `docs/development/run9-critic-truncation-20261213.md` (run 9: the first full `criticize_search` answer was cut off at the 32,768-token per-call limit, `DEEPSEEK_INVALID_RESPONSE`, no retry, text not kept).
- Scope: execution profile `private-alpha-reference-batch-v1` only. Legacy profiles keep byte-identical requests, artifacts and behaviour. (The v2/v3 unread-first-answer check in `_keep_critic` cannot change legacy behaviour only because the legacy profile has no step re-ask, `web/assessment.py:696`, so that guard never runs there.) No limit changes (documents 12, provider calls 24, 45-call cap, max output tokens 32,768).

## 1. Unreadable answers are kept (run record)

- `DeepSeekProvider(on_unreadable=...)` (opt-in). On `DEEPSEEK_INVALID_RESPONSE` with a completion text, the adapter publishes and keeps `UnreadableAnswer(request_hash, finish_reason, kind, text)`. `kind` is `OUTPUT_LIMIT` (finish reason `length`), `UNPARSABLE` (finish reason `stop` but the text is empty, not JSON, has a duplicate key or is not an object) or `OTHER` (any other finish reason, tool calls, refusal). Text that contains the credential is never kept. The returned `StructuredResult` is unchanged (`raw_text` stays `null`, so `model-results.jsonl` bytes are unchanged).
- The reference composition journals each one to `<data_dir>/model-unreadable.jsonl` (0o600, append, fsync; one line with `schema_version`, `request_hash`, `finish_reason`, `kind`, `characters`, `text`). The size is bounded only by the answer. Legacy constructs the adapter without the observer.

## 2. search-critic-v4: a bounded critic answer

Prompt `search-critic-v4` / `search-critic-changed-mcus-v4` = v3 (design rules and the ADR-058 set-aside) + answer bounds. v2 and v3 prompts, schemas, notes, guards, review serialization and review IDs are unchanged. Only the reference profile uses v4 (`web/assessment.py`).

| Bound | Value | Why |
|---|---|---|
| Listed issues | at most 12 (`MAX_ISSUES`) | Every earlier full critique listed 9-18 issues with at most 2 MATERIAL; 12 holds all of their MATERIAL and most WARNING issues. 12 x (600 + 600 characters + citations) stays far below the output limit. |
| Order | MATERIAL, then WARNING, then INFO | The list holds the most severe problems; the reviser sees every listed MATERIAL issue. |
| `explanation`, `required_correction` | at most 600 characters each (`MAX_ISSUE_TEXT`) | Earlier answers averaged 120-450 characters, maximum 742. |
| Unlisted problems | `unlisted_material_count`, `unlisted_warning_count` (integers >= 0, required) | A problem that does not fit is counted, not dropped. INFO problems that do not fit are left out. |
| Status | must reflect every problem found, listed or not | An unlisted MATERIAL problem means the status cannot be PASS. |

Citations (`query_ids`) are not capped: they define the issue's scope, which routes revision and re-critique (`issue_scope`), and truncating them would narrow that scope. The transport's critic grounding contract ("Retain every distinct ... problem") gets one sentence for tasks that state a cap: a counted problem is retained, not suppressed, and still decides the status (`providers/deepseek.py`, only when the instruction names `unlisted_material_count`).

**Enforcement.** The schema states `maxItems` / `maxLength` (descriptive only). `_check_proposal(v4=True)` enforces with exact messages, each with a fixed note in `CRITIC_NOTES_V4` and one ADR-056 retry: `critic listed more issues than the cap` (`CRITIC_ISSUE_CAP`), `critic issue text exceeds the length limit` (`CRITIC_ISSUE_TEXT`), `critic listed a MATERIAL issue after a lesser one` (`CRITIC_SEVERITY_ORDER`). The existing messages keep their categories; their v4 notes add "never lower either unlisted count; an issue removed from the list is added to the count of its severity". The AST scan checks that every message raised in `_check_proposal` has a v4 note and every `SearchPlanReview` validator message is a note or terminal.

Not rejected (conservative, and a retry could not fix them under the guard): fewer than 12 issues listed with a non-zero count, and an unlisted MATERIAL problem while WARNING/INFO issues are listed. Both still block PASS.

**Status (code-derived).** `_review` counts `unlisted_material_count > 0` as a MATERIAL issue: PASS becomes REVISE, and REVISE stays REVISE; at the revision limit the loop marks it BLOCKED exactly as for a listed MATERIAL issue. `SearchPlanReview` records both counts (omitted when absent, so v1-v3 reviews serialize and hash as before) and its validator refuses PASS with an unlisted MATERIAL count. The review ID includes the counts only for v4.

**Interactions.**
- ADR-058 set-aside: applies only to listed model issues with an `evidence_family`; an unlisted problem has no scope and is never set aside.
- Revision: unlisted MATERIAL or WARNING problems are plan-wide, so every plausible MCU is revised (`affected_mcus`) and the next critique is a full one (`scoped_recritique` returns `None`); `review_changed` refuses a prior review with unlisted problems. The reviser's review block carries the two counts (v4 reviews only).
- `carried_` / `guard_` issues: unchanged; deterministic guard issues are added after the model's list and are not capped.

**Retry guard (`_keep_findings_v4`).** v3's guard (status never toward PASS; each first non-INFO issue keeps category, severity, `mcu_id`, `evidence_family` and citing) plus the counts: a first non-INFO issue missing from the retry must be absorbed by its severity's count, `retry.unlisted[s] >= first.unlisted[s] + dropped[s]` for MATERIAL and WARNING. So a retry can never lower an unlisted MATERIAL count, drop a listed issue without counting it, or move a MATERIAL issue into the WARNING count. A first REVISE counts as PASS only if its issue list was read whole, it lists no MATERIAL issue and its unlisted MATERIAL count is 0. If the first status, issues, citations or counts cannot be read, the retry is judged by the outcome `_review` could derive, not by the model's raw status (review F1): it is refused unless it is BLOCKED, counts an unlisted MATERIAL problem, or lists a MATERIAL issue the set-aside can never touch (one that cites a query or names no evidence family). The same unread-first rule now applies to the v3 guard (`_keep_cited`) and, counting every MATERIAL issue since v2 has no set-aside, to v2's `_keep_critic`; readable first answers and all request bytes are unchanged.

## 3. One retry of a cut-off or unparsable answer

ADR-056 treats "a verdict that may exist but cannot be read" as a reason not to re-ask. A cut-off answer is exactly that, so the retry is allowed only with these rules:

- **Trigger.** A provider failure (`PROVIDER_FAILURE`) whose answer the provider kept (section 1; the runner reads it right after the failing call, which consumes it and checks the request hash, so a later failure of an identical payload never finds it — review F3) with kind `OUTPUT_LIMIT` or `UNPARSABLE`, on a step that opts in (`run_with_reask(truncation=...)`). `SemanticOutputValidationError.unreadable` carries the kept answer (the runner asks a provider that implements `UnreadableAnswerSource`); only the reference profile's provider keeps one. Every other provider failure, kind `OTHER`, budget denial and deadline stays terminal.
- **One retry per call.** It shares the existing two attempts: a second unreadable answer, or an unreadable answer after a noted rejection, ends the run as before. The retry is an ordinary `runner.run`, reserved by the run's `WireBudget`. The rejection is journaled (`STEP_ANSWER_UNREADABLE`, message `model answer was cut off or unreadable`, `will_retry=true`) in `step-recoveries.jsonl` (ADR-056 steps) or `phase3/plan_recoveries.jsonl` (ADR-055 units).
- **Request.** The original instruction plus a fixed note (`UNREADABLE_NOTE`: return one complete object within the stated limits; shorten free text, do not leave required items out). The unreadable text is never sent back.
- **(a) Read what can be read.** `read_json_prefix_cut` reads only complete top-level members of the cut-off object (a value counts only once the `,` or `}` after it is present) and, for an array cut part way, its complete elements; it also names the member that was being read when reading stopped. A repeated top-level key or a non-object start means nothing is readable. A step's `StepGuard.prefix(data, cut)` turns that into the step's facts, and the step's `keep` guards the retry against them (`StepVerdictChanged`, terminal). For the critic (v4): the status if complete, every complete issue (MATERIAL and WARNING pinned as in section 2) and the counts if complete. The facts count as complete only if the whole `issues` list was read (present and not the cut member, review F2); otherwise a REVISE never counts as PASS, and with unread counts the guard refuses any retry that could derive PASS (section 2).
- **(b) Verdict not shown on a verdict-bearing step.** The retry may not return the step's favourable outcome. For `criticize_search` the favourable outcome is a PASS review, judged on the code-derived status after the status rule and the set-aside. It is refused unless the prefix itself showed PASS: status PASS read, the whole issue list read with no MATERIAL issue (a cut issue list never shows PASS, review F2), and both counts read with 0 MATERIAL.
- **(c) Non-verdict steps** get a plain retry.

| Step (reference profile) | Truncation retry | Favourable outcome / reason |
|---|---|---|
| `criticize_search` full and scoped (v4) | yes, guarded (prefix reader) | PASS review |
| `criticize_search` v2/v3 (not on the reference profile) | yes when a step re-ask is set; no prefix reader, so a PASS is always refused | PASS review |
| `plan_research` per MCU (ADR-055 unit) | yes, plain | none (no verdict) |
| `revise_search` per MCU (ADR-055 unit) | yes, plain; a retry uses the second attempt, so ADR-057's must-act re-ask is not sent (`note_not_sent`, as for any first rejection) | none (no verdict) |
| `assess_families` | no (terminal) | Favourable outcome not well defined: NOT_APPLICABLE narrows the search, APPLICABLE widens it, and a partial matrix cannot be pinned by row without inviting a retry to fill rows differently. |
| `verify_support`, `map_evidence` | no (terminal) | Per-commitment states and per-dimension counts have no single favourable direction for novelty. |
| Phase 7 batch roles, rebuttal, judge | no (terminal) | Verdicts feed adjudication in both directions; batch attempts are bound by stored digests (ADR-056 amendment). |
| Understanding steps on `AlphaSemanticRunner` (normalize, sufficiency, decompositions, reconciliation, structure review, alignment) | no (terminal) | That runner owns its own native loop; not an ADR-056 shared-retry or plain guarded path. |
| Phase 8 report calls | no (terminal) | Separate repair budget; not an ADR-056 step. |

## Consequences

- A cut-off critic answer no longer ends the run if one shorter answer can be read; a cut-off answer whose verdict could have been favourable cannot become favourable by retrying.
- The critic's answer is bounded by the prompt and enforced in code; the reviser may see fewer listed WARNING/INFO issues, and unlisted problems force whole-plan revision and full re-critique (possibly more revision rounds within the existing limit of 2).
- Each retry is a paid call within the same 45-call cap.
- To revert: drop the commits. Legacy is unaffected either way (it has no step re-ask, so the v2 guard change never runs there); v3 remains available.
