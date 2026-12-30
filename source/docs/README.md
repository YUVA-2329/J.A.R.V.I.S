# JARVIS 2.0

A personal assistant for Windows. You type or say what you need, and JARVIS answers questions, opens your apps, finds and reads your files, runs your projects, researches the web and explains windows on screen.

**Works on:** 64-bit Windows 10 (version 1809 or newer) and Windows 11. No account, no login, no administrator rights. Mac and Linux can run it from source with fewer features.

## Start in five steps

1. **Extract the whole ZIP** to a normal folder, such as `Documents\JARVIS`. Don't run it from inside the ZIP.
2. **Open `JARVIS.exe`.** Windows may say "Windows protected your PC", because the program isn't signed with a paid certificate. Choose **More info**, then **Run anyway**.
3. **Choose your PIN.** 4 to 12 digits. JARVIS has no built-in PIN.
4. **Connect Gemini.** Make a new key at https://aistudio.google.com/apikey and paste it into JARVIS, nowhere else. If a key was ever shared in a chat, email or screenshot, delete it there first.
5. **Approve a folder** that JARVIS may search, then try your voice.

Then add your programs in **Applications > Find installed**, and ask: "Explain what a binary search is", "Open Notepad", "Find my latest notes".

## What it does

| | |
|---|---|
| Talk | Say "Hey JARVIS" or press the microphone. Speech becomes text on your computer. |
| Ask | Google Gemini answers. It's the only AI model JARVIS uses. |
| Apps | Opens apps you've added, and checks that the window really appeared. |
| Files | Finds, reads, summarises, compares and answers questions about PDF, Word, Excel, PowerPoint, CSV, text and code files in approved folders. |
| Projects | Runs projects you've registered, exactly as you saved them, and stops them. |
| Web | Researches a question and shows its sources. |
| Screen | Reads the text of the window in front, after you approve. It reads text; it doesn't understand pictures. |

## Your safety

- **JARVIS can't delete files.** There is no delete feature to switch on.
- **It can't run commands or scripts,** only apps and projects you added with your PIN.
- **Documents, window text, file names and memories go to Google only after you see the exact text and enter your PIN, every time.** Passwords and keys it recognises are removed first.
- **What you type or say to JARVIS does go to Google** when it needs the AI, with recognised passwords and keys removed.
- Recordings never leave your computer and aren't saved.

Read [SECURITY.md](SECURITY.md) and [PRIVACY.md](PRIVACY.md) for the detail.

## Local AI (later)

Running a model on your own computer (Qwen through LM Studio) is **switched off** in this version. The code is kept in `source/jarvis_app/brain/local_llm.py` and nothing uses it.

## Known limits

- This version was tested on Linux and with Wine, which runs Windows programs on Linux. **It still needs one check on a real Windows PC and one with your real Gemini key.** `RUN_TESTS.bat` does both. See [TEST_REPORT.md](TEST_REPORT.md).
- The "Hey JARVIS" wake word model is free for **non-commercial use only**. The microphone button has no such limit.
- Speech recognition is set up for English. Other languages need an extra download on the Voice screen.
- Redaction catches known shapes of passwords and keys. It can miss unusual ones, so read the preview before you approve.
- Text files are read up to 5 million characters. Scanned PDFs can't be read.
- Some programs hide their buttons and text from Windows, so JARVIS can't read or click them.
- Data Intelligence isn't part of this version.

## What's in the folder

| | |
|---|---|
| `JARVIS.exe` | The app |
| `START_JARVIS.bat` | The same thing, for a shortcut |
| `Reset PIN.bat` | For a forgotten PIN. Also withdraws everything the PIN protected. |
| `RUN_TESTS.bat` | Checks JARVIS on your computer and writes a report |
| `runtime`, `voice` | Python, its packages and the speech models |
| `source` | All source code, tests and build scripts |
| `documentation`, `specifications`, `evidence`, `licences`, `configuration` | Guides, the original requirements, test evidence, licences and a key-file example |

Your settings are kept separately in `%LOCALAPPDATA%\JARVIS`, so you can replace this folder with a newer version. If you installed version 1, uninstall it from Windows Settings; your data stays.

## Run from source, test and build

```
python -m venv .venv
.venv\Scripts\pip install --require-hashes -r requirements-voice.lock     (Windows, Python 3.12)
.venv\Scripts\python -m jarvis_app
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
.venv\Scripts\python tests\e2e\run_e2e.py
```

On Mac or Linux: `./setup.sh`, then `./jarvis.sh`. The Windows release is built on Linux or WSL with `packaging/build.sh`; see [ARCHITECTURE.md](ARCHITECTURE.md#packaging).

Version 2.0.0. The exact build is in `VERSION.txt`, and changes are in [CHANGELOG.md](CHANGELOG.md).
