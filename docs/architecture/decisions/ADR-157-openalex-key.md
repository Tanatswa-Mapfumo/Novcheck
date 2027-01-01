# ADR-157: An optional OpenAlex key for live runs

- Status: **Proposed**. Built at 0 paid calls. It handles a secret, so it needs both reviews and the owner's card.
- Branch: `claude/v12-search-openalex-key`, on main d85e92d2.
- Selector: the file `openalex.env` beside the owner's protected `alpha.env`. Without the file nothing changes.
- Date: 1 January 2027.

## Context

Without a key OpenAlex allows 0.10 dollars of use a day for an internet address, and a search costs 0.001 dollars: about 100 searches. One run may send 24. A free key raises the allowance ten times, to 1 dollar a day ([authentication](https://help.openalex.org/api/authentication/), [prices](https://help.openalex.org/api/llm-quick-reference/), read 1 January 2027). The adapter can send a key, but the live run never gave it one.

## Decision

1. **The file.** One line, `OPENALEX_API_KEY=...`, in `.novelty-harness/alpha-private/openalex.env`, mode 600, owned by the user. Comment and blank lines are allowed. It is never in `alpha.env`, which refuses unknown names.
2. **Who reads it.** Only a marked live smoke run with the reference profile, once, before its first call (`web/openalex_key.py`). The browser service and every other run send no key.
3. **A wrong file stops.** A link, a pipe, a file others can read, another name, more than one line, or a value that is not 12 to 200 plain characters is refused. The kit refuses before it makes the job. The message never quotes the file.
4. **Where the key goes.** Into the `Authorization: Bearer` header of requests to OpenAlex, which OpenAlex documents as equal to the `api_key` parameter. Never into an address. Crossref gets no key. Redirects are not followed.
5. **What is kept.** The HTTP layer registers the header's value as a secret with the first request and cuts it out of every answer before anything is stored. Request hashes do not hold headers, so ids are the same with and without a key. The run records `"openalex_key": "sent"` in `run-settings.json`.
6. **Pre-flight** adds the check `openalex_key_file` when the file is there. It looks at the file's kind and mode only; a dry run reads no credential.
7. **`scripts/openalex_key_check.py`** sends one free request for the key's limits and prints the status and the numbers only.

## Risks

- **A key OpenAlex refuses** (403 until its email address is confirmed) fails every OpenAlex search of a run, after model calls were paid. Run the check script before the first run with a key.
- A key is tied to an account, so OpenAlex can link the searches to it. Without one it sees the address.
- The approval record does not name the key. It is free and changes no limit of the run, but with it a search can succeed that would have been refused with 429, so two runs are only comparable if both had it or neither met the limit.
- A key that is also an ordinary word would be cut out of answers; the least length of 12 makes that unlikely.

## Tests

- `tests/unit/web/test_openalex_key.py`: the file's rules; the key goes to OpenAlex alone and into no address, record, error or attempt, also when an answer repeats it; only a marked run with the file sends it; a wrong file stops before any call.
- `tests/unit/web/test_kit_openalex_key.py`: pre-flight unchanged without the file; a paid run refused before anything is written.
- `tests/unit/test_openalex_key_check.py`: one request, numbers only.
