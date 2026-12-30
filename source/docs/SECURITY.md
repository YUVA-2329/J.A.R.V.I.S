# Security

The rules live in code, not in instructions to the AI. Nothing a person, model, document or web page says can change them. They're gathered in one readable file: `source/jarvis_app/security/policy.py`.

## Trust boundaries

**Trusted:** the JARVIS program, your clicks and your PIN.

**Not trusted:** Gemini's replies, web pages, documents, window text, file names, program names, the interface's own claims, and other websites open in your browser.

## The rules that matter most

| Rule | How it's enforced | Tested by |
|---|---|---|
| No file deletion | No code in JARVIS deletes your files, and no route or button offers it. JARVIS also refuses to press buttons in other programs whose words mean delete, clear, reset, replace or overwrite, in English and the usual words of many other languages. It also sees through invisible, full-width and mixed-alphabet letters | `test_no_delete_capability_in_code`, `test_no_delete_in_catalogue_routes_or_ui`, `test_deletion_refused_word_for_word`, `test_buttons_that_lose_files_are_never_pressed` |
| No commands or scripts | Programs start only from your registered list, with fixed arguments and never through a shell. More than 100 known shells, script hosts and system tools are refused, by file name, by the name built into the file, and as renamed copies. | `test_no_shell_or_dynamic_code`, `test_unregistered_and_shell_apps_refused`, `test_renamed_shell_is_recognised`, `test_never_allowed_requests` |
| Nothing private leaves without consent | The gateway refuses private text unless you approved those exact words for that exact task | `test_private_text_never_leaves_without_consent` |
| The PIN can't be skipped | Checked by the local server, not the interface | `test_privileged_endpoints_refuse_without_pin` |

## The gateway to Gemini
`security/gateway.py` is the only file that can reach a model; a test checks that nothing else imports one. Each piece of text is labelled with where it came from.

1. Secrets are removed from every piece, including a labelled secret split across two pieces.
2. Private pieces (document, window, OCR, memory, project, file names, system details, or anything unlabelled) need consent.
3. Consent is tied to the task, a fingerprint of the exact redacted text, the address and the model. It's used once and ends with the task, or after 10 minutes, which covers a long document sent in parts. If anything changes, nothing is sent.
4. Only the category and size are recorded, never the text.
5. Hidden model "thinking" is dropped, and replies are treated as untrusted text.

## Redaction
Finds values beside words like password, token and key, in text and in tables, plus known shapes: Google, AWS, GitHub, Slack, Stripe and OpenAI keys, JWTs, private key blocks, connection strings and long random strings. It also hides your saved key, your own private words, and your PIN if it has 6 or more digits, once you've used it since JARVIS started. A PIN typed into the chat by mistake is refused: it isn't sent or kept. The same filter covers logs, the database and error messages. It reduces risk; it can't recognise every secret.

## Model output is only a proposal
Gemini may choose from a fixed list of actions. Unknown fields are dropped, paths and commands are removed, and names are looked up in your own lists. Actions such as running, clicking and typing also need matching words in what you asked. Document and web text never passes through the step that chooses actions.

## Folders and files
- Real, fully resolved paths are compared part by part, so `Docs-private` isn't inside `Docs`.
- Links and junctions that lead outside, network paths, device names and hidden data streams are refused.
- After a file is opened, its real location is checked again, so it can't be swapped in between.
- `.git`, `.venv`, `node_modules`, `.ssh`, AppData, Windows and similar folders are closed even inside an approved folder. So are `.env`, key and password files.
- Reading and opening are separate. Only documents, pictures, sound and video can be opened, and a file whose contents show it's really a program or script is refused. PDF, Office and common picture files must also start the way their type should.

## PIN
Chosen by you at first start. **No PIN exists in the program or guides.** It's stored as an Argon2id hash (64 MB, 3 passes). Each try is counted before it's checked. Five wrong tries lock it for 5 minutes, doubling up to a day, and restarting doesn't clear it. A 4-digit PIN has only 10,000 combinations: someone who copies your JARVIS data could work it out offline. Use 6 or more.

"Reset PIN" never reveals or skips the old one. It also withdraws your folders, apps, project settings, OpenJarvis folder and Gemini key.

## Approvals
Each covers one exact action on one exact target, works once and expires after 5 minutes. The target is worked out again just before acting; if it differs, the approval is void. A window that has changed to a password manager or sign-in page isn't read. Answers can't be replayed.

## Local server
JARVIS's window talks to a server on `127.0.0.1` only. Everything that reads or changes anything needs a random token made at each start. Every request needs the right Host and, if present, the right Origin. Only the empty page, its scripts and a "JARVIS is running" reply work without the token. A strict content policy blocks outside scripts.

## Programs
Each registered program's SHA-256 is compared before every start. JARVIS stops only processes it started, matched by ID, start time and program. OpenJarvis's folder needs your PIN, and again if its key files change.

## Web research
Only public addresses are contacted. The checked address is the one connected to, and every redirect is checked again, so a page can't point JARVIS at your router or your own computer.

## Security log
Approvals, PIN checks, refusals, launches and sends are recorded, each entry chained to the one before. **Diagnostics** shows whether the chain is intact. It reveals careless edits; someone with full access to your account could rebuild it.

## Known limits
- Malware already running as you can read what you can, including JARVIS's data, and could imitate its window. The database isn't encrypted.
- Apps and projects you approve run with your full rights. JARVIS doesn't contain them, and they can delete files.
- `JARVIS.exe` isn't signed, so Windows can't confirm who made it. Compare the ZIP's SHA-256 with the one you were given.
- Voice isn't identity: anyone near the microphone can talk to JARVIS. The PIN still has to be typed.
- The list of refused programs can't be complete, and a button with an unusual label could still lose data. That's why adding a program needs your PIN and every click is shown to you first.
- Search engines see your research questions.
- Between the last check and the action there's a very short moment in which something could change.
- Gemini can be wrong. Reference checks catch invented sources, not every mistake.

## Reporting a problem
Close JARVIS, delete your Gemini key in Google AI Studio if it could be involved, and keep the `logs` folder.
