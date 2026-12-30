# JARVIS Part 2: independent final audit

**Auditor:** a separate Claude agent that didn't build JARVIS and started with no knowledge of how it was built. It read the code and attacked it with its own scripts. It isn't a human or an outside security firm.
**Date:** 29 December 2026
**Rounds:** three. Commits `7913b09`, `ff4085c` and `0835315`.
**Release:** 2.0.0, code at commit `8836401`
**Windows environment:** Wine only. No real Windows PC.

## Verdict: CONDITIONAL PASS

The auditor's last verdict was CONDITIONAL PASS with one fix required before release (F1 below). The builder made that fix and tested it. **The auditor didn't review the final fixes**, so they're the builder's own check. No Critical finding was ever open.

The remaining condition is yours: run `RUN_TESTS.bat` on a real Windows PC with a real Gemini key.

## What the auditor found

| Round | Severity | Finding | Now |
|---|---|---|---|
| 1 | High | File names and local requests went to Gemini as background for the next question, without consent | Fixed. A second route, "continue the previous task", was found in round 2 and fixed. Confirmed in round 3. |
| 1 | Medium | Renamed shells, and code hidden in arguments, could be registered | Fixed, confirmed in round 3 |
| 1 | Medium | Buttons such as Replace, Trash and Clear could be pressed after approval | Fixed for a long list of words. Unusual labels remain a limit. |
| 1 | Medium | Large files froze the window for up to 15 seconds | Fixed, 0.18 seconds at worst in round 2 |
| 1 | Medium | A window that turned into a password page after approval was still read on this computer | Fixed, confirmed |
| 1 | Medium | Some secrets were stored unmasked in task records and project output | Fixed. See the last line of this table. |
| 1 | Medium | A PIN typed into the chat was sent to Gemini | Fixed for ordinary slips. See the limits below. |
| 1 | Low | 13 smaller points | Fixed or listed below |
| 2 | High | The test launcher would have failed on an ordinary Windows PC | Fixed, confirmed |
| 2 | Medium | When two approvals waited, the second disappeared | Fixed, confirmed |
| 2 | Medium | Rows of years and amounts were hidden as ID numbers | Fixed, confirmed |
| 3 | Medium | F1: a card number beside a comma wasn't hidden | Fixed after the audit. The auditor's own script now shows it hidden. |
| 3 | Low | F2: late output from a project's helper stayed unmasked | Fixed after the audit |
| 3 | Low | F3: "Yes" was allowed when a delete question was inside a list, link or button | Fixed after the audit |

Each fix has its own test in `source/tests/test_part2.py`.

## What held against every attack
PIN checks and lockout, approval replay and swapping, the local server's token, folder escapes, consent for document text, instructions hidden in documents, and addresses inside a home network. No code that deletes, moves or renames a user's file was found.

## No-deletion check
There's no delete, move or rename call for user files in the program, and no route or button for it. The only files JARVIS writes are its own data, logs, models and key. An app or project you approve can still delete files itself.

## Package check (round 3)
The installed program matched the source. No key, PIN, log, database or `.env` was found. Licences were present, with the non-commercial wake word notice.

## Accepted limits
- An API key cut exactly in half across two separate messages isn't hidden.
- A PIN inside a longer sentence isn't hidden until the PIN has been used once since JARVIS started. A 4 or 5 digit PIN there is never hidden.
- If the database can't be written at all, a task can stay marked as running until the next start.
- JARVIS checks OpenJarvis's main files for changes, not all of them.
- Turning the microphone off while a finished recording is being written down can take a few seconds.
- Project arguments can still name another npm package. They're shown to you and need your PIN.

## Not verified by the audit
Real Windows, live Gemini, live web research and a real microphone. The auditor checked the interface's code but didn't use it in a browser; the builder did.
