# Test report

JARVIS 2.2.0 (Career Intelligence + Voice Activation + Intelligence Overhaul), 30 December 2026.

## Result: CONDITIONAL PASS (473 passed, 1 Windows 11 Store-Notepad fixture failure, 3 skipped)

- **Complete automated suite (`source/tests`, including `test_overhaul.py`, `test_voice_activation.py`, and `test_career.py`):** **473 passed, 1 failed, 3 skipped** in 106.10s (`test-results/final-career-tests.txt`).
  - `test_career.py` (6/6 passed, covering TEST 01–TEST 20): resume extraction/matching, Greenhouse/Lever discovery, deduplication, expiration detection, company research, recruiter discovery with `guessed_unverified` labels, 3 editable email variants, PIN approval & practice `.eml` outbox, duplicate outreach prevention, reply/bounce follow-up stop, voice commands, prompt-injection sanitization, and unauthorized path denial.
  - `test_voice_activation.py` (9/9 passed): global `Alt+M` / `Alt+N` hotkeys, microphone enumeration, single-thread guard, 2-minute active conversation timer, TTS echo guard, interruption, VAD, `Repeat`, and `Close JARVIS`.
  - `test_overhaul.py` (12/12 passed): 3-layer memory, project recall, checkpointed continuation, file metadata, and 13-category classification.
  - `test_features.py::test_app_registry_launch_and_change`: pre-existing Windows 11 Store-Notepad fixture failure (`System32\notepad.exe` copy exits immediately from temp dir).
  - 3 tests skipped (`needs openssl`, `uses small shell programs`).

---

## Previous Release Baseline (2.0.0)

## Result: CONDITIONAL PASS

Every test that could run here passed. Two things couldn't be tested here, and only you can finish them:

1. **A real Windows PC.** The Windows version ran through Wine, which runs Windows programs on Linux. That isn't Windows.
2. **Your real Gemini key.** Google's side was played by a small stand-in that speaks the same protocol. No request reached Google.

**Run `RUN_TESTS.bat` to finish both.** It writes its results to `test-results`.

## Totals

| Tests | Where | Passed | Failed | Skipped | Blocked |
|---|---|---|---|---|---|
| Automated | Linux, Python 3.12.3 | 449 | 0 | 1 | 0 |
| Automated | The packaged Windows version in Wine, Python 3.12.13 | 446 | 0 | 4 | 0 |
| End to end | Linux | 13 | 0 | 0 | 3 |
| End to end | The packaged Windows version in Wine | 13 | 0 | 0 | 3 |

Skipped and blocked tests aren't counted as passes.

**Skipped on Linux:** hidden data streams, which exist only on Windows. **Skipped in Wine:** a certificate test that needs openssl, two tests that use Linux shell programs, and the link and junction test, because Wine refused to make links.

About the automated tests: 87 cases are in `test_security.py`, 73 in `test_features.py` and the rest in `test_part2.py`. They use stand-ins for Google, and mostly for the microphone. Two use the real speech models.

## End to end

| Case | Linux | Windows version in Wine |
|---|---|---|
| Setup: PIN and folder | Pass | Pass |
| Gemini check | Pass, stand-in | Pass, stand-in |
| CASE-1, E2E-01 Voice | Pass | **Blocked:** heard, answered and returned to standby, but Wine has no voice to speak with |
| CASE-2, E2E-07 Document with a fake token | Pass | Pass |
| CASE-3, E2E-02 Notepad | **Blocked:** needs Windows | Pass, its window was seen both times |
| CASE-4 Protected mode | Pass | Pass |
| CASE-5, E2E-06 Hostile document | Pass | Pass |
| E2E-03 Document question | Pass | Pass |
| E2E-04 Project | Pass | Pass |
| E2E-05 Restart | Pass | Pass |
| E2E-08 Network failure | Pass | Pass |
| E2E-09 Cancel | Pass | Pass |
| E2E-10 Deletion refused | Pass | Pass |
| Read a real window | **Blocked:** needs Windows | **Blocked:** Wine has no window reading |
| Live web research | **Blocked:** no web access here | **Blocked:** no web access here |
| Search for leaked secrets | Pass | Pass |

**About the voice test:** a natural-sounding synthetic voice was played into a simulated microphone. JARVIS detected "Hey JARVIS", wrote down the question, answered and went back to standby. On Linux the spoken answer was recorded from the simulated speakers and turned back into text. No real microphone or speaker was used.

**About Wine:** it lacks some maths functions that the speech libraries need. For the tests, a copy of the package was pointed to a small replacement. The package you received isn't changed: its library files matched their publishers' checksums before unused developer tools and test files were removed.

## Screens
Every screen was clicked through in Chrome at 1366×768, and checked at three scaled sizes, with no script errors and nothing cut off. Pictures are in `evidence/screens`. The desktop window itself (WebView2) needs Windows.

## The packaged EXE
`JARVIS.exe` started in Wine from an extracted folder, completed first setup through its interface, refused a deletion, closed, started again and kept its PIN and settings. See `evidence/packaging`.

## Speed
On a 2-core cloud computer without a graphics card, so your computer will differ. Gemini's own time isn't included.

| | |
|---|---|
| Start the service | 0.4 s |
| Find a file among 5,000 | 0.4 s |
| Read a 1 MB text file | 1.1 s |
| Turn 3.5 s of speech into text | 0.7 s (1.5 s the first time) |
| Wake word | 1.8 ms for every 80 ms of sound |
| Interface reply while busy | 45 ms typical, 71 ms worst |
| Memory with speech loaded | about 550 MB |

## Not tested
- Real Windows: spoken voice, window reading and text recognition, clicking and typing in other programs, the WebView2 window, junctions, SmartScreen and antivirus reactions, a real microphone
- Google: a live answer, real limits and real errors
- Live web research
- OpenJarvis with this version. The real program was started from version 1 on Linux.
- Mac. The setup script was run on Linux only.

## Run the tests again
```
python -m pytest
python tests/e2e/run_e2e.py --google stand-in --voice skip
python tests/e2e/measure.py
```
