# Changelog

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
