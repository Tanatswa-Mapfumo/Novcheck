# Second-half design notes (2026-12-13)

- Status: design notes only. Nothing here is implemented except where it says so. Each change below needs owner approval, and (iii) needs an ADR.
- Inputs: `docs/development/second-half-prompt-audit-20261213.md` (branch `claude/second-half-prompt-audit`, commit 35e9905), ADR-056, source at ddc37f8.
- Profile: `private-alpha-reference-batch-v1`, model `deepseek-v4-pro`.

## (i) The 32,768 output-token limit

### Where it is set

- It is a configured setting, not a constant in the provider. `AlphaSettings.max_output_tokens` in `src/novelty_harness/web/config.py:25` has default **8192** and the bound `ge=256, le=32768`. The env key is `NOVCHECK_ALPHA_MAX_OUTPUT_TOKENS`. It is one of the bounded overlay fields (`_OVERLAY_FIELDS`, same file).
- The live smoke run pins it. `scripts/live_smoke.py:42` sets `MAX_OUTPUT_TOKENS = 32768`. The script writes the overlay, re-reads the effective settings, and **refuses** the run if `max_output_tokens != MAX_OUTPUT_TOKENS` (`live_smoke.py` around line 491). The approval record carries `maximum_output_tokens_per_call`, and the spend bound is `cap * MAX_OUTPUT_TOKENS` (`token_bound`, `spend_bound`).
- It applies to every step, not only Phase 7. `web/assessment.py:666` passes it once to `DeepSeekProvider(max_output_tokens=...)`, and `providers/deepseek.py:331` sends it as `max_tokens` in every request payload. `LLMCallConfig` has no per-call token field, so no step can raise or lower it alone.
- Tests that pin it: `tests/unit/web/test_config.py` (default 8192, opt-in 32768, bound), and `tests/unit/web/test_live_smoke_kit.py:89`, `:243` and `:330`.

### Expected Phase 7 batch output on a real run

- A real run has about 5 units and 5 to 8 committed comparisons. `partition_targets` uses `max_targets=8`, so all 5 targets go in **one group**: 1 prosecution call and 1 defense call. The batch runner has thinking off, so the whole limit is answer text.
- The e2e answers (`tests/fixtures/reference_alpha_transport.py:batch_reply`) give one challenge (prosecution) or one point (defense) for the target that holds the fixture's comparison, and empty cases for the others. Measured as records, each answer has three parts:
  - **Case shell**: 4 scope IDs plus `case_id`. About 170 tokens.
  - **Challenge**: the 4 scope IDs (about 150 tokens; the audit measured 3 to 3.5 characters per token for 64-hex IDs), plus `argument_id`, a thesis of 1 to 2 sentences, `effect`, and 4 citation lists of 1 ID each. About 300 tokens.
  - **Defense point**: the same without source, version and passage lists. About 250 tokens.
  - Input needs and research gaps are about 200 tokens each.
- Estimate for 5 targets and 5 to 8 comparisons:
  - **Prosecution**, 1 to 2 challenges per comparison and 0 to 10 needs or gaps: 850 + 1.5k to 4.8k + 0 to 2k, which is **about 2.5k to 8k tokens**.
  - **Defense**, about 1 point per comparison: 850 + 1.25k to 2k + 0 to 2k, which is **about 2k to 5k tokens**.
  - Pretty-printed JSON adds about 10 to 20%.
- So 32,768 leaves about 4x headroom at this size. The web default of 8,192 would be exceeded only in the upper tail of prosecution.
- The audit's 12k to 25k is for 15 comparisons with about 3 challenges each. That is the code maximum for 5 targets, not the expected run.
- At the limit, `finish_reason=length` is a provider failure. The outcome is `UNKNOWN`, and the run ends with no retry.

### What changing it would involve

The owner-side fact is that the provider publishes a 384K max output and a 1M context. Raising the limit to, say, 65,536 or 131,072 involves these changes:

