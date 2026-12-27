# ADR-115: The reader report lists what was treated as background

- Status: **Proposed**. Approved for building and, after the cloud review and the Mac's fresh review, merging by the owner's card of 27 Dec 2026, 21:48:30 UTC, which chose "Yes, and show them in the report" on "Treat sentences the checker reads as background as context, not parts?". The option read: "A problem, claim, limit or figure is kept as context and not searched. The report lists each one, so a working step misread as background shows up. One more build and review, nothing paid."
- Branch: `claude/v10-background-list-main`, one commit on main 99c618b (ADR-114 merged as one squashed commit). It needs ADR-114's `part-scope-v1.json`.
- Date: 27 December 2026.

## Context

ADR-114 sets aside a decomposition candidate that only restates the idea's framing (its problem, a claim about why it matters, a claimed advantage, a figure or evidence the person gave, a limit, the setting, who it is for, or an open question the input states). The candidate is kept as context and is not searched. ADR-114 names the remaining risk: a sentence whose every word is background can be set aside even if the person meant it as a working step. Tanatswa accepted that risk only together with a list in the report, so that such a misreading is visible to the person reading it.

## Decision

1. **Where.** The reader report (`summary.md`) gets a section "Treated as background, not searched" after the part-by-part table and any direct-match note, before the questions. `evidence.md`, `report.md/json/yaml`, every verdict, gate, score, request and the frozen store are unchanged.
2. **What.** One sentence says these candidates only restated the idea's background, were kept as context and not searched, and that if one is something the idea does, the person should describe what it does and how, as a working step, and check the idea again. Then one line per set-aside candidate: which reading named it (A or B) and its 1-based position in the answer that named it (an earlier answer the reader does not see, so it serves as a label), what it restates (a reader word for each matched CIR framing path) and, in quotes, the run's own grounded idea-record text at each matched path (passed through the report's inert-text escaping). When both readings set aside the same text, one line names both. A path that does not resolve keeps its line without text.
3. **Source.** Only the job's own `part-scope-v1.json` (rows whose outcome is `set_aside_as_background`) and the run's `canonical_idea.json`. Nothing the model wrote is shown: the texts come from the idea record's framing fields, which ADR-114 matched as grounded.
4. **Absent, none, unreadable.** A run made without the part-scope check (no `part-scope-v1.json` and no `part_scope` entry in `finish-check-v1.json`: every older run, and any run on `decomposition_scope` "original") gets no section, and no report byte changes. A part-scope run that set nothing aside shows "- none". A record or idea file that cannot be read, a file that is a link, a malformed row, a row with an unknown or missing outcome, a missing record although `finish-check-v1.json` counts set-asides, or a record whose set-asides per reading differ from those counts, shows "- The record of these candidates could not be read." Loading never raises, so neither the live job nor the report step fails on it.
5. **Both report paths.** The live path (`web/assessment.py`) and the zero-call report step (`scripts/job_continuation.py`, including `--report-from-live-smoke`) read the job folder's record, so the report of a run frozen with `--stop-after-freeze` can be written or redone at no cost with the list. The deterministic re-render check covers it (`validate_reader_renditions` takes the same notice).

## Consequences

- The reader sees each background set-aside and how to turn one into a part. The renderer version string is unchanged, as with the direct-match note: without a notice the bytes are identical.
- Run 16's saved decomposition answers (0 calls, with the named candidates set aside) would list 20 candidates (A 14, B 6) as 17 distinct texts, all resolved; run 15's would list 4 (2 and 2) as 2 texts. Run 16 has no frozen store (it was stopped after decomposition), so its list was proven from the saved answers, not from a report.
- Residual: the list shows the idea record's framing field for the path that matched, which can be longer than the candidate's own sentence.

- Review (cloud, independent): CONFORMING WITH FINDINGS, five minors, all fixed (counts cross-check, unknown outcomes, never failing the job, links refused, this ADR's wording).

## Verification (0 calls)

- `tests/unit/reporting/test_reader_background.py`: only set-aside rows, in reading and position order; kinds and texts; an unresolvable path; eleven malformed records (an unknown or missing outcome among them) shown as unreadable; a record missing or disagreeing with the finish check's counts; a linked file and an unexpected exception shown as unreadable; older runs and "original" get no notice; an empty list; unreadable files; no byte change without a notice; inert escaping; the merged line for both readings; the re-render check refuses renditions made without the same notice.
- `tests/integration/test_stop_after_freeze_live_smoke.py`: the recorded live smoke job frozen at the freeze, with a `part-scope-v1.json` added to its evidence folder, gets the list from the free report step with no request of any kind (its finish check's counts set to agree with the record). The whole file passes (17).
