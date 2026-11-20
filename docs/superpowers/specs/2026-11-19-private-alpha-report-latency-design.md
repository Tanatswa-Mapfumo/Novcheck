# Local alpha report latency correction

Authority: the owner accepted the proposed local saved-run profiling, reporting
optimization and targeted verification with “okay do it.” This authorizes this
focused development correction. Paid submissions remain separately unauthorized;
126 actual calls of 169, 43 unused. AWS stays stopped and untouched.

## Problem and measured dependency readiness

The completed recorded production workflow at ea462e90 took 1572.008732 seconds
and exported 203,093,111 JSON bytes and 176,539,337 YAML bytes. It is software proof,
not live scientific-quality proof or formal acceptance. The immutable archive is
recorded-native-report-proof-02.tar.gz, SHA256
6889d68a296ae7b0f4ab2b0073c093567f1be55a910ca2b612a8a42c1af814d0.
Only a SHA-verified database copy is used for diagnostics. Evidence is under
.novelty-harness/alpha-evidence/20261115/latency-profile-20261119/.

An actual 19,677,853-byte native FALLBACK artifact produces 17,219,465 YAML bytes.
Profiled pure safe dumping/loading took 11.576/12.183 seconds; installed C safe
engines took 0.316/0.317. Scalar analysis consumed 6.290 seconds of dumping.
A diagnostic emitter-local scalar-analysis cache preserved the exact SHA256 and
reduced unprofiled dumping from 5.936 to 2.195 seconds (exploratory timing, not SLA).
The actual authoritative saved-report reload completed in 446.899 profiled seconds.
Its two safe YAML writes consumed 264.230 seconds and safe YAML parse 125.687: about
87% of this profiled reload. All nine sections loaded with the accepted report ID.
This is a profiled baseline, not an unprofiled end-to-end latency measurement.

The C dumper is excluded: differential probes found changed bytes for astral
characters, YAML line breaks and wrapped escaped strings, and surrogate failures.
The existing Python SafeDumper remains the output authority.

## Focused architecture

1. A private SafeDumper subclass memoizes only `analyze_scalar` results within one
   emitter instance. That method depends on scalar text and fixed allow_unicode;
   its analysis is read by the unchanged inherited style/emission logic. Keep all
   representers, resolver behavior, indentation, wrapping, quoting, temporary-file
   lifecycle and output encoding unchanged. Never cache documents, expected
   reports, native authority, hashes, verdicts, parsed closures or render results.
   Each YAML output constructs a fresh emitter and releases its private cache.
2. A private safe YAML reader uses the installed `CSafeLoader` when available,
   retaining its safe constructors. If unavailable, or if the C parser rejects
   input (including Python-supported escaped lone surrogates), use the original
   `safe_load`. Do not substitute an unsafe Loader. Mapping equality with complete
   canonical JSON remains mandatory. Any parser error after compatibility fallback
   still becomes the existing typed report-proposal rejection.
3. Keep all expected-byte, digest, metadata, safe-parse and mapping-equality checks
   in `validate_rendition_parity`, including checks after an earlier mismatch.
   Preserve strict report snapshots, native full recomputation, persisted artifact
   and bundle validation, acceptance/reload/export transactions and exact original
   logical bytes. No new schema, renderer version, dependencies or ADR is needed
   because this changes execution cost only. Any inability to preserve these
   constraints blocks the change and requires redesign, not relaxed assertions.

## Required proof and limits

Test-first byte differential cases include Unicode, escaped surrogates, control
characters, line breaks, long/wrapped text, shared/repeated scalars, nested JSON
shapes, booleans/null/numbers. Prove fresh emitter-local analysis on each call,
complete old/new safe-reader mapping equality on emitted payloads, explicit
no-C/compatibility paths, rejection of unsafe tags and malformed/multiple YAML
streams. Preserve private stream closure on emit/read failures. Existing report
parity mutation attacks, all Q1–Q9/limitations and report goldens remain required.

Complete directly affected rendering/YAML/parity/digest/payload owners plus golden
report owner and necessary native accepted-report reload/export and upstream
revalidation controls. Use exact finite offline manifests, retained locked deps,
explicit plugins/socket policy and qualified native supervision for native gates.
Validate the optimized code against the saved actual accepted native report,
including authoritative reload and exact all-format original output hashes.
Do not restart a broad historical campaign or claim formal acceptance. Independent
architecture, plan and implementation reviews remain distinct requirements.

Master §§34/37/38 (separate compiler, frozen findings and ordered report), D8/F8 format parity,
AGENTS §§3/7/8 and ADR040–044 remain unchanged. Report size and full-run latency may
remain significant; publish measured local scope and unresolved costs honestly.
