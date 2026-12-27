# ADR-104: live_smoke can run an idea from a file

Status: Proposed (27 Dec 2026, cloud). Rides on the card of the run that uses it.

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