1. **Config bound.** Raise `le=32768` in `web/config.py:25`, and update `test_config.py`. The 8192 default can stay.
2. **Live smoke pin.** Change `MAX_OUTPUT_TOKENS` in `live_smoke.py`, and update `test_live_smoke_kit.py`. The approval record's `maximum_output_tokens_per_call` must name the new value, so a **fresh owner approval record** is needed. The run refuses on a mismatch, as designed.
3. **Spend bound.** The worst-case output bound is `45 x limit`. That is 1.47M tokens at 32K, 2.9M at 64K, and 17.3M at 384K. Under DeepSeek pricing the 384K bound is about 12 times today's output bound. The approval's spend figure must be recomputed.
4. **All steps change together.** Thinking steps (understanding, planning) would also be allowed longer reasoning, which affects cost and latency. To raise only Phase 7, a per-call override is needed. One way is an explicit `LLMCallConfig.metadata` key read in `deepseek.py`, set only on `runner(batch=True)`. That is about 10 lines and 2 tests. It changes Phase 7 wire bytes but no semantic hash, because the metadata is already in the batch configuration identity.
5. **No recorded fixture pins `max_tokens`.** No reference recording hashes it. `wire_request_digest` is computed from the actual bytes and is never compared with a constant.

The context window (1M) is not a constraint: the audit estimates about 300k tokens per Phase 7 batch request.

## (ii) Crossref results never carry passages

### Where passages come from

- **OpenAlex.** `providers/openalex.py:54` `_decode_abstract_index` turns `abstract_inverted_index` into text. Lines 119-134 put it in the hit metadata as `abstract`, with `abstract_projection="openalex-inverted-index-v1"`. `evidence/pipeline.py:126` `_abstract_from_metadata` reads `raw_metadata["abstract"]`. `_resolve_content` (`pipeline.py:133-176`) then returns `ABSTRACT_ONLY` with that text, because `MetadataOnlyResolver` (`web/assessment.py:511`) never returns full text. Normalization makes the passage from it.
- **Crossref.** `CrossrefWork` (`providers/crossref.py:50-60`) parses no `abstract` field, and `WireModel` is `extra="ignore"`. The hit metadata (`crossref.py:146-153`) has no `abstract`. So every Crossref hit resolves to `METADATA_ONLY` (`pipeline.py:172-176`). It is not eligible for mapping (`select_candidate_sources`), so no Phase 6 call is made for it.
- Candidates are keyed per provider (`research/retrieval/executor.py:93`, `provider:hash(source id)`). A DOI that both providers return is fused later by identifier, and `max(_ACCESS_PREFERENCE)` keeps OpenAlex's abstract. So a fused duplicate does not lose its passage. But a Crossref-only work yields nothing.
- `unit-round-robin-v1` (`research/adaptive/scheduling.py`) runs each query's actions in provider order. `fair_page_size` gives each action `max(1, D // A)` documents. With OpenAlex and Crossref both scheduled per query, about half of the 12-document budget goes to Crossref, which yields no evidence.

### Option A: parse Crossref's `abstract` (JATS) when present

- **Change, in `providers/crossref.py`:**
  - Add `abstract: str | None = None` to `CrossrefWork`.
  - Add a JATS-to-text helper built on stdlib `html.parser`: drop tags, keep text, unescape entities, collapse whitespace, and drop a leading `Abstract` title.
  - Emit `abstract`, `abstract_available` and `abstract_projection="crossref-jats-v1"` in the hit metadata.
- **Gate it on the reference profile.** Add a constructor flag (for example `abstracts: bool = False`) to `CrossrefProvider` and `CrossrefRetrievalProvider`, set in `web/assessment.py:744` only for the reference profile. This keeps legacy hit metadata byte-identical.
- **Keep identity unchanged.** A DOI-less work's `provider_source_id` is `canonical_hash(work.model_dump(mode="json"))` (`crossref.py:142`). Adding the field would change that ID. The hash must exclude `abstract`, and a test must pin this.
- **Size:** 3 source files and about 40 to 50 lines; 1 test file and 6 to 8 tests (about 90 lines):
  - stripping of nested tags and entities;
  - the leading title is dropped;
  - an absent or blank abstract keeps today's metadata;
  - the DOI-less ID is unchanged;
  - legacy is off by default;
  - a pipeline test showing `ABSTRACT_ONLY` and one passage.
