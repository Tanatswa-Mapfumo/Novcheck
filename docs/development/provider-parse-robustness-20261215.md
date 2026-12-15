# Provider parse robustness (2026-12-15)

Status: built on branch `claude/openalex-parse-fixes`, not merged. The owner decision is
still pending. Cause: `.novelty-harness/alpha-evidence/20261215/search-experiment/diag/PARSE_FAILURE-diagnosis.md`
(6 of 85 experiment-H OpenAlex pages lost; 10 works per page).

## ADR note: OpenAlex abstract-index fix

**Context.** Two problems each threw away a whole OpenAlex page because of one field in one work:

1. `HTTPRuntime.redact` replaces the value of any key whose name is in `SENSITIVE`
   (`token`, `authorization`, `email`, ...) with `"[REDACTED]"`. In
   `abstract_inverted_index` the keys are abstract words. So redaction turned a position
   list into a string, and the strict wire model rejected the whole page.
2. `_decode_abstract_index` required the positions to be exactly `0..N-1`. Real OpenAlex
   indexes skip positions (W3185616298, W2908536026, W2990403733), and the adapter turned
   that into `PARSE_FAILURE` for the page.

**Decision.**

- *Redaction exemption (`providers/http.py`).* `parse_json` has a new keyword,
  `openalex_abstract_positions`. It defaults to `False`, and the default path is still
  exactly `self.redact(data)`. Only OpenAlex adapters pass `True`
  (`HTTPSearchAdapter.openalex_abstract_positions`, which is set on `OpenAlexProvider`, and the
  three calls in `openalex_semantic.py`). When the flag is on, there is exactly one
  exemption: an entry `word -> value` inside `abstract_inverted_index` keeps its value
  when the value is a list of non-negative non-bool ints (an empty list counts).
  Positions cannot carry a secret. The exemption applies only at the top-level object (a
  single-work response) and at `results[*]`. All other cases go through the unchanged
  `redact()` entry by entry: other keys, nested or misplaced indexes, strings, mixed
  lists, negative numbers, floats, bools and nested lists. The rule that drops a key
  containing a configured secret, and the replacement of secret substrings, apply as before.
- *Tolerant decoding (`providers/openalex.py`).* The wire field is now `JsonValue`, and
  each work is validated separately.
  - Gapped indexes are decoded in sorted-position order. A visible marker ` … `
    (U+2026) is inserted wherever position p+1 is missing between two present positions.
    A leading marker is added when the first position is above 0. A trailing gap cannot
    be known. Words that were apart are therefore never joined into a phrase that Phase 6
    could quote as exact. Gapped decodes get `abstract_projection =
    "openalex-inverted-index-gapped-v1"`. Pages with no gaps keep
    `"openalex-inverted-index-v1"` and the same text as before. Only the positions present
    are stored, so a huge position does not allocate the gap. The work's metadata gets
    `abstract_index_note`, for example `"abstract positions gapped: 201 tokens, max position 202"`.
    The batch/page limitations get `"OpenAlex W…: <note>; gaps marked with …"`.
  - A malformed index keeps the work, without an abstract: `abstract_available=False` and
    no `abstract`, `abstract_inverted_index` or `abstract_projection`. Its note is
    `"abstract index malformed (<fixed reason>); abstract dropped"`. Malformed means any of:
    - not an object
    - a blank word
    - positions that are not a list, or an empty list
    - a non-int, bool or negative position
    - a duplicate position

    The reason is a fixed phrase, and no index content is echoed.
- *Note reaches the source (`evidence/pipeline.py` `_resolve_content`).* The best
  candidate's `abstract_index_note`, gapped or malformed, is appended to the resolved
  content's limitations on every branch (full text, abstract-only, blocked, metadata-only)
  as `"Provider abstract (openalex): <note>"`. The source normalizer copies these into
  `SourceRecord.limitations` and the run limitations, so Phase 6/7 see them as a
  limitation of that source. If no content resolver is configured, nothing is resolved and
  the abstract is not used, so no note is added.
