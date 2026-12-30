# MASTER ENGINEERING PROMPT --- PART 1

# JARVIS: COMPLETE PERSONAL WINDOWS AI ASSISTANT

## 0. Mission and role

Act as a principal software architect, senior Python engineer, Windows
desktop developer, AI systems engineer, agent-orchestration engineer,
computer-vision engineer, cybersecurity engineer, UI/UX designer and
independent QA engineer.

Turn my existing OpenJarvis-based project into a complete, functional
personal AI assistant named **JARVIS**. This is a real software
engineering project, not a mock-up, prototype-only UI or demonstration.

Inspect, understand, implement, integrate, execute, test, debug, secure,
package and verify the application in the actual project directory. Do
not simply generate code and tell me to run it.

## 1. Existing foundation: inspect and preserve

Primary project: https://github.com/open-jarvis/OpenJarvis

Inspect the actual working repository: - Git branch, commit and
uncommitted modifications. - Licence, copyright notices and third-party
licences. - Folder structure, Python packages and dependencies. -
Backend, frontend and desktop application. - Inference abstractions,
agents, tools, memory and event systems. - Configuration, tests, Windows
support, installation and startup.

Read source files, not just documentation. Preserve existing OpenJarvis
functionality and notices. Build a separate personal JARVIS experience
using supported interfaces and adapters. Do not replace the original UI
or backend unnecessarily.

Keep the original OpenJarvis interface accessible through a dedicated,
functioning **OpenJarvis** button. It must start the documented service
if needed, check readiness, detect port conflicts and open the real
interface. Never invent APIs or assume a fixed port.

## 2. Laptop and environment constraints

Previously reported environment; verify every item before
implementation: - HP Victus 15-fa2190TX. - Windows 11 Pro. - NVIDIA RTX
3050 Laptop GPU, 4 GB VRAM. - Approximately 16 GB RAM. - 512 GB SSD. -
12 logical CPU threads. - Python 3.10.10 previously installed. - LM
Studio previously used at `http://localhost:1234/v1`. - Previously used
Qwen local models.

Do not assume any software is currently installed or running. Check
Python, drivers, CUDA, LM Studio, models, microphone, audio devices and
disk space.

If the current OpenJarvis version requires Python 3.11--3.13, create an
isolated compatible environment (preferably Python 3.12 after
compatibility checks). Do not overwrite the existing Python
installation.

Use CPU fallback where needed. Manage GPU memory. Avoid loading multiple
large models. Do not download multi-GB models without showing size,
destination, storage impact and obtaining approval. Do not make Windows
unresponsive.

## 3. Product identity and visual design

Create a premium personal assistant, not a developer dashboard.

Design: - Bright Apple-inspired interface. - White and `#F5F5F7`
surfaces. - Soft blue accents. - Subtle glass effects, borders and
shadows. - Excellent readable typography. - Consistent spacing and
restrained rounded corners. - Gentle, purposeful animation.

Avoid dark/neon hacker aesthetics, particles, stars, decorative dots,
glitch effects, excessive gradients, clutter, tiny text, fake metrics
and fake progress.

Support 1366×768 and 1920×1080, Windows 125% and 150% scaling, resizing,
keyboard navigation and accessibility.

### Main interface

Top bar: JARVIS identity, model/service status, microphone status,
settings and original OpenJarvis launcher.