- **Versioning:** the projection label `crossref-jats-v1` and the profile flag. No persisted schema changes, because the passage is an ordinary `ABSTRACT_ONLY` passage.
- **Risks:**
  - **JATS stripping.** Markup varies (`jats:p`, `jats:sec`, `jats:title`, inline `jats:italic`, MathML), and some publishers deposit HTML or plain text. Stripping by tag is safe, because no exact-quote rule exists in Phase 6 or 7 and passages are NFC-normalised and hashed by us. But MathML may produce noisy text.
  - **Coverage.** Many Crossref records deposit no abstract, so the gain is partial and depends on the publisher.
  - **Calls.** More passages mean more `map_evidence` and `verify_support` calls. That pushes harder on the 45-call cap the audit already flags.
  - **Recorded fixtures.** The e2e transport answers Crossref with `items: []` (`reference_alpha_transport.py:288`), so the e2e is unchanged. `tests/fixtures/phase4.py` and `known_items` hold no `abstract` keys. No golden file changes.

### Option B: give the fair share preferentially to providers or works that carry passages

- **Change.** Add a new schedule `unit-round-robin-v2` in `scheduling.py`. Its sort key places actions of providers whose descriptor states they supply abstracts (OpenAlex) before those that do not (Crossref) inside each round. `fair_page_size` counts only passage-capable actions in A, and Crossref actions get the leftover, possibly 0, which is then skipped and traced.
- **Wiring.** This needs a new descriptor capability (for example `"abstracts"` in `ProviderDescriptor.search_capabilities` for OpenAlex) or an explicit allow-list. It also needs the `InitialScheduling` literal, `adaptive/pipeline.py` (the page cap and a limitation line for skipped actions), and `web/assessment.py:819`.
- **Size:** 4 to 5 source files and about 50 to 70 lines; 6 to 8 tests (about 120 lines):
  - deterministic order;
  - the fair share counts only passage-capable actions;
  - Crossref is skipped when nothing remains, and the skip is traced and reported as a limitation;
  - v1 unchanged;
  - reference composition.
- **Versioning:** the new schedule label `unit-round-robin-v2`. The `InitialScreeningSchedule` trace record already carries `scheduling` and `page_rule`.
- **Risks:**
  - **Coverage claims.** Crossref may get zero documents. The report must not imply Crossref was searched with a share it did not get. AGENTS.md section 6 requires explicit, traced fallbacks.
  - **Discovery breadth.** Bibliographic matching finds some works that OpenAlex ranks low. Those are metadata-only today anyway, so no evidence is lost now.
  - **Plan-recorder tests.** The budget planner's document arithmetic and existing scheduling tests depend on v1's page rule.

### Which is smaller

**A is smaller** in files and lines, and it is local to one provider. It also turns some Crossref hits into evidence rather than discarding them. B changes the shared scheduler and the coverage semantics. A also has the lower semantic risk: the only identity hazard is the DOI-less hash, and that is easy to pin. A's benefit depends on publisher abstract coverage, so the two can be combined later. B could be scoped to "Crossref last within a round" without zero shares.

## (iii) `verify_support` failures end the run: ADR draft

### Current behaviour

- In `Phase6Pipeline._assess_candidate` (`evidence/phase6_pipeline.py:435`), `map_source_to_mcu` runs inside a `try` (`:462-470`). That `try` catches `SemanticOutputValidationError`, `MappingValidationError` **and `StepVerdictChanged`**. The candidate is recorded as `FAILED_MAPPING` with an `UNASSESSABLE` classification, an `EVIDENCE_MAPPING_FAILED` trace and a report limitation row.
- `select_support_passages` is caught (`PassageSelectionError`, recorded as `FAILED_PASSAGE_SELECTION`).
- `verify_with_context_retry` (`:554`) is **not** caught. All of these end the whole job:
  - a provider failure (HTTP error, timeout, `finish_reason=length`);
  - a second schema rejection;
  - `VerificationValidationError` after the ADR-056 re-ask;
  - a first answer with unreadable facts;
  - `StepVerdictChanged`;
  - `BudgetExhausted`.
