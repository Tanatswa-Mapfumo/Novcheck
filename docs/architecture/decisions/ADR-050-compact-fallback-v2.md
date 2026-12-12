# ADR-050: Compact deterministic fallback policy v2

- Status: Accepted by the user on 12 December 2026 (decision card "Yes, build it with a review"); independent review recorded in the private-alpha status.
- Date: 12 December 2026
- Scope: Phase 8 deterministic fallback for the explicit `p8-bundle-v3` reference batch profile only. No scientific, verdict, evidence, citation-authority or hosting change.

## Context

The offline recorded reference workflow (T9) never completed its report stage.
Retry04 timed out after 1800 s with the compilation header committed and the
operation never returning. A read-only measurement of the retained accepted v3
report (`native-report-profile-20261202-01`) found:

- The canonical report document was 1,230,625,914 bytes for a 343-word input.
- 1.12 GB of that was the `proposition` field of `ClaimBasisLink`. Fallback v1
  sets every link's proposition to the full block text, so a block of about
  252 KB with about 90 authority references produced about 22 MB of links. This
  repeated for three targets and questions 3, 4, 8 and 9. The IR, citation
  registry and stored document then carry each link again.
- Within one question, identical quoted records were emitted as separate blocks.
  For example, the 234 KB "Actual coverage state" record was quoted once per
  remaining coverage obligation.

Rendering the nine v1 sections takes about 10 s. Every reload, acceptance,
validation and export then decodes and model-validates the 1.2 GB document
several times. On the 8 GB development Mac this pages heavily, so no complete
run fits its deadline. Optimising individual passes cannot fix it, because a
single pass exceeds the available memory.

## Decision

Add a new, explicitly persisted deterministic policy, `p8-fallback-v2`. It is
selected only through the compilation configuration's
`deterministic_versions` registry, as the batch registry with `p8-fallback-v1`
replaced by `p8-fallback-v2`. `fallback_policy_version(configuration)` reads it,
and `bundle_policy_version` maps that registry to `p8-bundle-v3`. Any other
combination is rejected: v2 with bundles v1 or v2, both fallbacks together, or
an unknown or missing fallback. A policy is never inferred from content.
`ReportCompilationRequest.fallback_version` defaults to v1 and accepts v2 only
with `p8-bundle-v3`. Only the private-alpha reference profile in
`web/assessment.py` selects v2.

V2 performs the same v1 transformation, with exactly two changes:

1. **Compact basis propositions.** Each `ClaimBasisLink.proposition` is a fixed
   sentence naming the exact claim ID and its visible block-text canonical
   digest. The claim's `normalized_assertion`, the block text, spans, digests,
   authority references, uses, citation candidates and target scopes are
   unchanged. No validator compares a proposition with the text, so meaning is
   carried by the claim and block, and the digest binds the link to them.
2. **Exact-duplicate coalescing within one question.** Two blocks are emitted
   once, at the first v1 position, when their visible text, claim category, claim
   use and heading flag are all identical and either:
   - their authority references are also identical, so nothing about basis or
     placement is lost; or
   - both are self-contained mandatory-unit records from the remaining-obligation
     transformation. The measured case is the "Actual coverage state" record that
     v1 quoted once per remaining coverage obligation.

   Only mandatory-unit merges combine authority references and obligation links,
   in first-seen order. Other repeated text is not merged, for example a passage
   cited under two different comparisons, or identical defense points from
   different cases. Every distinct v1 block text stays visible verbatim, in v1
   relative order. Every obligation keeps a visible tagged home block with exactly
   the same record text as in v1. Blocks are never merged across questions, so
   each question remains independently renderable and re-checkable.

The fallback transformation hash includes the version string. The
`FallbackRecord.method_version` field and the stored artifact method version
carry the selected version, and native reload requires both to equal the
compilation's registry. Validation re-renders with the persisted version, so
neither version can validate as the other.

## Compatibility

`p8-fallback-v1` is unchanged byte-for-byte: same code path, propositions,
block order, identifiers and hashes. Existing v1 and v2-bundle compilations,
golden artifacts and stored reports keep their exact identities and reload as
before. Earlier `p8-bundle-v3` reports produced with v1 also keep v1, because
their persisted registry names v1. No schema migration is needed. The
`FallbackRecord.method_version` literal widens additively, and old records
serialize identically.

## Verification and limits

Required checks:

- RED/GREEN tests in `tests/unit/reporting/test_fallback_v2.py`:
  - registry exclusivity
  - request validation
  - every v1 visible text and every (claim text, authority, use) basis pair survives
  - no cross-version validation
  - a forged proposition is rejected
  - v1 and v2 compilation, acceptance, read-only reload and export, with v2 smaller
- the reference composition assertion
- complete affected reporting and report-store owners
- Ruff and strict Pyright
- an independent review
- one complete offline recorded reference run

None of these establishes formal T8/T9 acceptance, paid readiness or phase
acceptance. Merged blocks can carry more authority references than each v1
duplicate did individually. This is the exact union of the references the
duplicates already had, and it is reported as a limitation rather than as new
support. Merging applies only to self-contained mandatory-unit records.

`fallback_version` is a required keyword argument on every internal render,
coverage and content-validation function, so no caller can silently fall back
to v1. The independent review findings and their resolution are recorded in
`docs/development/private-alpha-status.yaml`.
