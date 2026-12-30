# Privacy

JARVIS uses Google Gemini, so **not everything stays on your computer.** This page says exactly what does and doesn't.

## Sent to Google Gemini

| What | When |
|---|---|
| What you type or say, as text | When JARVIS needs the AI to understand or answer you |
| Earlier messages in the same conversation | With your next question. Only plain conversation and research. File names, things you asked JARVIS to remember, and answers made from documents, windows or memories are left out. |
| Text from web pages found for your research | When you ask for research |
| Text of a document or window, file names, project details, system details or a saved memory | **Only after you see the exact text and enter your PIN, each time** |

The box shows the private text word for word. Your question and JARVIS's standard instructions go with it.

Requests go to `generativelanguage.googleapis.com` over an encrypted connection and nowhere else. The address can't be changed in the app.

**On Google's free plan, Google may use what you send, and people may review it, to improve its products. On a paid plan it doesn't.** Don't approve confidential text on a free key. Google's terms: https://ai.google.dev/gemini-api/terms

## Sent to others
- **Search engines and the web pages they list** receive your research question or your request for the page.
- **GitHub** is contacted only if you download an extra speech model.
- **OpenJarvis**, if you start it, is a separate program with its own connections.

## Stays on your computer
- Recordings. Speech becomes text here, in memory, and the sound is then dropped.
- Pictures of windows. One picture is read here for its text and dropped. Pictures are never sent.
- Files, unless you approve sending their text.
- Commands JARVIS understands by itself, such as "open Notepad", "find budget.xlsx" or "remember that…". If it isn't sure what you mean, it asks Gemini, and your words go with it. A bare "find budget" is one example.

## Removing secrets
Before anything is sent, stored or logged, JARVIS replaces recognised passwords, keys, tokens and private keys with labels such as `[REDACTED_PASSWORD]`. You can add your own words to always hide in **Permissions**. **It can't recognise every secret,** so read the preview before you approve. It doesn't hide names, addresses or other personal details. A PIN shorter than 6 digits is hidden only where it's clearly a PIN, because it could be an ordinary number.

## What's stored, and where
Everything is in `%LOCALAPPDATA%\JARVIS` (Mac and Linux: `~/.local/share/jarvis`): conversations, tasks, memories, settings, approved folders and apps, a scrambled hash of your PIN, a security log, and an error log of at most 3 MB. The output of each project you run is kept as the project prints it. When the project ends, or at JARVIS's next start, it keeps the last 1 MB and removes recognised secrets. None of this is encrypted, so anyone who can use your Windows account can read it.

The Gemini key is kept in Windows Credential Manager. It's never shown again, logged, or put in the interface.

## Your controls
- **Cancel the Gemini key:** delete it at https://aistudio.google.com/apikey. That's the only way to be sure it stops working. **AI model > Forget the key** removes JARVIS's copy.
- **Forget conversations, memories or research** on their screens.
- **Withdraw a folder** in **Folders**. It closes at once.
- **Remove everything:** close JARVIS, then remove `%LOCALAPPDATA%\JARVIS` and the JARVIS folder yourself.

## Not collected
No account, usage statistics, advertising or crash reports. The people who made JARVIS receive nothing.
