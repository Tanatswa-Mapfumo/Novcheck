# Phase9 M1 positive assessed-value completeness decision register

Status: **OPEN — separate architecture/scope decision required; no M1 implementation authorised.** Raised at Task01, before dependent assumptions, under the approved plan §2.1/Task01/Task34. This is a decision register, not accepted architecture or empirical evidence.

## Requirement and actual gap

AT-14/AT-15 require more than separating unsupported marketing/attributed source claims from novelty. Their genuine positive assessed differentiation/value/maturity counterpart remains unfulfilled. The actual `FrozenAdjudication` defaults in `src/novelty_harness/adjudication/frozen.py` are empty `novelty_significance=()` and `value_findings=()`; existing native freeze/report paths preserve that unfulfilled baseline. Existing separation/attribution proofs and native value-evidence support must remain intact, but no invented measured value, source CLAIMED flag or fixture-created positive can establish the missing assessed authority. Absence of assessed value alone must not penalise an otherwise valid bounded novelty finding.

P9-DEV-M1-POSITIVE is **BLOCKED_SCOPE_DECISION_REQUIRED** and a mandatory development-completeness dependency, not an item moved into deferred acceptance. Current approval of Phase9 security/qualification architecture does not choose an M1 assessor, authority protocol, scientific method, existing-phase placement, empirical oracle or implementation scope. Current code/source facts and AT definitions remain in the unchanged [approved design](../superpowers/specs/2026-10-13-phase-9-robustness-security-design.md) and [approved plan](../superpowers/plans/2026-10-13-phase-9-robustness-security-implementation-plan.md). No original requirement is rewritten here.

## Separate decision requested now

| Alternative | Necessary decision and consequence |
| --- | --- |
| A — authorise a bounded M1 architecture/scope design next | Define native assessed-value/differentiation/maturity authority, inputs/support/provenance, confidence/uncertainty, owner interfaces, integration, method/oracle and exact placement in the existing phase schedule. Obtain independent architectural review/user approval and then reviewed plan/execution scope before implementing. |
| B — keep decision pending during independent Phase9 work | After ADR approval, proceed only with approved dependency-ready security/recovery/qualification mechanisms that neither consume the missing positive functionality nor claim full AT14/15 completion. M1 and whole-phase implementation review remain blocked/open; later-dependent tasks stop at their exact hold. |
| C — explicitly allocate the obligation to an existing later phase | Requires a separate approved architecture/scope/scheduling amendment and complete downstream requirements/evidence mapping. It cannot remove the obligation, silently close Phase9, reduce Phase10 empirical standards or invent a new phase. No such allocation is selected here. |

**Recommendation: A**, a bounded architecture/scope design decision early, with reviewed placement before code. Until approved, B describes the existing safe bounded progression only; it does not create any new authority. The ADR-045–047 approval can proceed independently of selecting an M1 architecture, provided reviewers retain the exact M1 hold. No automatic M1 execution follows either ADR approval or this recommendation.

The decision must answer: who may issue assessed value; how positive differentiation/maturity is supported natively and distinguished from attribution/marketing; required scientific method/oracles/empirical approval; how Phase6 evidence, Phase7 scientific permissions and Phase8 report obligations consume it; which existing-phase tasks/scope carry implementation and genuine positive/negative proof; and what source-bound native completeness gate closes the obligation. A material Phase9 architecture/plan change returns to the appropriate independent review/user approval.

## Affected tasks and permitted boundaries

| Plan task / milestone | Exact hold or permitted work |
| --- | --- |
| T01 | Raises this decision now; ADR compatibility text cannot silently select an M1 authority. |
| T19/20–23 | Preserve full catalogue and existing attribution/separation/novelty controls. Catalogue explicitly records missing positive subcase; it never certifies completion. |
| T26/27 (including RT-06) | Implement native review/admission mechanics and valid negative/boundary controls. Any method/property needing actual M1 positive authority remains incomplete/not eligible until separately approved functionality/proof exists. Do not invent a positive assessed result. |
| T28/29 | Preserve normal bounded novelty and genuine available value evidence/report obligations. No invented positive value, report omission, alternate verdict path or false fully operational claim. |
| T33 | Keep AT14/15 positive subcases explicitly BLOCKED/OPEN; separation tests do not close them. Complete independently runnable attack/control scope and retain missing outcomes honestly. |
| T34 | Consolidate the actual prior decision/proof; not first discovery, automatic implementation, waiver or presumed closure. |
| T35 / whole Phase9 | A partial reviewed mechanism handoff may identify exact usable scope. Mandatory missing functionality/proof prevents whole-phase implementation-reviewed closure. Independently authorised later-phase progression consumes only exact readiness excluding the hold. |

## Decision history and closure evidence

- 2026-10-13: Task01 register prepared from the independently reviewed Revision2 plan and explicit user execution instruction. No separate M1 design/scope choice or code authority recorded.
- Decision owner: user. Independent M1 review: not performed/pending selected scope. Approved decision/source identity: none.
- Closure requires the separately approved architecture/scope/plan, genuinely implemented native positive functionality, paired scientific/native/owner/cross-phase tests, actual source-bound evidence and required review. A documentation decision alone never closes P9-DEV-M1-POSITIVE.

Actual current state is maintained in the [status register](status.yaml) and [execution ledger](phase9-execution-ledger.md). Genuine production E3-positive evidence is a separate OPEN development obligation; neither M1 nor E3 can be relabelled as deferred acceptance to claim whole-phase completion. [ADR-044](../architecture/decisions/ADR-044-implementation-first-acceptance-scheduling.md) retains readiness, implementation-review and formal-acceptance distinctions.
