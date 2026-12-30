# Changelog

## 2.2.0 (30 December 2026)

**Career Intelligence (Artemis Integration, MIT License)**
- Added `capabilities/career.py` (`CareerService`) and 5 SQLite tables (`career_profile`, `career_jobs`, `career_contacts`, `career_drafts`, `career_searches`):
  - Job Discovery across Greenhouse, Lever, Ashby, Remotive, Arbeitnow, and custom sources with duplicate removal and expiration detection.
  - Resume Intelligence (`import_resume`, `extract_resume_profile`, `match_job`) using JARVIS's approved-folder containment and document readers.
  - Company Research and Recruiter Discovery (public results only; pattern-guessed emails explicitly labelled `guessed_unverified`).
  - Cold Email Studio generating 3 editable variants (`professional`, `short_direct`, `technical_project`), PIN-approved sending (practice `.eml` outbox or Gmail SMTP via `keystore.save_named`), duplicate outreach prevention, and reply/bounce follow-up stopping.
- Added native **Career** tab in `ui/pages.js` and `ui/app.js`, plus voice/chat intents (`CAREER_DISCOVER`, `CAREER_MATCH`, `CAREER_COMPANY`, `CAREER_RECRUITERS`, `CAREER_EMAIL`, `CAREER_STATUS`, `CAREER_CONTINUE`).

**Voice Activation System**
- Added global Windows `Alt + M` (toggle monitoring) and `Alt + N` (hard stop) hotkeys in `capabilities/hotkey.py`.
- Added 2-minute active conversation window, self-TTS echo guard, interruption handling, `REPEAT_LAST`, and confirmed `CLOSE_JARVIS`.

## 2.1.0 (30 December 2026)

**Intelligence & Memory**
- Added 13-category request classification (`classify_category` in `brain/intents.py`).
- Implemented 3-layer memory in `memory.py` and `db.py`:
  - **Short-term memory** (`ShortTermMemory`): tracks recent turns, active files, projects, and apps per conversation.
  - **Long-term memory** (`Memory`): adds `category`, `confidence`, `last_accessed`, `access_count`, and relevance-scored retrieval.
  - **Episodic memory** (`EpisodicMemory` / `episodes` table): records structured task outcomes, completed/failed/pending steps, and related entities.
- Added `CONVERSATION_RECALL`, `FILE_METADATA`, and `SEARCH_PROJECT` intents and handlers.
- Upgraded `_resume_task` to resume unfinished multi-step tasks from the last verified checkpoint (skipping already-completed steps).
- Added lightweight Python syntax verification (`_verify_chat_reply`) for coding replies.
- Updated `ui/app.js` state labels (`RETRIEVING_MEMORY`), `ui/pages.js` + `settings.py` + `brain/gemini.py` for explicit local Ollama model options (`qwen3.5:4b`, `phi4-mini`, `qwen3-embedding:0.6b`) while keeping Gemini as the active cloud provider.
- Updated `capabilities/openjarvis.py` to detect user-installed `npm` in `%APPDATA%\npm` before falling back to system `PATH`.

## 2.0.0 (29 December 2026)

**New**
- Google Gemini is the only AI model. The LM Studio and Ollama connection is kept but switched off.
- Every private transfer shows the exact text and needs your PIN.
- `JARVIS.exe` runs from an extracted folder with speech recognition and the wake word included. It replaces the version 1 installer.
- A guided first start, a clear message when an approval expires, and a "Reset PIN" tool.
- `RUN_TESTS.bat` checks JARVIS on your own computer.

**Changed**
- There's no starting PIN. You choose one before anything can be approved.
- The Gemini key is kept in Windows Credential Manager.
- Speech recognition uses sherpa-onnx instead of faster-whisper. The wake word no longer needs its training packages.
- "Open budget notes" looks for a file when there's no app by that name.
- Task states match the Part 2 specification.

**Fixed: security**
- Secrets in requests, documents, windows and tables are removed everywhere, not only in logs.
- Background and Controlled mode, the OpenJarvis folder and removing private words need the PIN in the backend.
- `.git`, `.venv` and similar folders can't be reached directly. Files are checked again after opening.
- OpenJarvis isn't started if its files changed.
- A request to delete something is refused even while JARVIS is waiting for an answer to a question.
- File names and local requests are no longer passed to Gemini as background for your next question.
- Consent is tied to the model, secrets split between two pieces are caught, and a PIN typed into the chat is refused.
- Renamed shells, code hidden in project arguments, and buttons that replace or clear things are refused.
- A window that turns into a password page after you approve it isn't read.
- Unfinished "thinking" from a model can't appear in a reply.

**Fixed: reliability**
- Reading and searching large files no longer blocks the window. Two approvals can wait at once.
- An answer to a question returns to the task that asked.
- One unreadable process no longer stops an app launch.
- An app counts as open only when its own window or process is seen.
- The microphone has one owner, recovers from disconnection and closes cleanly.
- Fast speech is no longer cut short.
- The Microsoft files the wake word needs are included, for PCs that lack them.

## 1.0.0 (28 December 2026)
First version: assistant, apps, files, documents, projects, research, screen, voice, memory, PIN, approvals and the OpenJarvis button.
