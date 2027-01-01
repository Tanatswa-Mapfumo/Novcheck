# ADR-156: Keep a Crossref record's abstract

- Status: **Proposed**. Built at 0 paid calls. NOT approved: it adds text a verdict can rest on, so it gets both independent reviews and needs the owner's own approval.
- Branch: `claude/v12-search-openalex-first`, after ADR-155.
- Selector: the run setting `crossref_abstracts`, set only by the live-smoke kit's `--crossref-abstracts` and named in the approval record. Off by default; without it every byte is unchanged.
- Date: 29 December 2026.

## Context

Crossref sends an abstract with a record when the publisher deposited one: about half of current journal articles in October 2024, fewer for older works. Our adapter drops it, so no Crossref work can be compared. With ADR-155 Crossref is the fallback where OpenAlex returned nothing, and a fallback without text helps no verdict.

## Decision

1. The adapter keeps the abstract as `abstract` in the record's metadata, the field Phase 5 already reads, and names its origin `crossref-jats-text-v1`.
2. The markup is removed and every word kept (`providers/crossref_abstract.py`):
   - Marks inside a word leave no gap (CO2, pH); any other tag is a space. Names are read without regard to case. A bare "<" in the text stays. Comments and control characters go.
   - A formula with a MathML copy is read from that copy. One with LaTeX only keeps its LaTeX, and so does a formula block with more LaTeX formulas than MathML ones.
   - Digits that stood apart are not joined into another number: a fraction reads 1/2, a lowered number after a digit 10_2, a root sqrt(x), and any other two digits from neighbouring elements get a space.
   - Whatever is raised keeps a mark: r^2, 10^-3, Cl^-. It stands in brackets when it is more than one number, letter or sign, or when a letter or digit follows at once: e^(-kt), x^(n+1), Ca^(2+), x^(2)y, ^(14)C. So x^n+1 is never x^(n+1).
   - What is lowered reads on, unless something raised (or a "^" in the text) stands right beside it or inside it; signs raised by nature and fractions, below, do not count. Then it gets "_", with brackets by the same kind of rule:

     | Deposited | Reads |
     |---|---|
     | `CO<sub>2</sub>, H<sub>2</sub>O` | CO2, H2O |
     | `SO<sub>4</sub><sup>2-</sup>` | SO_4^(2-) |
     | `x<sub>n<sup>2</sup></sub>` | x_(n^2) |
     | `x<sup>2</sup><sub>i</sub>, y<sub>i</sub><sup>2</sup>` | x^2_i, y_i^2 |
     | `x<sub>n+1</sub><sup>2</sup>` | x_(n+1)^2 |
   - Without a mark stay only: an ordinal that fits its number (1st, 2nd, 11th) or follows a letter that stands alone (nth); signs that are raised by nature (°, ′, ™); a citation that is a link (`xref`, one raised part, with only signs beside it, and not a charge or a negative power), which gets a space (heat 3); a raised number over a lowered one, which is a fraction (2 1/2; 10^6/2 is none); and the limits of a sum and accents in MathML.
   - A heading that says only "Abstract" or "Summary" is left out.
   - Markup that was sent escaped a second time is removed too, if it is one of the known tags and one is closed.
   - At most the first 50,000 characters are read; the time is bounded with them (about a second at worst, on hostile input).
3. An abstract of fewer than 8 words counts as a placeholder and is not kept. In Chinese, Japanese and Thai, which use no spaces, two characters count as a word.
4. An abstract that is missing or not text costs nothing else on the page. It is read beside the wire model, so no identifier changes.

## Interplay

| With | Effect |
|---|---|
| ADR-154 (copy with text) | When both copies of a work have text, the other provider's is read, not Crossref's, so a publisher's notice cannot replace a real abstract. This holds for copies found for the same part. For copies found for different parts, Phase 5 joins by record order and either text can be read. |
| ADR-154 off | The Crossref copy now often has text itself, so fewer works lose theirs. |
| ADR-150 (follow-up round) | It searches OpenAlex only. It shows the model Crossref works with text, and no longer gives their slots away. |

## Risks

- Text that is not an abstract (a publisher's notice longer than 8 words) would be read as one. The comparison step must still find the feature in it.
- A citation without a link cannot be told from a power, so it is marked (heat^3), and so is one whose link is not an `xref`. "2 to the power nd" reads 2nd. A raised part whose paragraph ends before its tag is closed gets its mark, but its end is unknown. Tables and matrices in MathML read as a row of terms.
- Text a publisher struck through is kept as if it still stood.
- In a document escaped twice, the publisher's own words in angle brackets are lost if they equal a tag name and another tag is closed.
- A number of which one digit is set in bold is broken up (0.0<b>5</b> reads 0.0 5). Entities are decoded twice, so the rare text "&amp;copy" inside an address reads ©.
- Not yet seen on live records. The Mac's free lookup is owed before this is used in a run.

## Review

Cloud review, round 1 (at 50dbddc): NOT CONFORMING, two material findings, both fixed: a formula given only in LaTeX vanished, and joined digits could make a number the abstract does not contain. Eight minors, fixed or stated above.

Round 2 (at 4d1c83c): numbers from neighbouring elements were still joined outside powers and fractions (a mixed number, a sum's limits, a citation after a digit). Fixed by one rule wherever two pieces meet. Minors fixed: a dash as a minus sign, MathML escaped twice, a formula held only in an annotation, an unclosed LaTeX tag.

Round 3 (at 1937376): the joined numbers are closed. One new material fault from the fix, corrected: 10<sup>6</sup>/mL had lost its power sign. Minor fixed: brackets that MathML draws by itself.

The Mac's review (at c15c644e): CONFORMING WITH FINDINGS. One to fix before use, fixed: a raised part after a letter lost its mark, so e<sup>-kt</sup> read as "e-kt". The rule above replaces the one for digits. Minor fixed: the lookup script follows a redirect only on the same host, and sends nothing more to a provider that answers 429.

Cloud review of that fix (at 72464857): NOT CONFORMING, three material findings, all fixed: MathML with an empty base lost its mark (isotopes, ions), an empty raised part joined two numbers, and a power inside a link was taken for a citation. Minors fixed: crossed tags, invisible signs, a space inside the raised part, ordinals after an index, improper fractions, two crashes of the lookup script. Second round (at 8d539741): CONFORMING WITH FINDINGS, minors only, fixed: isotopes escaped twice, time on hostile input, blank raised parts that only looked filled, MathML never closed, charges inside a link.

## Tests

- `tests/unit/providers/test_crossref_abstracts.py`: markup cases, each record its own abstract, a bad one, off by default and unchanged.
- `tests/integration/test_crossref_abstracts_reach_comparison.py`: a Crossref-only work becomes comparable text in Phase 5 with the setting, and stays metadata only without it.
- `tests/unit/web/test_kit_crossref_abstracts.py`: flag, record, bounds.
