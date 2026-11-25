# Local runner implementation planning receipt

25 November 2026. The owner approved the exact replacement design revision 2,
decisions A/B, detailed implementation planning and independent plan review. This
task produces the [implementation plan](../superpowers/plans/2026-11-25-private-alpha-process-cohort-verification-plan.md)
and [pinned Linux provisioning manifest](../superpowers/plans/2026-11-25-private-alpha-runner-runtime-artifacts.json).
It does not authorize execution. The governing approval record is
`.novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-replacement-planning-20261124/owner-design-approval-and-planning-authorization.json`.

## Scope and source

The application remains T7 checkpoint
`e46dbfb80dbda3f4d5e9a86f129a4b2b8f895a52`; documentation baseline is
`0f079adee93e0b011963ab6ccd352172312e5832`. All 567 application, test, runner,
dependency and configuration entries match T7's byte/mode reconciliation. The
approved design SHA256 remains
`2596ceda1350c9737c8a16d2071557b57bd94ecc39a0c0e776490a7623260a0b`.
Its historical header and original reviews are preserved; the later approval is
recorded separately in the [design receipt](private-alpha-process-cohort-design-2026-11-24.md).

P0–P4 cover finite initial tool construction, the mandatory native interpreter,
trusted birth observation, exact receipts and the five complete original host
owners. P5–P6 cover separately authorized Linux provisioning and actual worker
qualification, unless independently granted source-specific historical applicability
makes provisioning unnecessary. P7 records the selected scope and separate reviews.
Host-only completion leaves Linux blocked and cannot claim whole-runner completion.

The Linux manifest pins 14 new packages including QEMU 11.1.1 and three upgrades:
pcre2 10.47_1→10.48, glib 2.88.3→2.90.0 and xz 5.8.3→5.8.4. It also pins the Ubuntu
image and Linux uv wheel. These are metadata selections, not downloaded or installed
artifacts. Original host uv, the locked project environment and old kegs remain
unchanged. No unlisted upgrade, cleanup or source build is authorized by this plan.

## Independent plan review

Revision 1 SHA256:
`2006bf5e8c8eee1032aa4c89c61729e1165f18e683432b1ab2ddaeb65dbb3552`.
Its independent result was **REVISION_REQUIRED**, with zero Critical, six Important
and one Minor finding. Review SHA256:
`49546440bebb848749f667dc47a9c872336bd056f872bf732a821f84332d360c`.
The original plan and review remain preserved.

One bounded correction addresses isolated bootstrap importability, the P1 helper
dependency, the actual retained-fence/Git route, the explicit 60-second test-only
inner worker allocation, authorized changed-boot recovery and a finite P5
provisioning/observation envelope. It also identifies the initial stdlib direct-file
tool leaf before any C compilation. The changes preserve the approved architecture,
original test assertions, unknown orphan status and absent terminal receipt.

Revision 2 SHA256:
`0569970de33011abcd171b209a09c4f58c2f7df6fedc139df96d83b16cf79f3a`.
Companion manifest SHA256:
`b8c522b11b8038a3d2777f78719820840d346b3946df89a2a20ce108816b4fb2`.
Focused independent rereview returned **READY_FOR_OWNER_PLAN_APPROVAL**, with all
six Important findings and the Minor clarification closed for planning and no new
blocking issue. Review SHA256:
`b501f6ca3f6f502c0d1b5cb3a6d44aad69672d822a42787d53904a65820baba1`.
No runtime qualification was performed. Exact plans, review reports, author finding
disposition, metadata snapshots and checks are preserved under
`.novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-replacement-planning-20261124/`.

## Requirements and verification

This planning task covers master §§49/61–62 and the approved workflow plan's T0/T8/T9
route prerequisite. It preserves §§31–38, ADR-041 identity/native dependencies,
ADR-042 unrestricted memory and sequential finite supervision, ADR-043 logical-byte
and schema10 compatibility, and ADR-044 separate stages and outcomes. The plan maps
each approved design section to P0–P7. No application behavior, scientific gate or
accepted ADR changes. No tests were added or run; named future tests and native
controls are specified in the plan.

Documentation checks use these exact commands from the repository root:

```text
.venv/bin/python -B .novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-replacement-planning-20261124/validate_planning_docs.py
git diff --check
```

Both commands returned exit0. The validator reported **PASS**, checking YAML,
local links, whitespace, task structure, pinned package scope, approved design
identity and all 567 T7 source bytes/modes. Final results are recorded in
`documentation-validation.json` in the evidence directory. The historical444-case
T7 result remains bound to its original receipt; it was not rerun for planning.

## Remaining decisions and limitations

Named T8/T9 dependency readiness remains **BLOCKED** until actual qualification and
separate named readiness review. Runner implementation review and whole workflow
review remain **OPEN**; formal Phase8/Phase9/system acceptance remains **OPEN**.
T8 v3 native identity and T9 actual typed-failure proofs are still required after
their later implementation. The original 2100-second outer/1800-second saved-scale
operation proof and all original native inner allowances remain required.

AGENTS §2 and ADR-044 §2 require owner plan approval and explicit inline
`superpowers:executing-plans` authorization before runner implementation. Approval
must name host-only P0–P4 or include Linux P5–P6 and their concrete provisioning
changes. A real attended restart always requires separate authorization. No new
ADR decision is proposed.

AWS remains stopped and untouched. There were no paid/provider/search calls,
native tests, collection, builds, installations, executable downloads, VM runs,
restart, private DB/config/service changes or profile activation. Usage remains
136/169 with 33 unused and zero new submission authority. All existing work,
failed jobs, original responses and evidence remain preserved.

Changed tracked documentation comprises this receipt, the implementation plan,
its provisioning manifest, the later-approval addition to the design receipt and
both maintained status files. Existing application/test/runner code and approved
design bytes were not changed. Source reconciliation and review identity are
verified independently of the documentation commit identity.