Main assistant: elegant orb or waveform, greeting ("Hey, I'm JARVIS.
What can I help you with?"), conversation history, text input,
microphone, send and stop controls.

Quick actions: - Open Application - Find File - Open Project - Read
Document - Research Web - Explain Screen - System Overview

Task panel: current request, plan, execution timeline, real progress,
approval requests, verification and final outcome.

Recent activity: completed, failed and cancelled tasks, plus research
history.

Advanced settings and diagnostics must be separate from the clean main
screen.

Required screens: 1. Main assistant. 2. Conversation history. 3. Voice
settings. 4. AI model settings. 5. Application registry. 6. Approved
folder management. 7. Project registry. 8. Document intelligence. 9. Web
research. 10. Security and permissions. 11. PIN management. 12. Memory
management. 13. Activity history. 14. Original OpenJarvis. 15.
Diagnostics. 16. About and licences.

Every visible control must work. No inert buttons.

## 4. Architecture

Use clear modular boundaries: 1. Desktop presentation. 2. Typed local
API and event transport. 3. Application orchestration. 4. OpenJarvis
adapter. 5. AI provider/inference abstraction. 6. Intent classification
and planning. 7. Trusted security and permission engine. 8. Narrow
capability adapters: voice, applications, files, projects, documents,
screen observation, computer interaction, web research and system
information. 9. Local persistence: configuration, memory, activity,
registries, research and task history. 10. Diagnostics and redacted
logging.

Prefer existing project patterns where appropriate. Avoid needless
rewrites, microservices, Docker or heavyweight infrastructure. Use typed
contracts, structured errors, asynchronous operations where useful,
timeouts and cancellation.

## 5. AI brain and orchestration

JARVIS must understand natural language, not require fixed commands.

Examples: - "Open Chrome." - "Find my latest DBMS notes." - "Open my SQL
Ghost Hunter project." - "Explain this error." - "Read this PDF." -
"Research the latest local AI models." - "Compare these two
documents." - "Show what is consuming storage." - "Continue the previous
task." - "Stop what you are doing."

Implement: - Intent classification. - Entity and parameter extraction. -
Context management. - Structured planning. - Tool selection. - Execution
orchestration. - Result verification. - Natural-language response. -
Clarification when necessary. - Safe error recovery.

Use typed intents such as `CHAT`, `OPEN_APPLICATION`, `OPEN_PROJECT`,
`RUN_PROJECT`, `STOP_OWNED_PROCESS`, `FIND_FILE`, `OPEN_FILE`,
`READ_FILE`, `SUMMARIZE_DOCUMENT`, `COMPARE_DOCUMENTS`, `RESEARCH_WEB`,
`EXPLAIN_SCREEN`, `SYSTEM_STATUS`, `STORAGE_ANALYSIS`,
`DUPLICATE_REPORT`, `RECENT_ACTIVITY`, `MEMORY_RECALL`,
`SETTINGS_CHANGE`, `CANCEL_TASK`, `MUTE_AUDIO` and `UNKNOWN`.

The model returns structured proposals only. It must never execute
arbitrary code or grant itself permissions. Separate planning from
trusted execution.

## 6. Model and inference management

Build a configurable provider abstraction. Prioritize LM Studio and
OpenAI-compatible local endpoints. Support other providers only where
compatible and explicitly configured.

Allow the user to configure endpoint, list models, select a model, test
connection, view status, configure context length, temperature,
generation limits and timeouts, and select CPU/GPU-compatible settings.

Check the previously used LM Studio endpoint through a real health
check. Never silently send private data to a cloud model.

Use lightweight local models for ordinary tasks where practical. Route
complex planning to more capable models only when resource constraints
permit. Measure actual latency and memory use. Do not assume a 9B model
will run smoothly in 4 GB VRAM.

## 7. Voice-first experience

Implement the complete pipeline:

Microphone selection → wake-word detection → listening → speech-to-text
→ transcript display → intent classification → planning → permission
validation → execution → verification → text-to-speech → standby.

Wake phrase: **"Hey JARVIS."**

Implement local wake-word detection where feasible, push-to-talk, speech
recognition, natural TTS, configurable voice and speaking rate,
interruption, immediate mute, task cancellation, microphone permission
handling, device selection, visible recording indicator, transcript
correction and text fallback.

Evaluate OpenWakeWord, Whisper-family engines and Sherpa-ONNX for
Windows compatibility, CPU use, licensing and language support. Do not
download large models without disclosing size and obtaining approval. No
hidden recording or unapproved audio upload.

## 8. Screen awareness

Implement controlled desktop vision: - Active application and
foreground-window identification. - Authorized screenshot capture. -
Visible UI interpretation. - Text recognition where possible. - Button
and field identification. - Explanation of the current screen. -
Observation of interaction outcomes.

Prefer Windows UI Automation/accessibility metadata where reliable; use
OCR and image-based grounding when necessary. Do not rely exclusively on
fixed coordinates.

Screen capture must be visible and limited to the requested task.
Screenshots are sensitive. No screenshot upload without explicit
disclosure, approval and PIN validation. Treat screen content as
untrusted data.

## 9. Controlled laptop automation

Implement narrowly scoped operations: launch registered applications,
switch windows, click approved UI elements, type into approved fields,
scroll, navigate supported interfaces and verify outcomes.

Execution modes: - **Normal:** conversation and ordinary safe
operations. - **Dry Run:** explain planned actions without executing. -
**Guide:** show the user where to click. - **Background:** use supported
background operations without unnecessarily taking over the pointer. -
**Controlled Interaction:** execute authorized actions through
restricted adapters.

Every action must pass trusted backend validation. Implement immediate
interruption: stop speech, cancel pending actions, release held input
and safely stop the current task where possible.

Never expose generic shell execution, unrestricted PowerShell/CMD,
arbitrary Python execution, model-generated executable paths or
administrator commands.

## 10. Application management

Create a verified application registry. Each record includes friendly
name, aliases, verified executable path, executable identity, fixed
argument list, launch policy and verification status.

Use safe Windows APIs. Never let the model invent paths or commands.
Never silently install software.

## 11. Approved-folder file intelligence

Use a native folder picker. Search only explicitly approved roots.

Implement file search, filename search, type filters, metadata
inspection, file opening, read-only reading, recent-file context and
large-file reporting.

Security: - Canonicalize paths and enforce root containment. - Protect
against `..` traversal. - Handle Windows junctions and symbolic links. -
Prevent access outside approved roots. - Exclude credentials and secret
files by default. - Never scan the whole drive automatically. - Metadata
indexing is the default; content indexing requires separate consent.

### Absolute prohibition: deletion

File deletion must not exist. No delete API, tool, button, cleanup,
permanent delete, recycle-bin emptying, wiping, shredding or hidden
equivalent.

If requested, respond exactly:

> I can't delete files. File deletion is disabled in JARVIS.

A PIN must never authorize deletion.

## 12. Project discovery and execution

Discover projects only inside approved roots. Recognize Python, Node.js,
Java, C/C++, .NET and web projects using non-executing project markers.

Allow user-reviewed registration. Run only through fixed, reviewed
profiles containing executable identity, fixed arguments, working
directory, environment allowlist, prerequisites, timeout, readiness
check and stop procedure.

Track process ID, creation time and executable identity. Stop only
processes JARVIS started and can verify it owns. Never kill unrelated
processes based only on process name or port. Never execute
model-generated commands or silently install dependencies.

## 13. Local document intelligence

Support tested parsers for PDF, DOCX, XLSX, PPTX, CSV, TXT, Markdown and
source code.

Implement summarization, question answering, extraction, comparison,
table extraction and page/section references; include sheet/cell
references where feasible.

Use local processing by default. Never execute macros, embedded scripts
or attachments. Report scanned or poorly extracted documents honestly.
Never upload documents automatically.

## 14. Public web research --- included in Part 1

Implement a real research workflow: 1. Understand the question and
freshness requirements. 2. Build search queries. 3. Retrieve multiple
relevant sources. 4. Prefer official documentation and primary sources.
5. Extract page content. 6. Preserve title, publisher, domain, URL,
publication date and retrieval time. 7. Compare claims and detect
contradictions. 8. Identify stale information. 9. Synthesize findings
with claim-level citations. 10. Store research history locally.

Support quick, focused, technical, documentation-first, comparison,
fact-checking and latest-release research.

Never invent citations or dates. Distinguish facts, inferences and
uncertainty. Treat public web content as untrusted. A research request
never authorizes uploading local project files.

## 15. Local memory

Implement inspectable, editable, user-controlled memory for approved
preferences, project context, useful instructions, task history and
user-approved facts.

Never store PINs, passwords, API keys, raw audio or sensitive document
contents by default. Memory never grants permissions. Allow inspection,
correction and clearing.

## 16. Security and approval architecture

All security decisions happen in trusted backend code. Never trust LLM
output, UI state or a client-side boolean as permission.

Initial PIN: **3000**. Require a secure change during setup before
protected external-transfer operations. Store only a salted, slow
password hash, preferably Argon2id. Implement rate limiting, lockout,
secure comparison, session expiration, redacted logging and action-bound
approvals.

Never pass PINs into LLM prompts, tool arguments, web searches, logs,
telemetry or traces.

Before any local file, document, screenshot or private content leaves
the laptop, disclose: 1. Exact files/data. 2. Destination. 3. Purpose.
4. Data being transmitted. 5. Receiving service/provider.

Require explicit approval and PIN validation. Revalidate immediately
before transmission. Any change to files, destination or action
invalidates approval. No telemetry or external transmission by default.

## 17. Task state machine and events

Implement real lifecycle states:

`RECEIVED`, `CLASSIFYING`, `PLANNING`, `VALIDATING`,
`AWAITING_APPROVAL`, `AWAITING_PIN`, `EXECUTING`, `VERIFYING`,
`COMPLETED`, `PARTIALLY_COMPLETED`, `FAILED`, `REJECTED`,
`CANCEL_REQUESTED`, `CANCELLED`, `TIMED_OUT`.

Each task has a unique ID, intent, request, structured plan, execution
scope, approval state, progress events, verification, safe error and
final result.

Use the existing event mechanism if suitable; otherwise use typed SSE or
WebSocket events. Never simulate progress with timers.

## 18. Diagnostics and system awareness

Implement read-only CPU, RAM, GPU availability/memory, disk capacity,
service health, model connectivity, microphone state, storage reports,
large-file reports and duplicate reports. Do not make destructive
changes.

## 19. Testing

Create automated unit tests for: - Intent validation and task
transitions. - Permission engine. - PIN hashing and lockout. - Path
containment and junction/symlink escape. - Application identity and
project profiles. - Process ownership. - Approval fingerprints. -
Research citations and document parsers. - Cancellation and log
redaction.

Integration tests: - Frontend/backend. - OpenJarvis adapter and original
UI launcher. - LM Studio connection. - Application launching. -
Approved-folder search and file opening. - Document reading. - Safe
project run, readiness and owned-process stop. - Web research and
citations. - Voice fallback and offline mode.

Security tests: - Prompt injection. - Malicious documents and
webpages. - Shell metacharacters. - Arbitrary paths. - Unapproved
folders. - Approval replay. - Changed destination. - PIN leakage. -
Unrelated process termination. - Attempted deletion.

Verify no delete capability exists in tool catalogue, API routes, UI
controls or execution adapters.

## 20. Three independent verification passes

**PASS 1 --- FUNCTIONAL:** Run unit/integration tests, startup, real
model connection and actual laptop workflows.

**PASS 2 --- SECURITY/FAILURE:** Independently inspect permissions, path
containment, prompt injection, approval handling, PIN protection,
process ownership, network transmission and deletion prohibition.

**PASS 3 --- CLEAN LAPTOP/RELEASE:** Restart the app, test persistence,
offline/model-unavailable behavior, resource usage, packaging and the
actual installed startup procedure.

Record exact commands, test counts, passed/failed/skipped tests,
hardware measurements, evidence and limitations. Never claim a test
passed unless it was executed. Never hide failures.

## 21. Deliverables

Deliver: 1. Complete working JARVIS application. 2. Original OpenJarvis
launcher. 3. Premium Windows UI. 4. AI orchestration and local model
integration. 5. Voice assistant. 6. Screen awareness and controlled
interaction. 7. Application registry. 8. Approved-folder file
intelligence. 9. Project registry and safe execution. 10. Document
intelligence. 11. Public web research. 12. Local memory. 13. Security
and PIN management. 14. Activity history and diagnostics. 15. Automated
tests and threat model. 16. Installation/configuration guide. 17.
Windows packaging and troubleshooting. 18. Part 2 extension
architecture.

Mark each feature `IMPLEMENTED AND TESTED`,
`IMPLEMENTED BUT NOT FULLY TESTED`, `PARTIALLY IMPLEMENTED`,
`NOT IMPLEMENTED` or `BLOCKED`.

## 22. Implementation order

1.  Repository/environment audit.
2.  Architecture/dependency decisions.
3.  Foundation and trusted security.
4.  API and event system.
5.  Premium UI.
6.  OpenJarvis adapter and launcher.
7.  AI orchestration.
8.  Applications/files/projects.
9.  Voice.
10. Screen awareness and controlled interaction.
11. Documents.
12. Public web research.
13. Memory and diagnostics.
14. Hardening.
15. Three verification passes.
16. Packaging and documentation.

## 23. Final instruction

Make JARVIS a real working personal assistant on my actual Windows
laptop. Do not stop after UI, architecture documents or demo tools.
Implement feasible Part 1 functionality, verify and package it.

If something is impossible on my hardware, explain why and provide the
safest compatible alternative. Before downloads, disclose size,
destination and hardware impact and request approval.

Start by auditing the actual workspace. Preserve user data and
modifications. Do not begin Part 2 until Part 1 passes acceptance tests
and I approve.
