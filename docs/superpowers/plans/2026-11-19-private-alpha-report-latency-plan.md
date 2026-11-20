# Local alpha report latency execution plan

Owner “okay do it” authorizes this local performance correction and targeted
checks. Design is ../specs/2026-11-19-private-alpha-report-latency-design.md;
independent architecture review READY, artifact latency-profile-20261119/design-review.md
(SHA256 0978d7f823c1551871420073809e9efd0b45f340e7972a07d198171a51384caa).
Plan review is separate and required before edits. No paid trial or AWS action.

## 1. Test-first regression and compatibility owners

Add tests/unit/reporting/test_yaml_io.py. Meaningful deterministic work regression:
repeated scalar text is analyzed once per immutable (text, allow_unicode) setting
within a write, then freshly in a second write; exact original SafeDumper bytes
remain equal. Verify cache disposal on success and inherited emitter failure.
Include generated finite JSON shapes and all Unicode/control/surrogate/wrapping
cases from the design. Reader differentials compare original safe_load mappings
on the exact same emitted text; cover optional-C absence, C parse rejection
fallback, unsafe tags, malformed/multiple streams, safe scalar resolution/aliases/
merge keys and propagation of unrelated runtime failures. No timing threshold.
Run a tiny exact new-cache/fast-reader RED set before production changes. Existing
byte controls are controls, not newly failing defects.

## 2. Minimal implementation

Add private reporting/yaml_io.py with explicit safe dumper subclass and optional
safe C loader. Each emitter lazily owns its scalar-analysis dictionary, keyed by
(text, allow_unicode); clear in dispose finally. No shared state or native cache.
Use yaml.dump only with the explicit SafeDumper subclass. Pure fallback on known
C YAML/Unicode/value errors only; no catch of arbitrary exceptions. rendering.py
calls these two helpers; retain its original temporary UTF16/mmap cleanup and all
parity predicates/operations. Update the existing controlled-emitter-failure test
to patch the now-used explicit safe dump call, preserving its closure assertion.
No other application/persistence/report contract change.

## 3. Finite verification and native saved material

Complete owners:
- tests/unit/reporting/test_yaml_io.py
- tests/unit/reporting/test_rendering.py
- tests/unit/reporting/test_rendering_yaml.py
- tests/unit/reporting/test_rendering_parity.py
- tests/unit/reporting/test_rendering_digest.py
- tests/unit/reporting/test_rendering_payload.py
- tests/golden/test_phase8_reports.py

Native upstream/authority controls (qualified sequential supervision):
- tests/unit/evidence/graph/test_report_store.py::test_reopen_exact_replay_and_terminal_artifact_rules
- tests/unit/evidence/graph/test_report_store.py::test_accepted_label_cannot_bypass_fallback_recompute
- tests/adversarial/test_phase8_authority_semantics.py::test_load_revoked_phase6_relation_fails

Add opt-in tests/integration/test_private_alpha_saved_report.py. Default skips
unless NOVCHECK_ALPHA_SAVED_REPORT_ARCHIVE explicitly points to an existing saved
archive; no network or secret config is used. Verify archive and database hashes
against the original retained inventory, extract only the database into tmp_path,
perform actual native authoritative reload and normal production rendering of
its nine-section accepted report, compare exact JSON/YAML/Markdown bytes/digests
with archived originals and recheck frozen authority. Use the qualified native
supervisor with finite 1200 seconds, no source changes while active, all actual
phases/exit/owned cleanup. This supplies new native renderer/read parity evidence;
it does not claim a fresh research/model workflow or live success. Existing full
workflow proof keeps its original source identity and unaffected upstream scope.

Collect fresh exact nodes into finite manifests. Run small mechanical owners under
existing finite offline/plugin/socket policy; separate native/golden owners where
necessary. No broad historical campaign. Complete Ruff lint/format, strict Pyright
and node --check. Fold cProfile of the same actual saved reload operation into that single native
saved-report check and persist its timing/profile, excluding profiler overhead
from end-to-end claims. No second full reload benchmark is needed.
Single sequential optimized native saved report verification is sufficient; do not
repeat the 26-minute recorded research workflow absent an unresolved concern.

## 4. Review and handoff

Independent implementation review evaluates source, complete manifests, actual
receipts, byte/mapping compatibility, all failures and native cleanup. Fix genuine
issues within this scope. Report exact measured improvement and remaining report
size/latency; native readiness169/274 and formal Phase8/9/system acceptance stay
open. Update maintained status and continuation; preserve restore checkpoint,
all archives and 126/169 paid accounting. No new paid submission authority arises.
