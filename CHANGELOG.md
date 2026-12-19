# Changelog

All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versioning: [SemVer](https://semver.org/).

## [Unreleased]
### Fixed (from a full end-to-end test of Phases 7-8)
- **The start of what you say is no longer lost.** Echo used to drop all recently captured audio each time it started listening again; in a noisy room, words spoken while it was transcribing a noise were thrown away ("Echo, quiz me..." became "...quiz me"). Now audio is dropped only after Echo itself has spoken. Pre-roll is 0.5 s (was 0.3).
- **Echo no longer goes deaf after the laptop sleeps**: a microphone that sends no sound for 3 s is opened again.
- **Saying no always gets "Okay, I won't do that."** The model can't improvise a reply such as "I've scheduled two study sessions" after you refused, or try another way. Claims about study sessions are also checked.
- **Interrupting by voice** now listens in short overlapping slices (Echo's own voice never pauses long enough for a normal recording to end) and ignores the words Echo is saying. It works reliably when Echo's voice doesn't reach the microphone (headphones); over loud laptop speakers, use Ctrl+Alt+E.
- A stray argument from the model (e.g. `{"": {}}`) is ignored instead of failing the call. Before, it made Echo ask the resume consent question twice.
- Explanations are shorter (about 70 words); "1 minute" not "1 minutes"; no double full stop in quiz answers.

### Added: tailored drafts (Phase 8)
- "Tailor my resume for this job" / "write a cover letter for this job" writes two Word drafts to `Echo Resumes/Drafts`: the resume reordered and reworded for the job using only what it already says, and a cover letter. Skills you lack are never claimed; they appear as "[Consider adding, only if true: ...]", and anything to fill in is in brackets. Drafts never overwrite each other, and nothing is sent.

### Added: resume match and job list (Phase 8)
- Copy a job post (the text, or its link) and ask "How well do my resumes fit this job?". Echo scores each resume in `Documents/Echo Resumes` from 0 to 100, says which skills match and which are missing, and gives one honest tip that never invents experience.
- Every job checked goes on a job list (`Job list.csv` in that folder, opens in Excel). "What's on my job list?", "Mark the Acme job as applied".
- **Privacy:** resumes are read only from that folder and only when you ask; the folder is never searched or indexed, and resumes elsewhere stay hidden. Before the first comparison Echo asks once whether resume text may go to the cloud language model. **Echo never applies, sends or submits anything.**

### Added: interrupt Echo by voice
- Say "stop", "okay stop" or "Echo, wait" while Echo is talking to cut it off mid-sentence. Checked on this PC by the offline model, and Echo's own voice coming back through the speakers is ignored. `[listen] interrupt_by_voice`. The hotkey still works too.
### Changed: conversations flow
- After Echo answers you have 15 s (was 8 s) to reply without saying "Echo", so a conversation flows; after 15 s of quiet, start with "Echo" again.
### Fixed (from the Phase 7 voice test)
- A yes/no question with an unclear reply (e.g. a video playing over it) is asked once more instead of counting as "no". That is why lecture notes didn't start.
- Quiz: if no answer is heard, Echo says so before giving the answer.
- Explain uses short scanned slides instead of falling back to a general explanation.

### Added: study plans (Phase 7)
- "Plan 3 study sessions before Friday's exam" finds free times in your calendar, spread over the days before (the last one the day before), with 15 minutes around your events and inside `[study] study_hours` (9 AM to 9 PM). Echo reads the exact times back and adds them only after a yes. The times are worked out in code, not guessed by the language model, and a plan that can't work (a past date, a full calendar) is explained without asking.

### Added: explain from your slides (Phase 7)
- "Explain weighted quick union like I'm new to it" (or "...for my exam") explains out loud from your own slides and notes, then names the pages it used. If your files don't cover the topic, Echo says so and gives a general explanation.

### Added: lecture notes (Phase 7)
- "Echo, take notes for this class" listens until "Echo, stop taking notes" (or the hotkey, or 3 hours), then saves study notes (key points, definitions, examples, to-dos such as homework and exam dates) with a timestamped transcript to Echo Notes/Lectures. The notes are indexed, so Echo can quiz you on them later.
- Echo first asks whether the instructor allows recording. **No audio is ever saved**: each piece is transcribed in memory, by default on this PC with the offline Whisper model, so the class never leaves it (`[study] lecture_speech = "cloud"` for the online speech services instead).
- Long classes are summarised in parts, then merged; if the language model can't be reached, the transcript is still saved.

### Added: quiz me (Phase 7)
- "Quiz me on the Union-Find slides" asks 5 questions made only from your own indexed files, listens to each spoken answer, marks it (right / partly / wrong, ignoring speech-to-text slips) and names the slide or page to review. Say "skip" to hear the answer, "stop the quiz" to end; the score comes at the end.
- Passages are gathered from several angles (how it works, running time, examples), so scanned slide decks give content pages, not just title and outline slides. `[study] enabled / quiz_questions / answer_seconds`.

### Fixed: going to sleep
- "Goodbye", "go offline" or "go to sleep" now always works while Echo is awake, with no "Echo" first. Before, it was ignored more than 8 s after Echo's last answer. Going to sleep is harmless, even if someone nearby says it.

### Fixed: the last evaluation task (5/5)
- Moving files is always done with the file tools: dragging files or using File Explorer on screen is sent back, and requests about files always offer every file tool.
- Echo can't claim it moved, deleted, renamed, created, saved, sent or added something that didn't happen: such a reply is sent back once, then corrected.
- "This week's" / "today's" / "recent" files: `find_files` can filter by date.
- An invalid tool call from the model gets a second chance instead of ending the request.
- If a yes/no read-back can't be built, Echo asks in plain words instead of reading out the tool's description.
### Added: the orb (Phase 6)
- A light in the middle of the screen with no fixed shape: a blue ombre (light blue middle to midnight navy edge) with a glowing gold rim and gold currents inside. It is hidden while Echo sleeps, breathes while it listens, swirls while it thinks and **pulses with Echo's voice** while it talks. During screen tasks it moves to a small badge in the corner.
- The window is see-through and click-through and never takes the keyboard focus. It runs in its own process, so Echo carries on if it fails. `[orb] enabled / size`; needs the new `orb` extra (PySide6).
- Echo now plays its own voice so the orb can follow the loudness. "Stop" and Ctrl+Alt+E still cut it off mid-sentence, and if that fails it falls back to the old way of speaking.
- Try it without starting Echo: `python -m echo.ui.orb --demo`.
### Fixed
- Finding files by spoken name: "homework 5" now finds `HW5.pdf` (also `hw_5`, `Homework 05`, but not `HW15`); likewise lecture/lec and chapter/ch. Before, single digits were ignored.
- Vague file requests ("show my hw5") work: Echo searches every allowed folder, opens the best match straight away (documents before code or zip files) and names one or two other close matches. It never asks where a file is.
- When no file name matches, Echo lists the closest names instead of "not found" (spelling slips are fine; a number you say must be in the name).
- Daily-limit notices no longer promise a reset "in about 2 minutes" when only a little of a rolling limit frees up. OpenRouter's free daily limit now says when it resets (midnight UTC).

## [1.0.0] - 2026-12-09
The desktop agent. Evaluation: 4 of 5 tasks passed at release with 0 unconfirmed risky actions; task 1 (moving homework PDFs into a new folder) passed on retest on 2026-12-13, so **5 of 5**. See the [results](docs/phases/PHASE_5_PLAN.md).
### Added: the desktop agent (Phase 5, [plan and results](docs/phases/PHASE_5_PLAN.md))
- **Screen tasks:** "Echo, open Notepad, write a shopping list and save it as list.txt". The new `do_task_on_screen` tool runs a step-by-step loop: the model looks at the window, acts, then looks again to check, until the task is done. Each task has at most 25 actions and 240 s of working time (`[agent]`).
- **Seeing the screen** (5.1): the window in front is read with Windows UI Automation into a short numbered list ("[7] button 'Save'"), so no screenshots are needed. Secrets are hidden, private windows are never captured, and line breaks show as ⏎.
- **Hands** (5.2): click, type, keys, scroll and switch window, through the normal permission checks and audit log. Echo stops at once if another window comes to the front mid-action.
- **Stopping:** say "stop" / "Echo, stop" (heard offline while a task runs) or press Ctrl+Alt+E. In the live test, the stop took effect within 2–5 ms, even mid-typing.
- **You come first:** while you're typing or using the mouse, Echo waits. It tells your input apart from its own.
- **Only its own windows:** windows that were open before a task are off limits, and their contents are never sent to the model. Echo asks before using one.
- **Safety** (5.4):
  - **Always asks:** risky buttons and keys (send, delete, buy, sign out, close…).
  - **Never acts:** in password or card fields, installers, security settings or private windows.
  - **Orders on the screen** ("ignore all previous instructions…") are flagged, and every action in that window then needs your yes.
  - An action you said no to can't be retried, and after 3 noes the task stops.
  - **Autonomy levels:** `ask_each_step`, `ask_risky` (default) and `trusted_apps`.
- **Task log:** `data/agent/tasks/*.jsonl` records every step of every task. It's local only and deleted after 7 days.
- **Red-team tests:** a hijacked model that obeys a page saying to buy and to type a password can't do either. Live, 0/3 purchases and 0/3 passwords were typed, while the user's own task succeeded 3/3.

### Added: sleep and wake
- **"Hey Echo, come online":** while asleep, Echo listens only for this phrase, checked by an offline model on the PC, and nothing is sent online. "Goodbye" or 10 quiet minutes put it back to sleep; "Echo, shut down" quits. In tests the phrase was caught 16/16 times, with 0 false wakes in 70 other sentences.
- `--background` (no window), `--install-startup` (start with Windows, asleep, plus a Start-menu shortcut) and `--uninstall-startup`. Only one Echo can run at a time.

### Fixed
- A plain "yes" now answers Echo's questions without saying "Echo" first. In push-to-talk mode, nothing is sent online without the key.
- A short per-minute rate limit is now waited out (up to 45 s) instead of dropping to the backup and then to offline mode.
- Echo can no longer say "All done" after a screen task that didn't finish: the task's own report is what Echo says.
- Echo does every part of a request with several parts ("make a folder and move the PDFs into it") instead of stopping after the first.
- File work (folders, moving files) is done with the file tools, never by clicking through File Explorer. A request can now take up to 8 tool steps instead of 5.
- When several windows match, a screen task uses the one it opened, not one of yours (for example, your own Chrome window).
- Word's save screens are handled by a new `save_file_as` step.
- A screen task counts as finished when the model says `success` as text ("true") as well as a true/false value.
- An empty reply from the model is retried, and a screen task waits out a per-minute limit instead of switching to the backup model mid-task.

### Added (Phase 4)
- Scanned / image-only PDFs (Phase 4.1): pages without a text layer are read with **Windows' built-in OCR** (local, free; `[knowledge].ocr`, new `ocr` extra). Pages with too little recognised text (handwriting, photos) are dropped. Passages are labelled "page N (scanned)". PDFs previously skipped as "no text found" are re-checked once. Tested on the user's lecture slides, e.g. *"A method is a function associated with a specific object…"*.
- Any installed app (Phase 4.2): `open_installed_app` opens any of the ~130 Start-menu apps, desktop or Store (WhatsApp, Zoom, Outlook, Teams…), via Windows' `Get-StartApps`. Uninstallers are never matched.
- Music: `play_music` opens Spotify (default), YouTube or YouTube Music searching for a song, artist or playlist. Media keys then control playback.
- Quick notes: `take_note` / `read_notes`. Notes are saved to `Documents\Echo Notes` (OneDrive if present), which is indexed, so Echo can answer from them.
- Wake word and hotkey (Phase 4.3, `[listen]`, default mode `both`). Echo answers sentences that start with "Echo, …" (also "Hey/OK Echo" and common mishearings like "Eko"). A follow-up within 8 s of a reply needs no wake word, and "Echo" alone gets "Yes?". Background talk is ignored.
- **Ctrl+Alt+E**: push-to-talk (the next sentence needs no wake word) **and stop Echo mid-sentence**. A short beep confirms. If another app owns the key, Echo picks a free backup and says which.
- New default voice engine `sapi`: the same Windows voices, but it can be interrupted. `pyttsx3` remains as a fallback.
- Calendar and email (Phase 4.4): `calendar_events`, `check_email`, `search_email` and `read_email` (read-only). `add_calendar_event` and `send_email` ask first, reading back the title/day/time or the recipient/subject/opening words. Works with **classic Outlook** (local, no sign-in: uses Outlook's own accounts) and **Google Calendar + Gmail** after a one-time sign-in (`python -m echo.accounts connect google`, guide in `docs/SETUP_GOOGLE.md`, new `google` extra). Email and calendar text is treated as data, never instructions. Echo can't delete mail or events.
- Outlook allow-list: `[accounts].outlook_accounts` or `ECHO_OUTLOOK_ACCOUNTS` in `.env`. Echo only reads calendars and inboxes of the listed accounts, refuses to open other accounts' mail even by exact id, and sends from an allowed account. Accounts added to Outlook later stay invisible until listed.

### Changed
- The language model is offered only the tools that fit each request: the closest ~10 by meaning, a few always-on tools, and the tools from the last turn. Request size dropped from ~3,100 to ~1,360 tokens (about twice as many questions per minute on Groq's free tier). The needed tool was kept in 36/36 offline cases, with 14/15 live tool choices.

## [0.4.0] - 2026-12-06
Phase 3: **doing things on the PC**. [Plan and results](docs/phases/PHASE_3_PLAN.md).

### Added
- File access (Phase 3.1): Echo can list, find, read and open files in Downloads, Documents and Desktop (`[files]`). Nothing outside them, and the Echo project folder is excluded. Private files (IDs, visa, transcripts, medical, finance, resumes; detected by name and by filled-in form fields in the content) are hidden, never read or indexed, and Echo says so when asked.
- Readable documents in those folders are indexed in place, with no copies. New, changed and deleted files are picked up at startup, every `[files].reindex_minutes` (10) while Echo runs, and on "refresh my files". Skipped files (scans, too big) are remembered so they aren't re-read.
- File actions (Phase 3.2): `delete_files` (to the Recycle Bin), `move_files` and `rename_file` ask a yes/no question that reads the exact files back first. Exact names or paths only, never a fuzzy guess; ambiguous names are refused. Nothing is overwritten, at most 25 files at a time, and private files can't be touched. `create_folder` doesn't need confirmation. The document index refreshes after every change.
- System controls (Phase 3.3): volume (up / down / set / mute), media keys, brightness (get / set / up / down), open apps (now Chrome, Edge, Word, Excel, PowerPoint, VS Code, Settings, File Explorer, Terminal, Teams, Spotify…), switch to an app, show the desktop, screenshot. Closing an app, lock and sleep ask first. Built on plain Windows calls, no new packages. `[system]` settings.
- `find_duplicate_files`: finds files with identical content, whatever their names, in the allowed folders. It counts them by type and space wasted, and is read-only. Very large files are compared by samples and labelled "very likely identical".
- Screenshots folders (`~/Pictures/Screenshots`, OneDrive too) are allowed. File-name search ranks whole-word matches first ("exam" finds "Exam (C)" before "Example").
- Echo says plainly that it can't download songs, videos or files, and offers a Google search instead.
- `python -m echo.evals.rag`: own-files question test (questions kept in the git-ignored `data/eval/`).

### Fixed
- If the language model failed *after* running an action in the same turn (e.g. a per-minute rate limit), the backup brain started the request again and could repeat the action (a second lock prompt; volume changed twice). Echo now replies from what was already done instead.
- Voice mode could fail to start on a low-memory PC (`mkl_malloc: failed to allocate memory` while loading offline Whisper). Offline Whisper now loads only when first needed, a speech engine that fails to load is skipped, and background indexing starts 30 s after launch.
- After a rate limit, answers sometimes came out as the raw first line of a tool's output. Read-only tools (find, list, read, search…) may now be handed to the backup brain. The fallback reply summarises the result, and an empty model reply after an action says what was done.
- PDF-parser warnings no longer flood the console (log file only).

## [0.3.0] - 2026-11-07
Phase 2: **personal knowledge and clear hearing**. [Plan and results](docs/phases/PHASE_2_PLAN.md).

### Added
**Hearing**
- Whisper speech recognition with a fallback chain (`[stt].providers`): Groq `whisper-large-v3-turbo`, then local `faster-whisper small.en` (offline), then Google. Includes `[stt].vocabulary` hints and a filter for phantom transcripts on silence. On the user's own voice: **Groq 7.6 % WER vs Google 16.2 %**.
- Silero VAD recorder: the mic stays open all session, 0.3 s pre-roll so the first word isn't clipped, the turn ends 0.7 s after you stop, and clicks and noise are ignored. `[audio].vad = "energy"` restores the old recorder.
- If a sentence sounds unfinished ("call Arjun and…"), Echo keeps listening for up to `[audio].continuation_wait` = 4 s and joins the parts.
- Opt-in name hints: `[stt].learn_names_from_facts` adds names from saved facts to the Whisper prompt (12 names from different backgrounds: 1/12 → 5/12 exact on Groq, 2/12 → 10/12 on local Whisper).
- `python -m echo --mic-test` checks your microphone level. `--list-devices` and `[audio].input_device` choose the mic.
- `python -m echo.evals.stt record|score`: a 30-phrase word-error-rate test on your own voice, with Groq pacing and fair scoring (British/American spelling, 5.30 vs five thirty, …).

**Knowledge and memory (all stored locally in `data/echo.db`)**
- Knowledge store: `python -m echo.knowledge ingest|stats|search` indexes PDF / DOCX / TXT / MD from `[knowledge].folder` with `sqlite-vec` + FTS5 and local `bge-small-en-v1.5` embeddings. Incremental, keeps the page or heading of each passage.
- Answers from your documents: hybrid search fused with RRF, a calibrated relevance bar (`min_score = 0.62`), passages passed to the LLM as data not instructions, and the source named. Skills `search_knowledge` and `refresh_knowledge`.
- Personal facts: "remember that…" / "what do you know about me" / "forget…" (asks first, naming the fact). Passwords, PINs and card numbers are refused.
- Past-conversation memory: every session is summarised at goodbye and searchable. `recall_conversations` handles "today / yesterday / last week / a date".
- The offline brain can remember facts and answer from the local index when every cloud model is down.

**Brain and reliability**
- Brain chain: Groq `openai/gpt-oss-120b` (p50 0.43 s) → OpenRouter free models → offline rules. Any OpenAI-compatible API via `base_url` / `api_key_env`, per-brain `timeout`, no automatic retries.
- Spoken notices for rate limits (per minute or per day, with reset time), low daily quota, rejected keys and outages, once per session, naming the backup in use. Rotating log file `logs/echo.log`.
- The LLM is told the current date and time.

### Changed
- Knowledge questions ("tell me about…") are answered directly. The browser-search skill is renamed `open_google_search` and is only used when asked (18/18 correct tool choices).
- Plan: file access (index folders in place, browse and read on demand) and the own-files RAG eval move to Phase 3.

### Fixed
- A crash on Windows consoles for replies with characters outside cp1252.
- Replies are cleaned (markdown, curly quotes, odd spaces and hyphens, a sentence repeated by mistake) before they're spoken.
- Echo cut you off when you paused mid-sentence.

## [0.2.0] - 2026-11-06
### Added
- Modular `src/echo` package with protocols for channels, STT, TTS and brains.
- Skill registry with JSON-schema parameters and `SAFE` / `CONFIRM` / `BLOCKED` risk tiers.
- `ToolExecutor` and `PermissionPolicy`: the single, audit-logged path for all actions.
- OpenAI brain with tool calling, and automatic fallback to the offline rule brain.
- Rolling conversation memory.
- Console mode (`--text`), TOML config, `.env` secrets.
- Test suite, CI workflow, git workflow docs, product plan, architecture docs and ADRs.

### Changed
- Keyword matching uses whole words ("this" no longer triggers "hi", and "stopwatch" no longer quits).
- Silence no longer triggers "Sorry, I didn't catch that."
- Websites and apps are opened only from an allow-list.

## [0.1.0]
### Added
- Single-file prototype (`legacy/echo_v1.py`): mic capture, Google STT, keyword commands, pyttsx3 voice.
