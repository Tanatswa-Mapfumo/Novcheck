# ADR-156: Keep a Crossref record's abstract

- Status: **Proposed**. Built at 0 paid calls. NOT approved: it adds text a verdict can rest on, so it gets both independent reviews and needs the owner's own approval.
- Branch: `claude/v12-search-openalex-first`, after ADR-155.
- Selector: the run setting `crossref_abstracts`, set only by the live-smoke kit's `--crossref-abstracts` and named in the approval record. Off by default; without it every byte is unchanged.
- Date: 29 December 2026.

## Context

Crossref sends an abstract with a record when the publisher deposited one: about half of current journal articles in October 2024, fewer for older works. Our adapter drops it, so no Crossref work can be compared. With ADR-155 Crossref is the fallback where OpenAlex returned nothing, and a fallback without text helps no verdict.

## Decision

1. The adapter keeps the abstract as `abstract` in the record's metadata, the field Phase 5 already reads, and names its origin `crossref-jats-text-v1`.
2. The markup is removed and every word kept: marks inside a word leave no gap (CO2), other tags become a space. The heading "Abstract" and the LaTeX copy of a formula are left out. Markup that was sent escaped a second time is removed too, if it is a plain, closed tag.
3. An abstract of fewer than 8 words counts as a placeholder and is not kept.
4. An abstract that is missing or not text costs nothing else on the page. It is read beside the wire model, so no identifier changes.

## Interplay

| With | Effect |
|---|---|
| ADR-154 (copy with text) | When both copies of a work have text, provider order decides, as that ADR states: the Crossref copy is read. That is the publisher's own text; OpenAlex's is rebuilt from an index. |
| ADR-154 off | The Crossref copy now often has text itself, so fewer works lose theirs. |
| ADR-150 (follow-up round) | It searches OpenAlex only. It shows the model Crossref works with text, and no longer gives their slots away. |

## Risks

- Text that is not an abstract (a publisher's notice longer than 8 words) would be read as one. The comparison step must still find the feature in it.
- A formula loses its structure when its tags go; a fraction can read as two numbers.
- Not yet seen on live records. The Mac's free lookup is owed before this is used in a run.

## Tests

- `tests/unit/providers/test_crossref_abstracts.py`: markup cases, each record its own abstract, a bad one, off by default and unchanged.
- `tests/integration/test_crossref_abstracts_reach_comparison.py`: a Crossref-only work becomes comparable text in Phase 5 with the setting, and stays metadata only without it.
- `tests/unit/web/test_kit_crossref_abstracts.py`: flag, record, bounds.
