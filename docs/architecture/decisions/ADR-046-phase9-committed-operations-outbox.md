# ADR-046 — Committed operations, transactional outbox and recovery

- Status: **ACCEPTED UNDER EXPLICIT DELEGATED USER AUTHORITY — conforming compatibility contracts independently reviewed.**
- Date: 2026-10-13.
- Authority: approved Phase9 architecture Revision2 `9c6b2d39ab404c18422a42abbf30ba5364e099e5`; independently reviewed implementation plan Revision2 `773f87eb872b5f270141294b1feef2509b311528`, plan SHA-256 `4c6e42cde4992aa1c3ac1baf2e9a9562f77bb43db8a10eb46a148d814f111655`.

- Scope: approved design §§13–14/24; plan §4 and Tasks05–12/30–32. Preserve native authority, original terminal states and scientific contracts.

## Context and inspected SQLite constraints

Current `_sqlite_engine` uses SQLAlchemy SQLite, sets PRAGMA foreign_keys=ON on connection and uses StaticPool for in-memory fixtures. `SqlAlchemyEvidenceGraphRepository` constructor immediately calls ensure_schema. Current SCHEMA_VERSION is10; ensure_schema explicitly BEGIN IMMEDIATE because pysqlite's legacy transaction behavior otherwise leaves DDL outside the intended transaction. Its supported older range excludes10 until the candidate explicitly adds10→11; unsafe v1–3/newer-version guards must remain.

Current artifact files are individually atomic; JsonlTraceSink's process-local lock/duplicate-ID suppression is not a conflict-safe interprocess outbox receiver. Legacy FAILED/COMPLETED assessment records are terminal. None of these structures supplies the approved native operation/call/outbox/attempt protocol by itself.

## Proposed atomic native schema and durable runtime

Use the existing engine and additive v10→v11 schema on the approved source. No second evidence database, legacy document rewrite, qualification backfill, schema reinterpretation or intrinsic SQLite-limit change. The following is the exact approved table/key allocation; all semantic documents/events are immutable. CAS projections may change only under validated state/generation, with append-only history.

| Tables | Required keys and native joins |
| --- | --- |
| `phase9_execution_attempts`, `phase9_attempt_events` | attempt PK; same-assessment parent attempt FK; request/source/context/profile; unique attempt/event sequence; previous/next canonical lifecycle state. |
| `phase9_operations`, `phase9_operation_events`, `phase9_operation_leases` | canonical intent PK and exact assessment/attempt/stage/task/input/output-slot uniqueness; artifact/dependency result refs; one lease projection per operation with monotonic generation; immutable intent/events. |
| `phase9_call_reservations`, `phase9_call_observations` | physical-call PK and operation/generation/provider/projection; enforceable requested exposure bounds; immutable observation PK and unique physical-call/trusted-revision; native actual execution refs and monotonic observations. |
| `phase9_outbox`, `phase9_delivery_acknowledgements` | canonical delivery PK for operation/destination/kind; native operation/artifact/projection/content digest; unique exact-content/destination acknowledgement, fenced state/events. |
| `phase9_issuer_registrations`, `phase9_method_profiles`, `phase9_empirical_profiles`, `phase9_profile_events` | immutable approved application/method/code/configuration refs; actual E3 corpus/oracle/outcome/acceptance; append-only revocation; copied row is not installation. |
| `phase9_preliminary_candidates`, `phase9_candidate_dependencies`, `phase9_candidate_events` | canonical candidate PK; Phase7 run/context/Phase6 snapshot/profile; ordered dependency PK candidate/ordinal; supersession/protocol events, no future-finding cycle. |
| `phase9_review_runs`, `phase9_review_cases`, `phase9_review_results`, `phase9_qualification_validations`, `phase9_qualification_selections` | scoped candidate/issuer/profile review; precommitted unique review/case inventory; actual case/control/invocation/result; complete validation; explicit new-profile run/target/validation selection. |

FKs enforce native assessment/context/run/candidate/artifact membership; validators enforce exact scoped closure beyond FK existence. One caller-owned Connection inside trusted store methods commits semantic artifact/state **and** operation result/outbox intents. Do not call an already-committing facade then append outbox in a second transaction. Untrusted callbacks/documents cannot select native insertion capability.

For the new file-backed durable runtime require observed WAL, synchronous FULL and FK ON. Set/check journal mode outside an active migration/transaction; install/check per-connection synchronization/FK configuration before protected work. Record actual values, driver/SQLite/SQLAlchemy/source identity. If unavailable, fail the new durable path; do not claim equivalent durability from defaults. Do not change historical evidence DBs or require in-memory fixtures to demonstrate file-backed crash durability. WAL/FULL prove only the tested SQLite/process crash assumptions; no arbitrary disk/OS loss guarantee.

## Logical operation and immutable attempt contract

