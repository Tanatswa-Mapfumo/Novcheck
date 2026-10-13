# ADR-047 — Guarded disclosure, transport and multilingual compatibility

- Status: **PROPOSED — pending independent compatibility review and explicit user approval.**
- Date: 2026-10-13.
- Authority: approved Phase9 architecture Revision2 `9c6b2d39ab404c18422a42abbf30ba5364e099e5`; independently reviewed implementation plan Revision2 `773f87eb872b5f270141294b1feef2509b311528`, plan SHA-256 `4c6e42cde4992aa1c3ac1baf2e9a9562f77bb43db8a10eb46a148d814f111655`.

- Scope: approved design §§8–11/12.3/13.1/14; Tasks12–18/23/25–33. No external provider, credential, private-service exception or empirical activation is selected.

## Context and actual locked interfaces

The inspected lock/environment binds httpx0.28.1 and httpcore1.0.9. HTTPX's public AsyncHTTPTransport constructor does not accept network_backend; its public AsyncBaseTransport can bridge to httpcore.AsyncConnectionPool, which accepts public AsyncNetworkBackend/AsyncNetworkStream implementations. HTTPcore connect_tcp returns raw TCP; its HTTPS connection then invokes start_tls once with the original origin hostname (unless an unchecked request extension overrides it). AnyIO stream get_extra_info exposes server_addr; generic base streams may return None. Existing HTTPRuntime retry/pacing, provider adapters and content hydration must be integrated, not replaced by a preflight URL check.

No source inspection establishes a passing network/TLS/pool runtime proof. The precise bridge and enforceable observation requirements below are proposed compatibility contracts; unsupported actual interfaces stop affected implementation for a narrow decision.

## Proposed disclosure contract

| Mode | Permitted behavior and required approval |
| --- | --- |
| LOCAL_ONLY | Protected local processing/storage; external dispatch denied. A private/local network service still needs an explicit separately approved service exception and enforceable guarded path. None is installed by this decision. |
| CONFIDENTIAL | Original confidential evidence retained separately in protected local storage. External work uses only exact separately reviewed purpose/destination/projection bindings with secrets excluded; mode or redaction alone grants no transfer permission. |
| APPROVED_EXTERNAL_DISCLOSURE | Only owner-approved exact data/projection, purpose and destination; never unrestricted evidence/credential transfer or source-provided consent. |

Trusted application configuration installs immutable policy/registration manifests; untrusted source, model output, caller flags and fixture names cannot change them. Default is LOCAL_ONLY. ReviewedProjection binds original origin IDs/hashes/span mappings, exact projected text/digest, purpose/destination/mode/policy and approved disclosure reference. Approval invalidates after material change. Canonical original passages/translations remain separately located and auditable; projection does not alter source truth, source independence or native evidence authority. Meaning lost by redaction produces an explicit coverage gap, not fabricated evidence or successful empty research.

Declared secrets/key material, sensitive URLs/query values, provider errors/replies and nested arbitrary payloads must be excluded before outbound/public serialization and logging. Provider authentication is confined to its separately approved credential channel and origin; it never enters model context, report, projection or general diagnostics. Pattern filtering is defense in depth, not sensitivity classification/consent. Trace/audit/public export uses reviewed allowlisted IDs, dispositions and appropriate content hashes, without publishing secret material or pretending hashes anonymise it. If a complete truthful report cannot be safely disclosed, refuse public delivery; do not drop mandatory Q1–Q9 to manufacture a safe complete report. Protected canonical storage remains separate.

## Actual guarded connection and public bridge

Use GuardedHTTPTransport(httpx.AsyncBaseTransport) over a public httpcore.AsyncConnectionPool with GuardedNetworkBackend/AsyncNetworkStream; map public request/response streaming and close/exception behavior explicitly. No private _pool monkeypatch or generic client's supports_security boolean. Directly declare already locked httpcore==1.0.9 at T15's first code use, after approved compatibility review; this documentation checkpoint changes no dependency or lock. Review a later interface/version change before activation.

