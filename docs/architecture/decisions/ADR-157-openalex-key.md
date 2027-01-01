# ADR-157: An optional OpenAlex key for live runs

- Status: **Proposed**. Built at 0 paid calls. It handles a secret, so it needs both reviews and the owner's card.
- Branch: `claude/v12-search-openalex-key`, on main d85e92d2.
- Selector: the file `openalex.env` beside the owner's protected `alpha.env`. Without the file nothing changes.
- Date: 1 January 2027.

## Context

Without a key OpenAlex allows 0.10 dollars of use a day for an internet address, and a search costs 0.001 dollars: about 100 searches. One run may send 24. A free key raises the allowance ten times, to 1 dollar a day ([authentication](https://help.openalex.org/api/authentication/), [prices](https://help.openalex.org/api/llm-quick-reference/), read 1 January 2027). The adapter can send a key, but the live run never gave it one.

## Decision

1. **The file.** One line, `OPENALEX_API_KEY=...`, in `.novelty-harness/alpha-private/openalex.env`, mode 600, owned by the user. Comment and blank lines are allowed. It is never in `alpha.env`, which refuses unknown names.
2. **Who reads it.** Only a marked live smoke run with the reference profile, before its first call (`web/openalex_key.py`). The kit reads it once before it makes the job, to refuse a wrong file, and the worker reads it again; if the two would read different places, the kit refuses. The browser service and every other run send no key.
3. **A wrong file stops.** A link, a pipe, a file others can read, another name, more than one line, or a file longer than 4,096 bytes, or a value that is not 12 to 200 letters, digits, "-" and "_" with at least one letter is refused (such a value reads the same everywhere, so it can be cut out of any answer). The kit refuses before it makes the job. The message never quotes the file. The run and the kit ask the same function whether a link stands on the way: the path with all links resolved must be the path as written. So a setup reached through a linked folder is refused, also an honest one, for example under /tmp on a Mac.
4. **Where the key goes.** Into the `Authorization: Bearer` header of requests to OpenAlex, which OpenAlex documents as equal to the `api_key` parameter. Never into an address. Crossref gets no key. Redirects are not followed.
5. **What is kept.** The HTTP layer registers the header's value as a secret with the first request and cuts it out of every answer before anything is stored. Request hashes do not hold headers, so ids are the same with and without a key. The run records `"openalex_key": "present"` in `run-settings.json`.
6. **A key that is refused.** If OpenAlex answers 401 or 403 to a request with the key, the run drops the key, sends that request once more without it, and goes on without a key. The refused request counts as one of the run's requests and stands in its attempts like any failed try; the second sending counts its tries from 1 again. The job then holds `openalex-key-refused.json` with the status and the kind of refusal, never the answer. Without a key a 401 or 403 is an error, as before.
7. **Pre-flight** adds the check `openalex_key_file` when the file is there. It looks at the file's kind, mode and owner only; a dry run reads no credential.
8. **`scripts/openalex_key_check.py`** sends one free request for the key's limits and prints the status and the numbers only.

## Risks

- **A refused key** (403 until its email address is confirmed) leaves the run with the daily allowance without a key, which may be used up. Run the check script before the first run with a key. It shows the daily allowance; whether OpenAlex answers 200 to a key it does not know is not documented.
- The real form of OpenAlex keys is not documented. If it holds other signs, the file is refused and this rule needs a change.
- The path is checked for links just after the file is opened, so a link that gives way to a real folder in the moment between is not noticed. Whoever can do that can already write where the key lies. The file itself is opened without following a link, and its owner, mode and size are read from the open file.
- A key is tied to an account, so OpenAlex can link the searches to it. Without one it sees the address.
- The approval record does not name the key. It is free and changes no limit of the run, but with it a search can succeed that would have been refused with 429, so two runs are only comparable if both had it or neither met the limit.
- If the file is removed between the kit's check and the start of the job, the run has no key, and `run-settings.json` says so by not naming one.

## Tests

- `tests/unit/web/test_openalex_key.py`: the file's rules; the key goes to OpenAlex alone and into no address, record, error or attempt, also when an answer repeats it; a refused key is dropped and the search goes on; only a marked run with the file sends it; a wrong file stops before any call.
- `tests/unit/web/test_kit_openalex_key.py`: pre-flight unchanged without the file; a paid run refused before anything is written.
- `tests/unit/test_openalex_key_check.py`: one request, numbers only.

## Review

Cloud review, round 1 (at 74cb84e8): CONFORMING WITH FINDINGS, minors only. Fixed: a key of digits or with signs could pass the redaction or be printed by the check script, only the start of a long file was checked, "sent" was recorded before anything was sent, and pre-flight did not look at the owner. Round 2 (at 1efa7d57): CONFORMING WITH FINDINGS, minors, fixed: a note that could not be written ended the run, a refusal with an unreadable limit header kept the key, and a batch hid the refused try. The Mac's review (at 98cc293d): CONFORMING WITH FINDINGS, four minors, fixed: links on the way to the file, one place for the kit and the job, the status in the refusal note, and only this provider's tries joined. Its second read (at ecee0596) found that ".." after a link hid the link from the run's check; closed. Added at the lead's suggestion: decision 6.
