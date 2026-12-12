# ADR-051: Reader report and evidence appendix

- Status: Accepted by the user on 12 December 2026 (decision card "Approve, templates first"), after the design doc https://claude.ai/artifact/M1Cu9JpGhjD1ftNNp82tiz.
- Date: 12 December 2026
- Scope: Phase 8 export only. No scientific, verdict, evidence, citation-authority, report-identity or hosting change.

## Context

The recorded reference run of 12 December (e2e-02) produced report.md of 8.9 MB,
report.json of 48 MB and report.yaml of 47 MB for a 133-character idea. The
product brief targets a two-page report plus an evidence appendix, each download
under 1 MB, for the person who submitted the idea.

Measured causes:

- 53% of report.md (4.7 MB) is two research-state records, the research plan
  (about 89 KB) and the research result (about 163 KB), copied about 18 times
  each. `reporting/uncertainty.py` records them as uncertainty reasons
  (`f"{field}: {basis_json(value)}"`); `derive_language_envelopes` then attaches
  every reason to every target as a required limitation, so each wording record
  and validation recommendation carries them.
- The deterministic fallback answers each question by quoting upstream records,
  with internal identifiers and codes and no plain-language sentences.

The master spec (section 38 and Phase 8 deliverables) already allows an
"optional compact summary" beside the nine-question report.

## Decision

Add an opt-in rendition, `p8-render-reader-v1` (`reporting/reader.py`), that
writes two extra files from the repository-authoritative compiled report:

1. `summary.md`, the reader report: the overall answer, a part-by-part table,
   then the spec's nine questions in order in short form, what can be said and
   what to avoid, and what was not checked.
2. `evidence.md`, the evidence appendix: every target finding, cited source,
   coverage cell, value projection, wording record, validation recommendation,
   uncertainty item and limitation, each limitation numbered once.

Rules:

- Sentences come from fixed phrase tables keyed by recorded codes (verdict,
  permission class, limitation code, coverage state, access state, value
  maturity, evidence family). No model call is made.
- A part's wording is chosen by its recorded permission class, so it cannot
  exceed the Phase 7 ceiling. A mixed overall verdict is never flattened;
  `UNASSESSABLE` is never presented as low or high novelty; an absence of cited
  work is never presented as an absence of prior art.
- Every summary line carries a reference such as [E2] or [R3] that resolves to an
  appendix entry. `validate_reader_renditions` re-renders and requires identical
  bytes and resolvable references before export.
- Recorded text is rendered inert (no links, images, HTML or headings from data).
- A recorded string longer than 2,000 characters is named in the appendix by its
  field, size and SHA-256 prefix; its full text stays in report.json.
- An unknown limitation code is shown verbatim and counted, never hidden. A unit
  test keeps the phrase tables complete against the adjudication code.

Only the private-alpha reference profile in `web/assessment.py` writes the two
files, after `export_compiled_report`. The job store and macOS supervisor accept
them as optional extras (`summary.md`, `evidence.md`); `md`, `json` and `yaml`
remain mandatory. The browser lists the short report first.

## Compatibility

report.md, report.json and report.yaml, their renderer (`p8-render-v1`), digests
and report identities are unchanged. Fallback v1 and v2 are unchanged. No schema
or stored artifact changes. Other profiles export exactly as before.

## Measured effect

On the e2e-02 report: summary.md 4.5 KB (about 730 words), evidence.md 59 KB,
against report.md 8.9 MB.

## Not decided here

Removing the copied research records from the report IR itself. The records
enter through `derive_language_envelopes` inside the Phase 8 input bundle, so the
change needs a new bundle version beside `p8-bundle-v3` and its own review. It
would shrink report.json and the report stage's memory and time, not just the
reader files.

## Verification

- `tests/unit/reporting/test_reader.py`: determinism and reference resolution,
  question order, per-part verdicts without internal ids, mixed-verdict wording,
  permission ceiling, abstention and absence wording, long-record naming, inert
  text, tamper rejection, unknown codes, phrase-table completeness, size budget.
- `tests/unit/web/test_jobs.py`, `tests/unit/web/test_macos_live_worker.py`:
  extras accepted beside the required formats; unknown kinds and missing required
  formats rejected.
- `tests/integration/test_reference_batch_alpha.py`: the recorded reference run
  returns the two extra files, re-validates them and checks their sizes.
- Ruff and strict Pyright on changed files.