- *Redaction interaction.* A word key that is dropped because it contains a configured
  secret now leaves a gap, and the marker shows it. That is accepted.

**Consequences.** Live runs now keep these works. What a run retrieves changes only for
pages that used to fail. Pages that already parsed produce the same metadata, because the
new keys appear only on gapped or malformed works. The old test
`test_malformed_index_is_an_explicit_provider_parse_failure` was replaced by the
drop-the-abstract behaviour. Its gap cases (`[1]`, `[10**12]`) now decode to `"… word"`. In a gapped
abstract, words that were apart in the source are separated by the marker. The phrasing
between markers is contiguous in the source. The projection label and the source
limitation both record the gap.

**Tests.** `tests/unit/providers/test_openalex_parse_robustness.py` checks two things on
W3185616298: a quote spanning the gap does not match the joined words, and a gap-free quote
still matches exactly once. `tests/integration/test_openalex_abstract_notes_pipeline.py`
goes end to end, from metadata to the Phase 5 source limitations and the abstract passage.
Both use trimmed public
fixtures in `tests/fixtures/openalex_parse/`. Each fixture has the affected work and one
normal work, and the cursors were nulled.

## Other weak paths (checked, not fixed)

### A. Body fields whose keys are free text, where key-name redaction could hit

- None of the other providers validates a dict field whose keys are free text. These
  dicts have provider-controlled keys, so the risk is low:
  - `semantic_scholar.py:74` `Paper.externalIds: dict[str, JsonValue]`. Keys are ID
    types. If S2 ever added a key named like `token`, its value would become `"[REDACTED]"`.
    That is harmless, because the dict is `JsonValue`.
  - `semantic_scholar.py:79` `Paper.embedding: dict[str, JsonValue]`.
  - `github.py:63` `Repository.license: dict[str, JsonValue]`.
- The generic risk remains for every provider. `http.py:173` `redact()` drops any key that
  contains a configured secret (mailto or bearer). It also rewrites any string value that
  contains that secret. A wire-validated string that equals or contains the user's mailto
  becomes `"[REDACTED]"`. A record keyed by it disappears silently, with no note.

### B. One bad record fails the whole page

Every list is validated as a unit by `validate_wire` (`_base.py:25-42`). One bad record
raises `PARSE_FAILURE` for the page:

- Crossref
  - `crossref.py:48-49` `DateParts.parts: list[list[int]]`. Crossref really does emit
    `"date-parts": [[null]]`, which fails the page. Validated at `crossref.py:102`.
    Highest risk.
  - `crossref.py:52-62` `CrossrefWork`: strict `title`, `container-title` and `score`
    fields.
  - `crossref_pagination.py:21-24` `RichWork.issued/created/deposited/indexed` use the
    same `DateParts`. `issued: [[null]]` is common. Validated at `crossref_pagination.py:62`.
- Semantic Scholar
  - `semantic_scholar.py:70-80` `Paper`: `paperId` pattern, strict `year`, `authors`.
  - Validated at `semantic_scholar.py:167`, `:254`, `:402` and `:405`, where one bad
    edge fails the page. Also `:287` (seed).
- GitHub
  - `github.py:53-64` `Repository`: `id > 0`, non-blank `full_name` and `html_url`.
    Validated at `github.py:102`.
  - `github_expansion.py:27-41` `Owner/RichRepository`. Validated at `:103` and `:216`.
- OpenAlex (outside the abstract)
  - `openalex.py:42-51` `Work`: non-blank `id`, `FiniteFloat` `relevance_score`, strict
    `publication_year`.
  - `openalex_semantic.py:25-28` `ExpansionWork.id` pattern and `referenced_works` /
    `related_works`.
  - Validated at `openalex.py:119` and `openalex_semantic.py:66`.
  - The guard "Hydrated work is outside the requested set" also fails the page by
    design.