- The candidate ledger already reserves `FAILED_VERIFICATION` (`evidence/graph/assessment_ledger.py:141`). `CandidateAssessmentResult.status` (`phase6_pipeline.py:146`) does not include it.

### Options

1. **Keep terminal** (status quo). This is simple and conservative. One bad verify call among 5 to 15 ends a paid run that has already spent most of its calls.
2. **Catch and record the target as unverified (`FAILED_VERIFICATION`).** This applies on the reference profile only. The catch covers exactly `SemanticOutputValidationError` and `VerificationValidationError` after the ADR-056 retry, and the unreadable-facts terminal rejection.
   - The candidate gets an `UNASSESSABLE` classification (`selection_failure="Support could not be verified"`), a `FAILED_VERIFICATION` result and ledger row, an `EVIDENCE_VERIFICATION_FAILED` trace event, and the existing `CANDIDATE_LIMITATION` report row.
   - No edge, chain or comparison is committed.
3. **As option 2, but also catch provider failures.** This is not recommended. A provider failure is not a model judgement, and the WireBudget and journals treat it as `UNKNOWN`. It should stay terminal, like Phase 7's `PROVIDER_FAILURE`.

### Interaction with the no-verdict-change guard

- `StepVerdictChanged` **must stay terminal** for `verify_support`. It means a paid retry tried to change a support state. Recording the candidate as merely "unverified" would hide that a retry produced a different verdict, and would treat a guard violation like an ordinary failure. The catch must therefore be an exact type list that excludes `StepVerdictChanged` (and `BudgetExhausted` and `CancelledError`). A test must show that `StepVerdictChanged` still ends the run.
- This is deliberately **asymmetric** with the mapper, whose `try` already catches `StepVerdictChanged` (ADR-056, "`map_evidence` drop after the retry"). The ADR should state the asymmetry and why:
  - a mapping verdict change drops a candidate before any support is claimed;
  - a verification verdict change is a change of the support state itself.
- Alternatively, the ADR could make mapping terminal too. That would be a legacy behaviour change.
- The ADR-056 guard is unchanged: the retry still cannot change a judged commitment's state. Option 2 only decides what happens **after** the step has finally failed.

### Budget and report effects

- **Budget.** A failed verify has already spent 1 or 2 calls under the `WireBudget`. Option 2 lets the run continue and spend further calls. So a run can now reach `BudgetExhausted` later, in Phase 6 or Phase 7, where before it stopped at the failure. Nothing is refunded. The 45-call cap remains the hard stop, and `BudgetExhausted` stays terminal.
- **Report.** The target can lose its only comparison. An `UNASSESSABLE` classification with a visible `CANDIDATE_LIMITATION` row is the conservative side, and it keeps "missing evidence != novelty". Conclusion strength is already capped by Phase 7's Gate D and sufficiency when comparisons are missing. The report must name the failure: a candidate that failed verification must not read as "no prior art found".
- **Versioning.** The new status value is `FAILED_VERIFICATION` in `CandidateAssessmentResult` (the ledger already allows it). It is set only on the reference profile, through a `Phase6Pipeline` flag set in `web/assessment.py`, so legacy runs keep terminal semantics and byte-identical artifacts.
- **Size:** 2 to 3 source files and about 50 lines; about 5 tests:
  - schema or validation failure becomes `FAILED_VERIFICATION` and the run continues;
  - unreadable facts are recorded;
  - `StepVerdictChanged` stays terminal;
  - a provider failure stays terminal;
  - legacy stays terminal.
