# User guide

## Start and stop
Open `JARVIS.exe`. The first time, five short steps set your PIN, Gemini key, folders and voice. Close the window to stop JARVIS completely, including the microphone.

**Esc** stops everything at once: speaking, recording and the current task.

## Talk to JARVIS
- **Microphone button:** press it, speak, stop. Your words appear in the box so you can check them, then press Enter.
- **"Hey JARVIS":** switch it on in **Voice**. Say "Hey JARVIS", wait for "Recording" in the top bar, then speak. JARVIS answers and goes back to waiting.

The top bar always shows whether the microphone is on. To turn it off, switch off "Listen for Hey JARVIS". To silence the voice, press the speaker button.

## Ask questions
Type anything: "Explain what an API is", "Write a polite reply to this…". You can follow up: "make it shorter".

## Open an app
First add it once: **Applications > Find installed**, tick the apps, enter your PIN. Then say "Open Notepad". JARVIS tells you what it saw: "is open" (its window appeared), "is running" (it started, but no new window was seen), or that it couldn't confirm it.

If an app was updated, JARVIS asks you to approve the new version.

## Find and read files
Approve a folder in **Folders** first. Then:
- "Find my latest notes", "find budget.xlsx"
- "Open budget 2026.xlsx"
- "Read hosting contract.pdf"
- "Summarise hosting contract.pdf", then "When does it end?" with **Ask about it**

Summaries and questions use Gemini, so JARVIS shows you the exact text first.

If several files match, JARVIS asks which one. Answer "the second one", or click it.

## Approve sending something to Google
The box shows **what**, **why**, **where it goes**, how many secrets were removed, and **exactly what will be sent**. Read it, enter your PIN and press **Send once**. It covers that one request. **Don't allow** sends nothing, and JARVIS shows what it can without the AI. The box closes itself after 5 minutes.

## Run a project
**Projects > Find projects > Review**. Check the program and its arguments, then save with your PIN. Say "Run Ghost Hunter project". JARVIS asks each time, checks that the project answers, and can stop it again.

Only register projects you trust. A project runs with your rights and can do anything you can.

## Research the web
"Research the latest version of Python." The answer lists its sources with dates. Your question goes to a search engine.

## Explain what's on screen
Click the window you want, come back to JARVIS and choose **Explain screen**. You approve twice: once to read the window here, and once, with your PIN, to send its text to Gemini. JARVIS refuses windows it recognises as password managers or sign-in pages. It can't recognise every one, so check which window it names.

## Modes
| Mode | What happens |
|---|---|
| Normal | Answers and safe actions |
| Dry run | Says what it would do and does nothing |
| Guide | Shows you where to click |
| Background | Presses buttons in other windows without moving your pointer, and asks each time |
| Controlled | Can also use your pointer and keyboard, and asks each time |

Background and Controlled need your PIN.

## Your PIN
You need it to send private text, run a project, add folders or apps, change the Gemini key and turn on Background or Controlled mode. Five wrong tries lock it for 5 minutes, then 10, 20 and so on, up to a day. Six or more mixed digits is much safer than a short or repeated one.

Forgot it? Close JARVIS and open **Reset PIN.bat**. It also forgets your approved folders, apps, project settings and Gemini key. Your files, conversations and memories stay.

## Memory
"Remember that I prefer short answers." Memories stay on this computer. If one would help an answer, JARVIS asks before sending it.

## What JARVIS refuses
- Deleting files: "I can't delete files. File deletion is disabled in JARVIS."
- Running commands or scripts, or anything as administrator
- Opening programs, scripts, `.env`, key or password files
- Reaching outside approved folders
- Skipping your PIN or approvals
- Pressing buttons in other programs that delete, clear, reset, replace or overwrite

No PIN, setting, document or web page can change these.

## OpenJarvis
The **OpenJarvis** button opens the original project's own interface, if you've downloaded it from https://github.com/open-jarvis/OpenJarvis. It needs uv, Node.js 22.22 or newer and npm 11.19 or newer. It's a separate program with its own settings and its own AI model, so JARVIS's privacy rules don't cover what you type there.

## Career Intelligence (Artemis Integration, MIT)
Open the **Career** tab to discover jobs (Greenhouse, Lever, Ashby, Remotive, Arbeitnow), analyze your resume from an approved folder, research companies, find public HR/recruiter contacts (with guessed emails labelled `guessed_unverified`), edit 3 cold email drafts, and send only after explicit PIN approval. Attribution: capabilities adapted from `artemis-job-agent` (MIT License, Copyright 2026 LeadHunter contributors).

Something not working? See [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
