# Troubleshooting

Look at **Diagnostics** first. It shows what's working and the latest errors. The log is in `%LOCALAPPDATA%\JARVIS\logs`.

## Starting
| Problem | Try |
|---|---|
| "Windows protected your PC" | The program isn't signed. Choose **More info > Run anyway**. |
| "The runtime folder is missing" | You started it from inside the ZIP. Extract everything first. |
| "Couldn't load its runtime" | Extract the ZIP again to a new, short path. It needs 64-bit Windows 10 or 11. An antivirus may also have removed a file; check its history. |
| Nothing happens | JARVIS may already be open; look in the taskbar. Otherwise read the log. |
| It opens in the browser | Install Microsoft's WebView2 Runtime (https://developer.microsoft.com/microsoft-edge/webview2/), then restart JARVIS. |
| OpenJarvis says npm is too old after `npm install -g npm` | `capabilities/openjarvis.py` now checks `%APPDATA%\npm\npm.cmd` before system `PATH` and prepends `%APPDATA%\npm` when starting OpenJarvis. |

## Gemini
| Problem | Meaning and fix |
|---|---|
| No key | **AI model > Gemini key**. |
| Google refuses the key | It was mistyped, deleted or blocked by Google. Make a new one in Google AI Studio. Old unrestricted keys no longer work. |
| Google's limit was reached | Wait a minute, or until tomorrow for the daily limit. |
| No connection to Google | Check your internet, VPN or firewall. Apps, files and system checks still work. |
| It took too long | Try again, or raise the time limit in **AI model**. |
| Google's safety filter refused | Reword the request. |
| The model isn't available | Choose another model in **AI model**. |

## Voice
| Problem | Try |
|---|---|
| Microphone won't open | Windows Settings > Privacy & security > Microphone: allow desktop apps. Close other apps using it. Choose the right one in **Voice**. |
| It doesn't hear "Hey JARVIS" | Raise the sensitivity in **Voice**. Leave a short pause before your question. |
| It wakes by mistake | Lower the sensitivity. |
| Wrong words | Move closer, or download the larger speech model in **Voice**. |
| No spoken answer | Check that the speaker button isn't muted. Add a voice in Windows Settings > Time & language > Speech. |
| Microphone unplugged | JARVIS tries to reconnect. Otherwise switch the wake word off and on. |

## Apps, files and projects
| Problem | Meaning and fix |
|---|---|
| The app isn't on your list | Add it in **Applications**. |
| JARVIS couldn't confirm it opened | It started, but nothing was seen in 12 seconds. Slow apps can still appear. |
| The app changed since you verified it | It was updated. Approve the new version, or check why it changed if you didn't expect that. |
| It needs administrator rights | JARVIS won't start those. Open it yourself. |
| Outside your approved folders | Approve the folder in **Folders**. Links to other places stay closed. |
| A folder can't be approved | It, or a folder above it, holds sign-in details or program data. Windows' temporary folder is one of those. |
| No file found | Check the name and folder. `.git`, `.venv`, `node_modules`, password and key files are always hidden. |
| JARVIS won't open this type | It opens documents, pictures, sound and video, never programs, scripts, shortcuts or macro files. |
| No text found in a PDF | It's probably a scan. JARVIS doesn't read scanned PDFs. |

## PIN and approvals
| Problem | Meaning and fix |
|---|---|
| Too many wrong PINs | Wait for the time shown. Restarting doesn't shorten it. |
| The approval expired | Approvals last 5 minutes. Ask again. |
| Something changed since you were asked | The file, app or destination isn't the one you approved. Ask again and check it. |
| Forgotten PIN | Close JARVIS and open **Reset PIN.bat**. |

## Still stuck
Run `RUN_TESTS.bat`. The `test-results` folder says which part fails, and leaves out your key and PIN.
