# Second-half prompt audit: Phase 6 and Phase 7, reference profile (2026-12-13)

- Base: `ee9d345` (branch `claude/run9-final`, the run 9 option). This branch: `claude/second-half-prompt-audit`.
- Scope: profile `private-alpha-reference-batch-v1`, model `deepseek-v4-pro`, `max_output_tokens` 32768 (`scripts/live_smoke.py:42`), call cap 45 (`HARD_CALL_CAP`), unit round-robin, `max_documents=12`, `per_page` 1.
- Method: read the code only. No network calls, no paid calls. I did not run `test_reference_batch_alpha.py` or `test_private_alpha_assessment.py`.
- This updates `reference-path-model-steps-audit-20261213.md`, rows 12 to 16. That audit predates ADR-056's Phase 6 re-ask and `support-verifier-v2`.

## 1. Blockers and likely blockers, most certain first

1. **Call budget (near-certain under the 45-call cap).** The recorded e2e makes 1 `map_evidence` and 1 `verify_support` call per target, because its fixture returns the same work for every query. A real run is different:
   - `select_candidate_sources` gives each target up to `max_sources_per_mcu=3` sources that have an abstract (`phase6_pipeline.py:243-274`). It ranks by discovery path but still fills the slots with other units' sources.
   - So a 5-target run makes up to 15 `map_evidence` calls, plus 1 `verify_support` per mapping that has a matching or conflicting passage. That is about 20 to 30 Phase 6 calls, before any re-ask. The estimate in `full-live-run-estimate-20261213.md` has 10.
   - Calls without revisions or retries: first half 14 to 15, plus Phase 6 20 to 30, plus Phase 7 about 14. That is **48 to 59, over 45**, and close to the web cap of 60.
   - Phase 6 is only an "unknown contingency" in the budget plan, so nothing stops the run early. The calls are spent, then Phase 7's `replan()` fails as `KNOWN_INFEASIBLE`, or the provider returns `DEEPSEEK_CALL_BUDGET`.
   - Not a prompt issue, and not fixed here. Options: set `max_sources_per_mcu=1` on the reference profile, or raise the cap with owner approval.
2. **`verify_support` failures end the run (certain whenever one happens).** `verify_with_context_retry` is not inside the `try` at `phase6_pipeline.py:554`, unlike the mapper (`:470`). Any of these goes up through `vertical_slice` and ends the job:
   - A provider failure: an HTTP error, a timeout, or `finish_reason=length`. These are `PROVIDER_FAILURE` and are never re-asked.
   - A second schema rejection.
   - `StepVerdictChanged`.
   - A first answer whose facts cannot be read: a `commitment_id` that is not one of the supplied IDs (for example a miscopied `member:mcu_<hex>`), a state outside the five states, or two different states for one ID. These end the run with no re-ask (`reask.py:296-306`, `:342-346`; `verifier.py:_verifier_states`).

   The prompt itself is complete (see section 2). The risk is the number of calls (5 to 15) multiplied by the per-call provider failure rate. Not fixed here: catching it would change the legacy failure semantics and needs an ADR.