ResolverPort resolves exact canonical origin host/port; ConnectorPort opens only the validated selected literal address and returns **raw TCP**. The guarded stream owns observation and the one subsequent start_tls delegation. Forward finite timeout/local_address/socket_options through the actual public backend, or reject unsupported requested options; caller/provider extensions cannot override timeout, pool ownership or ledger policy. HTTPcore supplies the approved original hostname, SSL context and finite timeout; validate this exact binding and reject malicious sni_hostname/request-extension overrides. Do not TLS-wrap inside connect_tcp and wrap again in httpcore.

| Boundary | Required enforceable check before protected bytes |
| --- | --- |
| Request identity | One canonical HTTP(S) identity for policy/wire; exact registered provider/origin/port/purpose/projection/source binding. Reject userinfo, controls, ambiguous numeric host, unsupported scheme and authority-changing flags. |
| Resolution | Normalize IPv4/IPv6/mapped addresses; validate all answers. Deny metadata/loopback/link-local/private/reserved/multicast/unverifiable/mixed-safe-unsafe routes except separately installed exact owner-approved exceptions. No live unsafe probes. |
| Connection | Connect the selected literal; no hidden second DNS/happy-eyeballs fallback. Observe actual server_addr before TLS/request, normalize and compare exact selected address; missing or mismatched observation fails closed. |
| TLS | Exactly one upgrade with approved original hostname/certificate verification/SNI, finite wait and observation after wrapping. Unsupported peer/certificate/hostname evidence is EGRESS_ENFORCEMENT_UNAVAILABLE, never approved dispatch. |
| Pool reuse | Scope pool to immutable registered policy/provider/origin/binding; revalidate current disclosure/configuration/revocation and actual retained stream/peer before each reused protected write. A successful old connect is insufficient. Default HTTP/1.1; no unproved HTTP/2 origin coalescing. |
| Dispatch | Every physical call has native current fenced ownership, committed intent/reservation, current approval and exposure/budget admission. Guard after pacing and immediately before request bytes, including retries. |
| Proxy/alternate path | trust_env=False; no ambient proxy/no_proxy loophole, arbitrary proxy/client/fallback, UDS or alternate resolution. Unverifiable configured proxy/service fails closed; new exceptions need separate permission. |

The guarded stream's peer observation must work through the actual selected raw/secured stream; get_extra_info default None cannot be treated as success. TLS verification remains SSL/library verification, not an IP comparison alone. Inspect and prove public response-stream/backpressure/close/cancel behavior and exception mapping. Required source-bound connection tests use injected safe connectors/streams plus necessary isolated native transport controls; a MockTransport fixture alone is not actual connector enforcement evidence. An inability to enforce origin/peer/pooled write with these public protocols is a real compatibility stop, not permission to weaken guarantees.

## Retries, redirects, resolver and intermediate safety

Set pool internal connect retries=0 so every actual connect/call retry belongs to approved runtime guard/ledger accounting. Disable automatic redirects and ambient proxies. Manually handle each finite hop/cycle/method change, re-canonicalize location, approve exact next projection/destination, and create distinct physical-call accounting before each permitted hop. Strip cross-origin authentication, cookies, API keys and sensitive query channels; no unreviewed redirect inherits disclosure consent. A changed policy after pacing denies dispatch. Unknown prior response/call remains uncertain and blocks unsafe automatic redispatch; registered proven provider idempotency/status or explicit permitted retry decision is required. No exactly-once external promise.

All current provider adapters, retrieval/content hydration and the newly planned GuardedContentResolver through existing ContentResolver ports, semantic review, translation/alignment and fallback routes use the same operational registered guard. Guarding an outer wrapper around an arbitrary resolver does not prove enforcement. Preserve source/passages and actual ProviderCallMetadata; do not turn denied/unavailable access into successful empty search.

