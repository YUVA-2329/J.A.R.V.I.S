# Requirements matrix

Each requirement, where it lives, what tested it and what's still open. Paths are inside `source/jarvis_app`; tests are in `source/tests`. Run them with `python -m pytest`, and the E2E cases with `python tests/e2e/run_e2e.py`. Test output is in `evidence`.

**"Wine" means the Windows version ran on Linux through Wine. That isn't a real Windows PC**, and nothing here claims it is. Run `RUN_TESTS.bat` to fill that gap.

Status words come from the Part 2 specification.

## Features

| Capability | Screen | Backend | Real integration | Protection | Evidence | Status |
|---|---|---|---|---|---|---|
| Chat and follow-ups | Assistant | `brain/orchestrator.py` | Gemini REST API | Gateway, redaction | `test_chat_uses_history_but_not_memory`; E2E GEMINI with a stand-in for Google | IMPLEMENTED BUT NOT VERIFIED with live Gemini |
| Understanding free wording | Assistant | `brain/intents.py` | Gemini, JSON schema | Closed action list | `test_model_understands_free_wording`, `test_model_cannot_supply_paths_or_commands` | IMPLEMENTED BUT NOT VERIFIED with live Gemini |
| Clarifying questions | Assistant | `orchestrator.clarify` | n/a | Refusals still win | `test_answer_goes_to_the_waiting_task`, `test_refusals_win_over_a_waiting_question` | IMPLEMENTED AND VERIFIED |
| Wake word and speech to text | Voice, microphone button | `capabilities/voice.py`, `wake.py` | openWakeWord and Whisper models | Local only | E2E-01 with real speech on Linux and Wine, through a simulated microphone; `test_real_wake_word` | IMPLEMENTED AND VERIFIED, except on a real microphone |
| Spoken replies | Voice | `voice.Speaker` | Windows SAPI, `say`, espeak-ng | Mute, Esc | E2E-01 on Linux: sound recorded and transcribed back | IMPLEMENTED BUT NOT VERIFIED on Windows |
| Open applications | Applications | `capabilities/applications.py` | Windows processes and windows | PIN to add, SHA-256 | E2E-02 in Wine with Notepad, twice | IMPLEMENTED AND VERIFIED in Wine |
| Find and open files | Folders | `capabilities/files.py` | File system | Containment | `test_containment`, E2E-07 | IMPLEMENTED AND VERIFIED |
| Read, summarise, ask, compare, tables | Documents | `capabilities/documents.py` | PDF, Word, Excel, PowerPoint, text | Consent | `test_parsers`, `test_corrupt_files_are_reported`, E2E-03 | IMPLEMENTED AND VERIFIED (answers with a stand-in) |
| Projects | Projects | `capabilities/projects.py` | Real processes | PIN to save and run | E2E-04 on Linux and Wine | IMPLEMENTED AND VERIFIED |
| Web research | Web research | `capabilities/research.py` | Search engines, live pages | Public addresses only | `test_research_cites_real_pages` with test pages. No web access here. | BLOCKED BY ENVIRONMENT |
| Explain screen, guide, click and type | Assistant | `capabilities/screen.py`, `win.py` | Windows UI Automation and text recognition | Approval each time, private windows closed | `test_screen_guards`. Wine lacks both Windows parts. | BLOCKED BY ENVIRONMENT |
| System, storage, duplicates | Diagnostics, Assistant | `capabilities/system.py`, `files.py` | psutil, NVIDIA | Report only | `test_duplicates_and_storage_only_report` | IMPLEMENTED AND VERIFIED |
| Memory | Memory | `memory.py` | SQLite | Consent before sending | `test_memory`, `test_memory_is_sent_only_with_consent` | IMPLEMENTED AND VERIFIED |
| Conversations and activity | Conversations, Activity | `db.py`, `tasks.py` | SQLite | Redacted | `test_full_api_round_trip`, `test_interrupted_tasks_are_reported` | IMPLEMENTED AND VERIFIED |
| OpenJarvis button | OpenJarvis | `capabilities/openjarvis.py` | The separate OpenJarvis program | PIN, file check | `test_openjarvis_checks`. The real program was started on Linux for version 1. | IMPLEMENTED BUT NOT VERIFIED on Windows |
| Local AI (Qwen, LM Studio) | None | `brain/local_llm.py`, switched off | None | n/a | `test_local_model_is_switched_off` | NOT IMPLEMENTED as an active feature, on purpose |
| Data Intelligence | None | None | None | n/a | Its specification wasn't supplied | NOT IMPLEMENTED |

## A.1 Gateway

All in `security/gateway.py` and `security/redact.py`.

