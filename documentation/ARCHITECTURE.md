# Architecture

```
 JARVIS.exe  ── hosts ──►  runtime\python312.dll
     │
     ▼
 Desktop window (WebView2) ── token, 127.0.0.1 ──►  Local server (server.py, FastAPI)
 ui/index.html, app.js, pages.js  ◄── live events ──      │
                                                          ▼
                                        Orchestrator (brain/orchestrator.py)
                               rules first (brain/intents.py), then Gemini if needed
                                       │                                │
                    ┌──────────────────┴───────────┐                    ▼
                    ▼                              ▼            Gateway (security/gateway.py)
        Capabilities (capabilities/)      Security (security/)   redact ► consent ► send
        apps, files, documents, projects  policy, containment,          │
        research, screen, voice, system   approvals, PIN, keystore      ▼
        career (Artemis MIT integration)                                Gemini (brain/gemini.py)
                    └──────────► SQLite (db.py) ◄──┘
```

The interface is plain JavaScript with no build step.

## A request
`RECEIVED ► CLASSIFYING ► PLANNING ► VALIDATING ► [NEEDS_CLARIFICATION] ► [NEEDS_APPROVAL / PIN_REQUIRED ► APPROVED] ► EXECUTING ► VERIFYING ►` one of `COMPLETED, PARTIALLY_COMPLETED, FAILED, BLOCKED_BY_POLICY, CANCELLED, TIMED_OUT`.

1. Refused requests (deletion, scripts, secrets, skipping the PIN) stop first.
2. Fixed rules recognise common commands without the AI. Otherwise Gemini proposes steps from a closed list, and `clean_params` strips anything it may not supply.
3. Each step is checked, approved if needed, done and verified. A failed step stops the rest.
4. A question to you keeps the same task waiting. Your answer goes back to that task, for up to 2 minutes.

`tasks.py` holds the allowed moves. Tasks interrupted by a crash are reported as interrupted at the next start.

## Voice
One thread owns the microphone. `STOPPED ► STARTING ► STANDBY ► WAKE_DETECTED ► LISTENING ► TRANSCRIBING ► THINKING ► … ► SPEAKING ► RETURNING_TO_STANDBY ► STANDBY`, with `ERROR` and `SHUTTING_DOWN`.

- Wake word: openWakeWord's ONNX models, run directly by `capabilities/wake.py`.
- Speech to text: Whisper base.en (int8) through sherpa-onnx, on the processor.
- Speaking: Windows voices (SAPI), one reply at a time on its own thread. The wake word is ignored while JARVIS speaks.
- If the device disappears, it retries a few times, then says so.

## Sending to Gemini
`Segment(source, text)` list ► redact ► check consent for private sources ► `Gemini.stream`. The provider uses Google's REST API (`v1beta`, `streamGenerateContent`) with the key in a header, a fixed address, no redirects, time limits, and at most two retries for temporary faults. There is no fallback to another provider.

## Approvals
`approve(action, target)` stores a fingerprint of the exact target and shows it. The answer must carry the same fingerprint and, where needed, the PIN. Just before acting, the target is computed again and compared. States: pending, checking, granted, refused, expired, used.

## Files
`containment.resolve` (real path, part-by-part comparison, closed folders and names) ► `read_bytes` (checks the open handle's real path) ► parser. Opening goes through a separate check of type and first bytes.

## Starting an app
Snapshot of what's running ► compare SHA-256 ► start without a shell ► watch for the process, a handoff to another process, and a new window. Results: `APPLICATION_READY`, `APPLICATION_RUNNING`, `LAUNCH_FAILED` or `VERIFICATION_TIMEOUT`.

## Security log
`db.audit` adds an entry containing the hash of the previous one. `db.audit_intact` checks the chain.

## Errors
Every expected problem is a `JarvisError` with plain words and a code (`PROVIDER_OFFLINE`, `AUTH_PIN_LOCKED`, `FILE_NOT_FOUND`…). Anything unexpected is logged with secrets removed, shown as a general message, and leaves JARVIS usable.

## Threads
The server runs on one event loop. Slow work goes to a bounded pool (`workers.py`, 2 to 6 threads, 16 waiting), with a small separate pool for quick checks so the window keeps answering during long work. Files are read up to 5 million characters. Reading a 5 MB file delayed the window by about 0.1 seconds in tests. Microphone and speech have a thread each. Everything stops within seconds of closing the window.

## Data
SQLite in the data folder, upgraded in place from version 1. Conversations, tasks, events, episodes, folders, apps, projects, memories (with category, confidence, last_accessed, access_count), research, settings and the security log. Approvals are kept only in memory, so none survives a restart.

## Packaging
`packaging/build.sh <output> <voice folder>` builds the Windows release on Linux or WSL:

1. A standalone Windows Python 3.12, without the parts JARVIS doesn't use.
2. Packages from `requirements-voice.lock`, checked by hash, then every file checked against its publisher's list.
3. Two Microsoft C++ runtime files that the wake word engine needs.
4. JARVIS, the voice models (checked by SHA-256) and `JARVIS.exe`.

`JARVIS.exe` (`packaging/launcher/jarvis.c`) is a real program: it loads the bundled Python into its own process and starts JARVIS in isolated mode, so other Python installations and settings on the computer have no effect.

## Local models later
`brain/local_llm.py` keeps the tested LM Studio client with `ACTIVE = False`, and nothing imports it. To add it: give it the same methods as `brain/gemini.py` (`health`, `complete`, `stream`, `check`), pass it to `Gateway`, and let the consent box name it as the destination. Keep the gateway as the only way in.

## Adding a capability
Add an intent and its allowed parameters (`brain/intents.py`), a handler that calls `approve` for anything risky and verifies the result (`brain/orchestrator.py`), and tests for the normal case, refusal and failure.