3. **Phase 7 request size (confirm the model's context limit).**
   - The e2e request is 540 KB, of which 149 KB is the Phase 6 view, for 5 comparisons (about 28 KB each).
   - A real run commits up to 15 comparisons, which adds about 350 to 400 KB on the wire. On top of the 650-750 KB that the plan-searchable doc estimates for a run-8-sized plan, that makes **about 1.0-1.1 MB per batch request, roughly 300k tokens**. JSON with 64-hex IDs runs about 3 to 3.5 characters per token.
   - If the context window of `deepseek-v4-pro` is under about 350k tokens, the first batch call fails with an HTTP 400. That is `PROVIDER_FAILURE`, which is recorded as `UNKNOWN`, and the run ends with no retry.
   - Not verifiable offline.
4. **Phase 7 batch output, against the 32,768-token limit (risk).**
   - Every nested record repeats 3 or 4 64-hex scope IDs, about 150 tokens per record.
   - With 5 targets, about 3 challenges each, input needs or research gaps, and `pass_<hex>`/`cls_<hex>` citations against 15 comparisons, I estimate 12k to 25k tokens. The batch runner does not enable thinking, so none of that budget goes to reasoning.
   - That fits, but with little margin. `finish_reason=length` leads to `UNKNOWN`, and the run ends with no retry.
   - At the web default of 8,192 tokens the call would fail.

**No certain prompt blocker.** In Phase 6 there are no exact-quote or span rules: models cite IDs only. Every rejection message that `map_evidence` and `verify_support` can produce from model output has a fixed note. In Phase 7, unknown messages are **not** terminal, because every rejection gets the generic attempt 2.

## 2. Checks applied to model answers

The schema reaches the model as `canonical_json(model_json_schema())` in the system message (`deepseek.py:303-314`). So `additionalProperties:false`, enums, `required`, `const` defaults, `minItems` and the `\S` and `^pass_` patterns are all visible to it. Model validators are not part of the JSON schema, so the model never sees them. Validation is strict JSON (`structured.py:108`): no type coercion.

Legend:
- **Stated**: the prompt says it plainly.
- **Schema**: it is visible only in the rendered schema.
- **No**: not stated anywhere.
- **Retry**:
  - Phase 6 uses ADR-056 fixed notes; a message with no note is terminal.
  - Phase 7 uses a generic `RECOVERY_INSTRUCTION` for any rejection. A changed verdict, or verdicts that cannot be read, is terminal.

### map_evidence: `evidence-mapper-v1`, with v2 for reference on this branch

A failure here does **not** end the run. The candidate becomes `FAILED_MAPPING` (silent evidence loss) and costs a second call.

| Check | Where | v1 prompt | v2 prompt (this branch) | Retry note |
|---|---|---|---|---|
| Fields and extras, `prompt_version` const | schema | Schema | Stated | schema note and paths |
| `dimension` enum (12) | schema | Schema | Schema | schema note. An unknown value makes the facts unreadable: no re-ask |
| At least one dimension | `build_mapping` | **No** ("omit rather than guessing" invites `[]`) | Stated | `MAP_NO_DIMENSION` |
| Each dimension at most once | `MapperProposal` validator | **No** | Stated | `MAP_DUPLICATE_DIMENSION` |
| Each dimension has a match, gap or conflict | `MapperDimensionResult` | **No** | Stated | `MAP_EMPTY_DIMENSION` |
| `passage_ids` has at least 1 item, each matching `^pass_` | schema | Schema | Stated | schema note |
| Cited passage IDs are in the passages block | `_mapped_statement` | Partly ("cite their passage ids") | Stated | `MAP_PASSAGE_REFERENCE` |
| RELATIONSHIPS and CONTROL_FLOW matching or conflicting statements carry a `relationship` | `build_mapping` | Partly | Stated | `MAP_DIRECTED_RELATIONSHIP` |
| Strings are non-blank | schema `\S` | Schema | Schema | schema note |
| Re-ask keeps the dimension set and per-dimension counts | `_keep_dimensions` | n/a | n/a | changed: `StepVerdictChanged`, which becomes `FAILED_MAPPING` |

Sizes:
- Request: about 4.2 KB of system text (v2 adds about 0.8 KB), plus the proposition (1.5-3 KB) and one abstract passage (typically 0.8-2.5 KB, up to about 10 KB). That is 7 to 12 KB, about 2k to 3.5k tokens.
- Output: about 0.3k to 1.5k tokens.

### verify_support: `support-verifier-v2` (reference)

A failure here **ends the run** (section 1, item 2).

| Check | Where | Prompt | Retry note |
|---|---|---|---|
| Fields, extras, state enum, `prompt_version` const | schema | Stated (state names and version) | schema note. A bad state makes the facts unreadable: terminal |
| `judgments` has at least 1 item | schema | Stated (judge every commitment) | schema note |
| Every `commitment_id` judged exactly once, no others | `validate_judgments` | Stated | `VERIFY_COMMITMENT_COVERAGE`. A foreign ID makes the facts unreadable: **terminal** |
| Judged at most once | validator | Stated | `VERIFY_DUPLICATE_JUDGMENT` (only if both states agree) |
| Cited passages were supplied | gate | Stated | `VERIFY_PASSAGE_REFERENCE` |
| SUPPORTED, PARTIALLY_SUPPORTED and CONTRADICTED cite at least 1 passage | gate | Stated | `VERIFY_PASSAGE_REQUIRED` |
| PARTIALLY_SUPPORTED sets both subset and remainder; other states set both to null | validator | Stated | `VERIFY_PARTIAL_FIELDS(_SCOPE)` |
| Re-ask keeps every state already judged | guard | Stated in the notes | changed: **terminal** |
| Aggregate `SupportVerification` validators | `aggregate_verification` | n/a: derived deterministically, so the model cannot trigger them | none |

Sizes:
- Request: about 3.7 KB of system text plus a 2-5 KB blinded input. That is 6 to 9 KB, about 2k to 3k tokens.
- Output: about 0.3k to 1.2k tokens.

### phase7_batch_prosecution and phase7_batch_defense: `p7-batch-*-v2`

Calls are made one per role per group of up to 8 targets (`max_targets=8`). Two rejected attempts raise "Observed role recovery exhausted" (`phase7_batches.py:172`), which ends the run.

| Check | Where | Prompt |
|---|---|---|
| Exactly one item per selected target, with no missing, duplicate or extra target | `validate_role_batch_response` | Stated (`_BATCH`) |
| Scope IDs repeated in every nested record; target in the packet | `_validate_scope` | Stated (`IDENTITY_RULES`) |
| `prompt_version` is `p7-prosecutor-v3` or `p7-defender-v3` | validate_*_case | Partly ("keep the per-target role prompt_version"), and the schema default shows it |
| `comparison_ids` are this target's classification IDs | `_validate_citations` | Stated |
| `source_ids`, `source_version_ids` and `passage_ids` belong to the **cited** comparisons | `_validate_citations` | **No** |
| Any source, version, passage or relation citation needs at least 1 `comparison_id` | `_validate_citations` | **No** |
| `graph_relation_ids` are authorized `relation.edge.edge_id` values of the cited comparisons, not `verified_edge_id` | `_validate_citations` | **No** (the judge prompt mentions relation edge IDs) |
| Citation IDs unique within each list | `_validate_citations` | **No** |
| `argument_id` and `defense_id` values unique | case validators | **No** |
| DIRECT_CHALLENGE cites at most 1 comparison | `validate_prosecution_case` | Partly ("never stitch separate sources") |
| `input_need_ids` and `research_gap_ids` match the typed lists in order, with unique IDs | `validate_proposed_needs` | Stated |
| An input need names `missing_input_fields` or `unresolved_structure` | validator | **No** |
| A Gate D gap has `missing_prior_art_reference` | validator (a schema error) | **No** |
| Gate D external-fact-basis rules | `needs.py:151-237` | **No**. A failure is converted to an input need, not rejected |
| Gap `linked_comparison_ids` belong to this target; `linked_argument_ids` are this case's arguments | needs | Stated |

Retry: attempt 2 appends only "The previous response failed strict validation". It names no rule, carries no rejected block, and the verdict guard applies (ADR-056).

Sizes: see section 1, items 3 and 4.

### phase7_rebuttal (`p7-rebuttal-v3`) and phase7_judge (`p7-judge-rubric-v3`)

- **Rebuttal**:
  - Stated: scope, citations and needs, as for the batch roles.
  - Not stated: `dispute_ids` and `argument_ids` must be non-empty, unique, and only the validated dispute's and arguments' IDs ("Rebuttal links differ from validated dispute arguments").
- **Judge**:
  - Stated: the three challenge groups, the `phase6_basis_ids` membership rule, and the counterfactual's `nearest_comparison_id`.
  - Not stated: the Gate C/D candidate-consistency rules in `judge.py:331+`.
- Both use the generic 2-attempt `Phase7ModelAdapter._run`. When it is exhausted, `Phase7ModelOutputError` ends the run.

## 3. Real data compared with the fixture

| Case | What happens | Risk |
|---|---|---|
| Empty or missing abstract | `METADATA_ONLY`, no passage, not eligible (`select_candidate_sources`). No map call is made. map_evidence never receives zero passages | none, but an all-metadata set gives zero comparisons and a thin Phase 7 |
| Crossref results | `CrossrefWork` parses no abstract, so a Crossref result is always `METADATA_ONLY`. JATS/HTML markup therefore never reaches a prompt | none |
| Duplicates across OpenAlex and Crossref | Fused by DOI. The Crossref copy adds no passage | none |
| Missing DOI | Provider-local ID; the source is not fused. The Crossref copy stays metadata-only | none |
| Non-English, ligatures, special characters | No exact-quote rule in Phase 6 or 7. Passages are NFC-normalized and hashed (`hashing.normalize_text`). Integrity is checked against our own stored text | none |
| Very long abstract | One passage. The request grows linearly, still well under limits. No length cap | low |
| OpenAlex inverted index with markup tokens | Joined as plain text, harmless | low |
| Unrelated result set | With v1 the mapper may return `dimensions: []`. That costs 1 re-ask, then either a mapping with only `missing` entries (no matching passage, so `FAILED_PASSAGE_SELECTION`, no verify call) or `FAILED_MAPPING`. v2 asks for gaps first time | v1: extra calls (item 1) |
| Zero relevant results for a unit | Its target still takes other units' abstract sources (up to 3) | more calls, not a failure |
| Multiple versions per source | Up to 3 versions per source, but only versions that have passages. Metadata-only gives about 1 | low |
| Abstract passage context | No attestation, so `decisive=false`: never DIRECT. Context precheck can turn SUPPORTED into INSUFFICIENT_CONTEXT | quality, not a failure |

## 4. Fix made on this branch

`evidence-mapper-v2` is a reference-profile-only mapper prompt, built the same way as `support-verifier-v2`:
- `MAPPER_REFERENCE_INSTRUCTION` is v1 plus output rules that state the 4 unstated enforced rules and resolve the "omit everything" contradiction.
- `MapperProposalV2` sets the `prompt_version` const.
- `EvidenceMapperV2(prompt_version=…)` records v2 in `mapper_prompt_version` and in the `mapping_id` hash.
- The new version is passed through `EvidenceVerificationPipeline`, `verify_evidence_against_mcus` and `Phase6EvidenceComponents`, and `web/assessment.py` selects it on the reference profile only.

The legacy v1 request bytes and records are unchanged (tested).

Tests: `tests/unit/evidence/mapping/test_mapper_reference_prompt.py` (7 tests, red first, then green) and an assertion added to `test_reference_composition.py`.

`tests/fixtures/reference_alpha_transport.py` changes by 3 lines: the map reply's `prompt_version` is set to v2, mirroring the existing verifier-v2 line. No recorded hash or recording changes. **`test_reference_batch_alpha.py` was not run, as instructed. Run it before merging.**

## 5. Left unfixed, with reasons

- **Phase 7 batch, rebuttal and judge unstated rules.** The citation-consistency, ID-uniqueness and need-validator rules listed above are left unfixed. `p7-batch-*-v2` instruction bytes are bound by `prompt_hash` in persisted closures (`phase7_batch_store.py:131`) and the approved recovery hashes (`adjudication/execution.py:56`, `:118`). A fix needs a new versioned Phase 7 request protocol, which ADR-056 also notes. The generic attempt 2 would also benefit from fixed per-message notes.
- **verify_support failures ending the run.** Catching them changes the behaviour of a shared code path. That is a design decision, not a prompt fix.
- **Phase 6 call volume.** This is a policy and budget question (`max_sources_per_mcu`, the cap).
- **Context limit and output budget.** These need the provider's published limits or a measured call, which is outside the rules of this audit.
