# Novcheck private local alpha

This release runs on macOS and binds only to `127.0.0.1:8765`. AWS remains stopped.
Comprehensive Phase8/Phase9/system acceptance is open. The remaining pre-implementation
prerequisite campaign was deferred by the user's explicit 16 November decision; it has
not been relabelled as passed.

**Live proof is incomplete.** Twenty-six failed jobs are preserved, using 136 actual
model dispatch attempts overall. The shared limit remains 169 overall, leaving
33 unused calls. The fresh Novcheck harness assessment passed normalization, sufficiency and both
independent decompositions, then failed reconciliation after seven calls. No research
or novelty verdict completed. Its returned unaccepted graphs would require54or72
Phase7first-pass calls alone, exceeding33unused capacity. Reliable reconciliation,
contribution granularity and call scaling need review before more paid testing. See
[the fresh trial receipt](development/private-alpha-novcheck-harness-retrial-2026-11-20.md).
No further submission is authorized.
The approved output ceiling remains 32,768 tokens per call; the ordinary default
is 8,192. The 30-minute deadline and all native scientific checks remain enforced.
Development evidence covers348distinct cases across28owners. The recorded
production workflow passed actual research dispatch, native freeze/report acceptance,
authoritative reload and all three exports. No accepted paid live report exists.
Paid work remains stopped pending a further submission decision.

The original recorded workflow took26minutes12seconds, producing approximately
203MBJSON,177MBYAML and6.4MBMarkdown. Report size and latency remain severe alpha
limitations. Later lossless YAML optimization reduced the profiled saved-report reload
from446.9to182.8seconds; complete live workflow latency remains unproven within30minutes.

From this checkout, start the server with:

```sh
.venv/bin/python -B -m novelty_harness.web --config .novelty-harness/alpha-private/alpha.env
```

Open <http://127.0.0.1:8765>. Sign in with the separate workspace password in the
protected local configuration. Never paste the API key or password into chat. The file
is ignored by Git and must remain readable only by its owner (mode `0600`). To configure
a different protected file interactively, use `python -m novelty_harness.web.configure`.
Its default location is `~/.config/novcheck/alpha.env`; pass that path with `--config`.
For this local setup, the generated workspace password is also available in
`.novelty-harness/alpha-private/workspace-password.txt`. Open it locally; it contains
only the browser password, and must remain mode `0600`.

Enter an idea, choose the assessment date and explicitly consent to sending it to
DeepSeek and configured research services. One assessment runs at a time. Closing the
browser does not cancel it. The page shows actual native stages; it never invents a
completion percentage. After native report acceptance/export and worker cleanup,
Markdown, JSON and YAML download links appear. A failed or interrupted run has no
completed-report downloads.
The browser keeps a separate job recovery proof in its session storage. After server
restart or re-login, it sends that proof in an authenticated, CSRF-protected request;
the job ID alone never grants access. Keep that tab's session storage to recover its
job. Clearing it removes browser recovery access; the files remain on disk.

The release uses OpenAlex and Crossref. Provider abstracts remain abstract-only;
metadata and missing evidence families remain limited or unsearched. This is not an
exhaustive web, patent or full-text search. Default per-assessment limits are 60 actual
model attempts and 8,192 output tokens
per call. The explicitly approved trial profile permits 32,768 output tokens, with
33 calls of unused capacity within the 169-overall limit; no new submission is authorized. Research limits remain 24 research HTTP attempts
including retries, 12 retrieved
documents, one deep round, and a supervised 30-minute assessment deadline.

The protected configuration's sibling `data/jobs/` directory contains original inputs,
preparation artifacts, actual attempt journals, native run artifacts and supervision
receipts. Preserve these when diagnosing failures. A reserved attempt whose response
was lost remains counted; no token usage or cost is invented. Native reports can be
unassessable when evidence is insufficient.

Press Ctrl-C in the server terminal to stop the web server. Restart with the same
command. An existing assessment retains its independent supervisor and admission lock;
restart marks unfinished browser status interrupted until the real worker updates it.
Never delete `execution.blocked` merely to admit another job: it records unconfirmed
cleanup and needs investigation. Linux production startup fails closed pending its
separate supervisor qualification.

For an independently authorized remote Mac, a local SSH tunnel would be:

```sh
ssh -N -L 8765:127.0.0.1:8765 USER@YOUR_MAC
```

No SSH connection or public hosting is needed for this local checkout, and this command
does not authorize reconnecting to AWS.
