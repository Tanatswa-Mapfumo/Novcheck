# Local verification route design and feasibility receipt

24 November 2026. The owner approved the independently reviewed
[revision2 design](../superpowers/specs/2026-11-24-private-alpha-local-verification-routes-design.md)
and bounded read-only feasibility planning. Its exact reviewed SHA256 is
0c895b80b51dd2fa606798ae69a0f99af4b8255db217d6c4d73b2cfde02d7de5;
that file's proposal-stage wording is preserved rather than changing approved bytes.
This receipt records the later decision. Installation, VM/native execution and
runner implementation remain unauthorized.

Independent architectural review of revision1 found blocked hash-seed and process
ownership/reaping assumptions. Both that draft and review remain preserved. Revision2
replaces them with an owned local VM lifetime and retains an explicit prerequisite:
a supported authoritative termination/observation mechanism after VM manager death.
Independent reviewa7f48480e53b5f3f79ac8bbf258043f6f314c41c9a75450e3b619d5d1400b44d
found it ready for a conditional owner design decision, not platform readiness.
The owner answered “Approve design and bounded read-only feasibility planning.”

The bounded first feasibility deliverable is complete with a supported negative
finding. Primary Apple lifecycle documentation and installed MacOSX26.2 SDK headers
establish normal queue-owned successful stop. This source set did not identify a
supported external incarnation-bound teardown/observation primitive after owner
SIGKILL. This is a scoped finding, not universal proof of absence. Hypervisor's
current-process destroy operation does not establish Virtualization's internal
ownership or a cross-process handle. PID/heartbeat loss or a durable fence cannot
substitute for affirmative guest cleanup.

Independent feasibility review
c99b44210ef73501c2c652fe0d39b97bfd8ab3d6a1424bb2d32c02c7e1248cd0
supports that conclusion. Its minor source correction is retained in a separate
addendum: hv.h declarations are x86_64-specific; arm64-selected Hypervisor.h and
hv_vm.h were independently inspected and hashed. They do not close the missing
Virtualization lifecycle contract. Unpinned XNU searches are search context only.
All original submitted documents/inventories remain unchanged.

Evidence lives under
`.novelty-harness/alpha-evidence/20261115/workflow-correction-execution/runner-design-20261124/`:
owner-design-and-feasibility-approval.json, independent-review.md,
independent-revision2-review.md, platform-feasibility.md,
feasibility-source-inventory.json, feasibility-arm64-source-addendum.json,
independent-feasibility-review.md and feasibility-stage-result.json.
Documentation checks confirm exact hashes, source inventory, references, YAML,
whitespace and preservation. No tests/collection/builds/installations/provisioning,
VM/native experiments, provider calls, AWS contact or messages to others occurred
for this separate design/feasibility task.

The bounded planning deliverable is complete; the platform prerequisite and T8/T9
dependency readiness remain BLOCKED. Do not approve/write an implementation plan
around a guessed lifecycle primitive. Any changed architecture/proof contract needs
its own review and owner decision. Approved T6/T7 application work continues on the
existing guarded route. Whole implementation review and formal acceptance remain
OPEN; original scientific/native/Linux gates and all evidence are preserved.

Primary-source corroboration found after the independent feasibility review:
[Apple DTS response](https://developer.apple.com/forums/thread/850709) states that
VM cleanup after a hosting-app crash has no guaranteed timeline and no public
replacement-host handle for confirming complete guest termination. This supports
the bounded negative finding; the forum question names a different OS version,
so it is not an experiment or exact-host qualification. The original review,
source inventory and separate author corroboration note remain preserved. The
approved design bytes/hash are unchanged.