Operation key binds assessment, execution-attempt namespace, stage/task, exact context/source/policy/method signature, declared input/projection digest, kind and intended output slot. It excludes unknown future output hash. Register intent before work; result/artifact/dependency hashes are committed after actual validated computation. Same key/declaration replay requires exact current revalidation; different declaration/output/dependency at a fixed key is OPERATION_CONFLICT, never overwrite.

Attempts are `phase9-execution-attempt-v1`, with same-assessment immutable parent/request/source/context/profile and validated replay frontier. Active unchanged attempt resumes unfinished native operations. FAILED parent creates a new child starting RECEIVED and progresses legally with explicit replay; never FAILED→ACTIVE or skipped lifecycle. COMPLETED report request uses accepted delivery/replay or a separately requested compilation, not restarted research. Changed material context requires a successor and fresh Phase7 roles; file checkpoint is locator only, never authority.

Claims are native CAS state/owner/generation leases. Every semantic commit/transition/ACK verifies current generation inside its committing transaction. Expiry alone is not proof a provider stopped or was not called. Stale worker cannot publish authority/ACK; a separately trusted late physical-call observation may append actual cost without semantic authority. Current owner reloads state before retry; no parallel automatic dispatch to the same owned operation.

## Exact commit/delivery/crash protocol

REGISTERED → CLAIMED → CALL_INTENT_COMMITTED → CALL_OBSERVED or CALL_UNCERTAIN → native validated result. Local-only computation may move from CLAIMED directly to native commit. Artifact/state/operation NATIVE_COMMITTED and required outbox DELIVERY_PENDING are **one** transaction. Then derive file/trace/export, verify destination/content and append ACK; semantic authority never depends on file success.

| Crash/conflict | Required truthful recovery |
| --- | --- |
| Before registration commit | No native progress; reconstruct/revalidate intent; file fragment confers none. |
| After registration/lease before call | Keep intent/reservation; new fenced claim after current revalidation; no invented call success. |
| After call intent before dispatch/during call/lost reply | Retain CALL_UNCERTAIN where execution is unknown; no zero-cost assumption or auto retry. |
| Observed output before native commit | Protected observation is not semantic authority; reuse only after exact actual execution/projection/context validation. |
| Any native artifact/state/op/outbox insertion/commit fault | All native changes commit or rollback together; filesystem cannot rescue partial authority. |
| After native commit before publication | Outbox revalidates and delivers committed content without renewed semantics/search. |
| After delivery before ACK | Identical stable-ID/content replay permitted; conflict fails; ACK only after verification. |
| After ACK | Exact inspection/replay; renewed native-authority failure still refuses protected export. |
| Concurrent/duplicate/stale worker | One native owner/generation winner; stale transition/commit/ACK rejects, actual uncertain side effects retained. |

Delivery is at least once. Receiver verifies stable operation/event/destination/content identity; same ID/different bytes is DELIVERY_CONFLICT. Constrain operation-qualified immutable paths/root; reject traversal/symlink escape; protected temp write/fsync, atomic no-clobber publication, directory durability and actual content verification. Latest alias is a separately identified derived pointer. Trace receiver uses real interprocess coordination and exact ID/content conflict checks, including interrupted/truncated append; unverifiable receiver leaves delivery incomplete. No database/filesystem atomicity or exactly-once remote-call promise.

## Known observations, potential exposure and budget admission

Keep three distinct records: (1) trusted deduplicated actual known observed usage and factual lower bounds; (2) remaining pending/uncertain potential exposure; (3) authorised known remaining and conservative dispatchable allowance. Reservations never become measured usage or its factual lower bound. Known partial zero is not observed total zero.

Per physical-call/dimension, immutable trusted cumulative observation revisions never decrease; same observation ID/content is idempotent, conflicting same-ID/content or decreasing fact rejects. Parent/child lineage deduplicates the union of physical IDs; never sum replayed parent total and the same calls. Known factual lower bound is max(trusted prior **known** bound, unique observed total), without any reservation added.

Complete actual observation replaces its pending exposure; partial observation leaves only remaining demonstrably bounded exposure excluding already confirmed cost. Requested maximum is not proof of an enforced upper bound: unknown/unverifiable exposure remains None. Release a pre-wire reservation only with trusted proof no dispatch occurred; lost reply/lease expiry cannot release it.

For every finite limit, known factual lower bound + unknown remaining exposure bound + next requested enforced bound must fit the authorised limit, preserving existing exhaustion semantics. Unverifiable bound blocks finite automatic admission. Check and reserve atomically; unbounded None limit permits that dimension but retains uncertainty and every separate security/retry/ownership gate. Never silently increase budget. Approved verified provider idempotency/status may reconcile a call; otherwise explicit operator retry policy plus distinct physical ID/additional reservation is required, with at-least-once uncertainty preserved.

## Compatibility feasibility and required proof

