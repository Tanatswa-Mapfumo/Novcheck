# ADR-104: live_smoke can run an idea from a file

Status: **Accepted**. Owner card cmsg_013vPvbKqECnSwXDG4Wp1FhmJGYSp8DJVMvaM1oyAr9x6S answered 2026-12-27T07:10:27Z, "Done, adopt everything in it" ("After the Mac's review: wider search, clearer report, your own idea as input, report written free after a run, one resend after a dropped connection, three kinds of slip recorded. Nothing paid now."); merged on main as part of claude/v10-adopt-plus a7bb8f8a (merge 556561c), reached via GitHub per Tanatswa's typed choice of 27 Dec 15:02-15:04Z. Mac review 27 Dec (v8-idea-file ec5cde14): CONFORMING WITH FINDINGS (65 passed). Record names sha256 and as_of; no idea text in records; reference idea stays default; file re-read and refused if changed. Minor: no test of the changed-after-preflight refusal; evidence copy holds the idea text (as the ADR says). The owner's own idea file must live in an ignored folder. Earlier status: Status: Proposed (27 Dec 2026, cloud). Rides on the card of the run that uses it.

## Context

scripts/live_smoke.py submits only the built-in reference idea (REFERENCE_IDEA, pinned by REFERENCE_IDEA_SHA256), and validate_approval requires the approval record's input_sha256 to equal that pin. A confirming run on a new, detailed idea therefore cannot start.

## Decision

- New optional flags --idea-file PATH and --as-of YYYY-MM-DD, given together.
- The file is read as bytes: at most 32,000 bytes (the submission limit), valid UTF-8, not blank. Its exact text is submitted. The as-of date may not be in the future.
- The approval record must name the file's sha256 under input_sha256 and the date under as_of. A reference-idea record cannot be used for a file, and the reverse also fails.
- Preflight records only the hash, the byte size and the date, never the text. Before submitting, the paid run reads the file again and refuses if its hash changed since preflight.
- Without the flags nothing changes: the reference idea stays the default, stays pinned and is still checked, and the record needs no as_of.

No validator, guard, limit or request-format change. Every other approval-record check is unchanged: cap, deadline, overall cap, prior calls, prices and permissions.

## Limits

- The job folder that the kit copies into the evidence folder contains the submitted idea, as it always has for the reference idea. The evidence folder stays on the Mac, under alpha-evidence.
- The kit's recorded fixtures and answer keys exist only for the reference idea. A file idea is checked live only.

## Tests

tests/unit/web/test_live_smoke_kit.py covers:
- the reference default when no file is given;
- the exact text and hash of a file;
- refusals for no date, a blank file, an oversized file and a future date;
- the approval record naming the hash and date, both ways round;
- preflight recording only the hash, size and date, never the text;
- refusal of an unreadable or undated file.

## Independent review (27 Dec, cloud)

CONFORMING WITH FINDINGS, with no bypass and no leak of the idea text. All five findings are fixed:
- --as-of must be in canonical YYYY-MM-DD form;
- a record that names as_of must match the run's date, so a record for a file holding the reference text cannot authorise a reference run;
- the submission reservation names the file's hash and date;
- the comment is corrected;
- the file is read only up to the limit plus one byte.
