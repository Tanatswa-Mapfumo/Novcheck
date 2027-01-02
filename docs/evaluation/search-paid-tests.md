# The two paid tests of a better search: settings

Fixed on 2 January 2027, before any call. The marks stand in [read-titles-marks.md](read-titles-marks.md) and are not changed here. This page fixes how the calls of 1b and 3 are sent, and what happens where the marks are silent. Nothing is sent without the owner's card.

## Settings

| | 1b on Flash | 1b on Pro | 3 |
|---|---|---|---|
| Model | `deepseek-flash` | `deepseek-v4-pro` | `deepseek-v4-pro` |
| Thinking | on, low effort | on, low effort | on, low effort |
| Calls | 30: 15 lists in order 1, then in order 2 | the same | 6: three ideas, then once more |
| Most sent again by the transport | 4 | 4 | 2 |
| Longest answer | 32,768 tokens | 32,768 | 12,000 |
| Most it may cost, in dollars | 0.40 | 1.20 less what Flash cost | 0.10 |
| Expected, in dollars | about 0.20 | about 0.70 | about 0.06 |

Each test has its own record and permission, used once, off-peak only. A call is not sent if at its worst price it could pass the test's ceiling. A request is sent again once, after 20 seconds, when the connection, the time or a server error broke it, never after an answer.

## Rules

- **The sheets** of 1b are those of `read_titles_test.py`, letter for letter: the rules go as the instruction, the feature and the list as data. Code sends each list whole and knows which one it sent, so a wrong sheet name or last number in an answer changes nothing.
- **An answer of the model's that cannot be used** (no JSON, another form, cut off at the longest answer, no number of the list) is not asked for again. It names nothing for its part, and it is counted.
- **When the service gives no answer,** also not the second time, or a ceiling or the time ends the test, nothing more is sent. A run without all its answers decides nothing, so the result is "cannot tell" unless the other run already failed.
- **If the first run of 1b keeps 3 or fewer,** the test has failed and the second run is not sent.
- **Pro is asked** only if Flash was asked in full, or failed in its first run, and did not pass.
- **An answer from another model** than the one asked decides nothing.
- **Test 3, a named work is found** if a search in the titles at OpenAlex gives a work with the same words in the same order, up to the idea's cut-off date, with an abstract, and let through by the source guard. A subtitle may be missing on one side if four words or more are left. The first 20 titles of an answer count. Each title is looked up once; what OpenAlex refuses is not found, and a lost connection is tried again. The lookups are free and may need more than one day without a key.
- **The 7 in no list** are the known works that none of the saved answers holds, the follow-up round's included. If the script counts another number than 7, test 3 is not sent.

Answers stay in the private evidence folder. The screen shows counts, tokens and cost, and no title.
