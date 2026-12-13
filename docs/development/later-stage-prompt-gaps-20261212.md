# Later-stage prompt gaps (2026-12-12)

An audit found rules that the native validators enforce but the prompts never state.

## Stated on branch `claude/later-stage-prompts`

- Phase 7 roles and judge: `p7-prosecutor-v3`, `p7-defender-v3`, `p7-rebuttal-v3`,
  `p7-judge-rubric-v3`, `p7-batch-prosecution-v2`, `p7-batch-defense-v2`
  (`adjudication/prompts.py` `IDENTITY_RULES` plus the judge rules).
- Phase 3 search reviser: `search-reviser-v2` (`research/prompts.py` `REVISER`).
  It must return the complete plan, and filters must exactly equal CIR constraint strings.

## Deferred: version bump would break pinned recordings or goldens

- Verifier (`support-verifier-v1`). The prompt does not state that each commitment_id
  gets exactly one judgment, that evidential states cite at least one passage, or the
  PARTIALLY_SUPPORTED subset/remainder pairing. `verifier_prompt_version` shows up verbatim
  in the SHA-pinned, independently reviewed `tests/golden/phase8/*.json` and
  `regeneration-manifest.json`, and the `VerifierProposal` schema pins the literal.
  The bump therefore needs a reviewed golden regeneration.
- Family applicability (`family-applicability-v1`). The prompt does not state that
  exclusion_reason is set iff NOT_APPLICABLE, or that every MCU and family pair appears
  exactly once. Real recorded responses in `tests/fixtures/alpha_magnet_recording.json`
  echo the v1 literal (provenance: "no response repair").
- Search strategist (`search-strategist-v1`). The prompt does not say that filters must
  exactly equal CIR constraint strings. The blocker is the same recording. The unversioned
  DeepSeek planner supplement (`providers/deepseek.py`) says "come from explicit CIR
  constraints" but not "exactly". Changing it without a version would break the
  versioning rule.

## Needs design (proposals)

1. Critic `BLOCKED` status (`research/critique.py`, `research/models.py`). The critic
   may return BLOCKED, but no prompt defines when. `review_and_revise` treats it as
   terminal. Proposal: define BLOCKED in the spec (for example, the plan cannot be
   corrected from the supplied CIR/MCUs) before the critic prompt states it.
2. Rebuttal `role` and `argument_ids` (`application/phase7_model_adapter.py`). The
   audit found that the rebuttal `role` and the valid `argument_ids` are not visible
   to the model as explicit context; the context carries `selected_disputes` and
   `other_case`. Proposal: add an explicit `rebuttal_role` context
   block and state the rule in a new rebuttal version.
3. `align_mcus` pairs (`mcu/alignment.py`). The alignment validator constrains which
   left/right MCU pairs are valid, but the context does not list the candidate pairs.
   Proposal: supply a deterministic `candidate_pairs` block (as reference-plan v3 did
   for `source_candidate_ref_ids`) and bump `alignment-v1`.

   Resolved on branch `claude/alignment-v2` after live run 6 (2026-12-13) failed with
   `invalid semantic alignment references`: the model also mapped
   (mcu_only_indoors, mcu_only_indoors), which was already EQUIVALENT deterministically.
   `alignment-v2` adds an `unresolved_pairs` block that lists exactly the UNRESOLVED
   pairs asked about, and the instruction says to return mappings only for listed pairs.
   The strict reference check is unchanged. Regression fixture: `tests/fixtures/live_smoke_06`.
   Open: in that run, decomposition B fills `mechanism` with the predicate and A leaves
   it null, so the material-scope rule keeps the four mapped pairs UNRESOLVED.
