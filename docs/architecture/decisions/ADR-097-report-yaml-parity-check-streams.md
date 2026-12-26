# ADR-097: The report's YAML parity check reads the YAML as a stream

- Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1Fhm3hhXkipNFeZCGySnheMq96 answered 2026-12-26T18:57:05Z ("Done, try a fourth time, all changes": judges only, up to 16 calls, at most 1.50 dollars; a retry fixes only the faulty field, differences are picked by number, and a judge answer still refused is recorded while the run goes on). Merged into main at 35bc9a6 (claude/v5-card 70da2b4e). Independent Mac review 26 Dec of b3b8166b..88a3ead7: CONFORMING WITH FINDINGS (minor: the catch-all also catches MemoryError and RecursionError and then runs the heavier whole load, still correct; no test drives validate_rendition_parity with a tampered YAML through the new function). 86 passed.
- Date: 19 December 2026
- Follows: REPORT-MEMORY-OPTIONS.md (option M2), ADR-094 (the separate report step).

## Context

Loading a saved run 15 report peaks at about 5.5 GB (8.5 minutes); the whole report step peaks at about 6.5 GB. Most of the peak comes from one line in `rendering.validate_rendition_parity`:

```python
yaml_value = load_report_yaml(renditions.yaml)   # 251 MB YAML -> about 2.1 GB of Python objects
... yaml_value != json_value ...
```

The parsed JSON (about 0.9 GB) and the parsed YAML are held side by side, on top of the 2.95 GB already in use, only to be compared once. A Mac with 8 GB, or the owner's Mac with other work open, can run out of memory here.

Option M3 (drop the YAML re-parse) was rejected because it removes a check. This ADR keeps the check and removes only the second tree.

## Decision

`yaml_io.report_yaml_matches(text, expected)` replaces `load_report_yaml(text) == expected` in the parity check.

1. **Streamed check.** With the C parser available, the YAML is read as parser events (`yaml.parse` with `CSafeLoader`). Each event is compared with the parsed JSON as it arrives; no YAML tree is built.
   - Scalars are resolved by PyYAML's own resolver and built by its `SafeConstructor`, exactly as the whole load does.
   - Every scalar is built, compared or not, so a refused tag (for example `!!python/name:`) still raises.
   - Mappings must have the same key set and equal values; sequences the same length and equal items. Python equality is used, as before (so `1`, `1.0` and `true` compare as they did).
   - The whole stream is always read, even after a difference, so a parse error later in the text still raises.
2. **Fallback to the whole load.** Anything the streamed check does not replay is not decided by it:
   - anchors, aliases and merge keys;
   - duplicate keys and non-scalar keys;
   - collection tags other than the standard map and seq;
   - a stream that is not exactly one document.
   For these, and for any error at all inside the streamed check (it builds scalars in another order than the whole load, so it can meet a different error first), `load_report_yaml(text) == expected` runs as before. It raises or answers exactly as the old line did. The report writer emits none of these features, so on real reports the fallback runs only on a broken or tampered file.
3. **Order kept.** The JSON is still parsed first, and a parse error in either format still raises `ReportProposalError("report rendition is not safe structured serialization")`. The other parity checks (bytes, digests, metadata) are unchanged.
4. Without the C parser, the old whole load runs.

## Evidence

- `tests/unit/reporting/test_yaml_stream_check.py` (49 tests):
  - 3,000 random report-shaped values, each written by the report writer and compared with itself and with a changed copy (more than 500 differ). The streamed check and the old line agree on every one.
  - Edge cases: int, float and bool equality; quoted numbers; extra or missing keys; list length; NaN and infinity; dates; `!!str`, `!!binary`; integer keys; surrogates; empty stream; explicit `!!map` and `!!seq`.
  - Unreplayed features fall back and agree, including the error type.
  - Parse errors and refused tags raise whatever the expected value, also after an early difference.
  - The review's six inputs where the streamed check met a different first error (`!!timestamp x`, a 200-part base-60 float) now raise the old error class.
  - The reviewer's random fuzz found no difference in the boolean answer.
- Existing report validation and YAML tests pass unchanged except one hook name (the parse-count test now counts calls to `report_yaml_matches`).
- Measurement on the run 15 replay store: see below.

## Measurement

Loading the saved run 15 replay report (zero calls; this change applied on the card set without ADR-090, which the store needs for ADR-092):

| | Before | With ADR-097 |
|---|---|---|
| Peak memory | 5.52 GB | 3.67 GB |
| Time | 511 s | 578 s |

The new peak, 3.67 GB, is reached before the YAML check (the old run showed the same 3.67 GB at the moment its YAML load began), so the YAML check no longer adds to the peak. The streamed check is about a minute slower than the C loader's whole load, because it walks the parser's events in Python. The whole report step was not re-measured; its 6.47 GB peak includes the compile, which ADR-097 does not change.

## Consequences

- The report step's peak drops by about the size of the YAML tree; the check is kept.
- A tampered YAML that uses anchors or duplicate keys is still checked, by the old path.
- One more code path in `yaml_io`; the equivalence tests pin it to the old answer.