The inspected SQLite API supports an explicit transaction boundary; existing migration code uses BEGIN IMMEDIATE. Existing v9→v10 rollback tests are controls, not candidate-v11 or new native-outbox proof. T05 must create actual schema10/legacy rows before candidate initialization; the repository constructor must not auto-migrate the supposed fixture before the test. Pair real successful11/idempotent reopen with DDL/metadata/native-insert faults, FK checks and byte/mode/native-identity preservation. Configure durability at correct connection boundaries and use file-backed fresh-process/second-connection tests for visibility/fencing/crash proof.

T06–12/30–32 must cover every crash row, immutable terminal parents, native rollback, current/stale owner, known/unknown/partial observations, cumulative lineage and concurrent reservation, identical/conflicting file/trace replay, no repeated semantic call after committed publication failure, actual phase/exit/cleanup accounting and secret-safe metadata. No such runtime test or migration was performed in Task01. Any inability to maintain one native transaction/current generation/durable observed assumptions stops affected code for narrow compatibility review.

Preserve [ADR-041](ADR-041-phase8-deterministic-bundle-identity.md) exact v1/versioned v2 and [ADR-043](ADR-043-phase8-large-report-storage.md) lossless inline/segmented bytes, corruption rejection/migration/reopen/rollback. [ADR-042](ADR-042-unrestricted-development-test-memory.md) prohibits memory caps/headroom/pressure/swap/paging vetoes/V8 caps/memory-triggered stop. Sequential execution lock, finite functional timeouts, failure/interrupt cleanup and source/inventory/phase/exit evidence remain required. Historical cancelled Phase3A is untouched; its supervisor diagnosis is Task02 after approval, not a claimed Task01 repair.

Rejected alternatives: file-only checkpoint authority, postcommit outbox hook, mutable terminal parent, blind trace duplicate suppression, hash-only trusted receipt, budget reset/unknown=zero, exactly-once external or cross-resource atomic claim. No alternative is adopted.

## Governing references and approval boundary

Read the [approved Phase9 design](../../superpowers/specs/2026-10-13-phase-9-robustness-security-design.md) and [approved 35-task implementation plan](../../superpowers/plans/2026-10-13-phase-9-robustness-security-implementation-plan.md) together with [ADR-044](ADR-044-implementation-first-acceptance-scheduling.md). These proposed decisions record the selected architecture; they do not authorise a simpler substitute, provider/E3 activation, M1 feature, waiver or comprehensive acceptance run.

Task01 remains OPEN until genuinely separate independent compatibility review establishes complete conformity to the already approved design and plan. Under the current user instruction, routine acceptance of ADR-045–047 is delegated only for that conforming scope. Record ACCEPTED UNDER EXPLICIT DELEGATED USER AUTHORITY with exact reviewed artifact/source identities, reviewer context, findings/dispositions and the preserved delegation. Author review cannot supply independent approval. Blocking in-scope findings require correction and fresh independent review; material changes require a separate user decision. After the genuine gate, continue the already authorised plan automatically without routine per-task approval. M1/E3/privacy/egress and other reserved decisions remain outside this delegation.

Maintain actual approvals, current source and task/dependency/acceptance state in the [status register](../../development/status.yaml) and [execution ledger](../../development/phase9-execution-ledger.md), rather than permanent prose claiming the current stage. Preserve historical decisions and receipts. Source-level feasibility below is not executed native/transport proof.

## Delegated approval provenance

The current user instruction supersedes the earlier manual Task01 approval stop only for faithful compatibility specifications. Exact authorisation: `/home/ubuntu/novcheck-phase9-execution-evidence-20261013/task01-delegated-review/delegated-authorisation.txt`, SHA-256 `063d31fca01d5e76d1d13a8c9ea064f9cf12b16d3ba75c72df98256c285099ef`. Separate reviewer evidence and exact identity belong in that review packet and the maintained status. No direct fresh user ADR approval or independent author self-review is inferred. The independent corrected-content review established complete conformity; acceptance is recorded under this delegated authority, not as fresh direct user approval.

## Independent acceptance record

Reviewer: `/root/phase9_adr_independent_review`, a separate context from the author/implementer. Original checkpoint: `17c5ab71e8542bcfa2408f360fcdbf9232f5d413`; exact corrected reviewed-content SHA-256: `133f2fc35f580686aecbebcb70640a96784ee870ccee602554f756479c8d850a`. Review evidence: `/home/ubuntu/novcheck-phase9-execution-evidence-20261013/task01-delegated-review/independent-review.md`, SHA-256 `42c26966e6aafa3e91083c5f26d34019c2821aea737c74314552ae3da935b2fb`; source/interface evidence: `/home/ubuntu/novcheck-phase9-execution-evidence-20261013/task01-delegated-review/review-source.json`. Both recorded findings were corrected and independently re-reviewed; no unresolved blocking finding or identified material contract deviation. Accepted on 2026-10-13 under the preserved explicit delegated user instruction only for conformity to approved architecture/plan. Runtime feasibility, readiness, empirical/provider activation, M1 and final acceptance are not granted or proved. Final accepted artifact/documentation identity is in the Task01 delegated-review checkpoint receipt.