| Source of text | Test | Result |
|---|---|---|
| Typed prompt, voice transcript | `test_every_source_is_masked[typed, voice]` | Pass |
| Document text and chunks | `test_document_consent_shows_exactly_what_is_sent`, `test_long_document_needs_one_consent_for_all_parts` | Pass |
| OCR and screen text | `test_private_text_never_leaves_without_consent[ocr, screen]` | Pass. Reading a real window: Windows only. |
| Tool output, file names, projects, system | `test_private_text_never_leaves_without_consent` | Pass |
| Error text | `test_logs_and_exceptions_are_masked`, `test_unlabelled_and_derived_text` | Pass |
| Only one way out | `test_only_the_gateway_reaches_a_model` | Pass |

## A.2 Files

`security/containment.py`, `security/policy.py`.

| Requirement | Test | Result |
|---|---|---|
| Approved root, canonical path | `test_containment` | Pass on Linux and Wine |
| Symbolic link | `test_link_or_junction_escape` | Pass on Linux. Wine can't make links here. |
| Junction | `test_link_or_junction_escape` | **Not verified: needs Windows** |
| Network path, device names, data streams | `test_containment`, `test_device_names_and_trailing_dots`, `test_alternate_data_stream_refused` | Pass in Wine |
| Windows special and prohibited folders | `test_forbidden_roots`, `test_prohibited_folders_closed_to_direct_access_and_search` | Pass |
| Dangerous types | `test_files_that_run_code_are_not_opened`, `test_disguised_or_active_files_are_not_opened` | Pass |
| Swap between check and open | `test_target_swapped_between_check_and_open` | Pass |

## A.3 PIN and approvals

`security/pin.py`, `security/approvals.py`, `server.py`.

| Requirement | Test | Result |
|---|---|---|
| Backend check | `test_privileged_endpoints_refuse_without_pin` | Pass |
| Argon2id, never raw | `test_pin_is_only_ever_a_hash`, `test_pin_never_reaches_log_database_or_model` | Pass |
| Limit and lockout | `test_lockout_persists_and_grows`, `test_concurrent_wrong_pins_still_lock` | Pass |
| Bound to action and target | `test_approval_is_single_use_and_bound`, `test_changed_file_or_destination_voids_approval` | Pass |
| Expiry, single use | `test_expired_approval`, CASE-4 | Pass |

## A.4 Gemini

`brain/gemini.py`, `security/keystore.py`.

| Requirement | Test | Result |
|---|---|---|
| Key kept safely | `test_key_is_saved_with_pin_and_never_returned` | Pass, including Windows Credential Manager in Wine |
| Live check | E2E GEMINI | **Not verified: needs your key** |
| Time limit, quota, bad key, server faults | `test_errors_are_named_bounded_and_safe` | Pass with a stand-in |
| Network failure and recovery | `test_offline_then_recovery`, E2E-08 | Pass |
| Reply checks | `test_blocked_and_empty_replies`, `test_thoughts_are_dropped` | Pass |
| No other provider | `test_only_the_gateway_reaches_a_model`, `test_local_model_is_switched_off` | Pass |

## A.5 Starting apps

`capabilities/applications.py`.

| Requirement | Test | Result |
|---|---|---|
| Registered only, before-and-after comparison, process ID, ready state | E2E-02 | Pass in Wine |
| Handoff, single instance | `test_already_running_copy_counts_as_handoff` | Pass on Linux |
| Timeout and honest result | `test_launch_that_dies_is_not_called_open`, `test_similar_name_is_not_accepted` | Pass |

## A.6 Voice

`capabilities/voice.py`.

| Requirement | Test | Result |
|---|---|---|
| Wake, listen, transcribe, think, execute, verify, standby | E2E-01 | Pass on Linux and Wine |
| Spoken reply | E2E-01 | Pass on Linux. **Not verified on Windows.** |
| Clarify and approve by voice flow | `test_answer_goes_to_the_waiting_task`; the PIN is always typed | Pass |
| Silence, disconnection, cancel | `test_silence_and_empty_transcript_do_nothing`, `test_disconnect_while_listening_is_reported`, `test_cancel_and_close_while_listening` | Pass |
| Shutdown, one microphone thread | `test_close_while_transcribing`, E2E-01 | Pass |

## A.7 Package

| Requirement | Evidence | Result |
|---|---|---|
| EXE present, clean extraction, starts, no development folder needed | `evidence/packaging` | Pass in Wine. **Not verified on Windows.** |
| No secrets | `evidence/security_tests/secret-scan.txt` | Pass |
| Runtime and voice files | Hash checks in `packaging/build.sh` | Pass |
| First start | E2E SETUP and the screen click-through | Pass |

## A.8 Documents
README, USER_GUIDE, SECURITY, PRIVACY, ARCHITECTURE, TROUBLESHOOTING, TEST_REPORT, TEST_CASES and CHANGELOG are present. The independent audit compared them with the program; see `evidence/INDEPENDENT_AUDIT.md`.