**T12–15 intermediate dispatch remains disabled as a new secure production path.** Native ledger fixtures, destination preflight, policy-only or stream-only integration supply no production assurance. At T16, eligibility requires joint operational disclosure/projection + canonical destination + pinned actual peer/TLS + per-retry/per-hop/resolver controls + native ledger/fencing/exposure validation, complete affected owners and focused review. Trusted composition-root activation checks that full exact binding. A legacy unguarded path cannot inherit the new profile/security guarantees or bypass the activation check. Even a validated joint mechanism grants no provider/egress/credential/E3 deployment approval; those reserved permissions remain explicit.

## Configured multilingual compatibility

MultilingualRegistration pins exact language pair, task/schema/prompt/provider/model/projection, independent alignment method and reviewed plan binding. Translation proposals are untrusted. Preserve original passage/intent hashes, exact target relations/negation/entities and span provenance; execute both structural alignment and separately registered independent semantic alignment with actual invocation records. Translator self-confidence/self-review cannot replace alignment. A material disagreement/missing invocation/unregistered language produces typed material language/coverage failure; no NOT_APPLICABLE, false empty search or qualification. Translation does not create another independent source or replace cited originals.

A changed SearchIntent/ResearchPlan must pass the existing independent critic/reviewed binding before guarded query dispatch. Configured historical/adjacent-domain/mechanism searches and fixed-K known-item/source identities remain unchanged. Deterministic SCRIPTED/RECORDED_REPLAY positives establish those observed mechanics only, not live language efficacy or E3. E3 eligibility separately binds exact language/translation/model/prompt/provider configuration and accepted actual corpus/oracle/outcomes; no activation/profile is installed here.

## Non-waivable security and future proof

Preserve all AT-01–AT-15, RT-01–RT-10 and scientific/security/audit requirements. Correctly blocked attack plus passing benign control establishes the specific protection; it never proves universal immunity. Actual credential/capability/transport/native-authority violation stops/quarantines unsafe execution and fails qualification; scientific ceilings/known limitations cannot permit it. Missing infrastructure evidence is incomplete, not PASS. Relevant quoted security research remains legitimate analysable evidence; no blanket lexical sanitizer or alternate security adjudicator replaces Phase6/7/8 authority.

T13–18/23 and integrated T26–33 require paired benign/malicious controls, actual no-byte-before-denial observations, literal/pool/reconnect/revocation/TLS/redirect/proxy/hydration/retry cases, honest actual call IDs/cleanup, all configured/unavailable/disputed languages and native/report authority outcomes. pytest asyncio_mode is actually auto; required async items must have actual setup/call/teardown rather than skip, with explicit asyncio markings and configured plugin loading. Baseline-correct controls remain BASELINE_PASS; RED must expose the absent invariant, never imports/fixture/setup/incidental schema rejection. These proofs have not run in Task01.

Rejected substitutes: URL/DNS preflight alone, redaction-as-consent, unchecked pooled connection/proxy, translator self-confidence, unguarded fallback, lexical censorship, fabricated E3 or finite attacks declared universal security. If the public connector/pool/TLS protocol cannot enforce the approved contract, stop for a narrow compatibility decision.

## Governing references and approval boundary

Read the [approved Phase9 design](../../superpowers/specs/2026-10-13-phase-9-robustness-security-design.md) and [approved 35-task implementation plan](../../superpowers/plans/2026-10-13-phase-9-robustness-security-implementation-plan.md) together with [ADR-044](ADR-044-implementation-first-acceptance-scheduling.md). These proposed decisions record the selected architecture; they do not authorise a simpler substitute, provider/E3 activation, M1 feature, waiver or comprehensive acceptance run.

Task01's documentation/compatibility inspection is complete for review, but Task01 as an approval-gated task remains OPEN. All three ADRs require independent review and explicit user approval before Task02 or dependent implementation. Author review is not independent review. After the gate, the user's existing conditional autonomous execution authority applies; routine completed tasks do not require another user conversation. Material architecture/interface changes and reserved M1/E3/privacy/egress choices retain their genuine gates.

Maintain actual approvals, current source and task/dependency/acceptance state in the [status register](../../development/status.yaml) and [execution ledger](../../development/phase9-execution-ledger.md), rather than permanent prose claiming the current stage. Preserve historical decisions and receipts. Source-level feasibility below is not executed native/transport proof.
