# E.C.H.O. — Enhanced Computer Helping Operator

<p align="center">
  <img src="docs/media/orb.gif" alt="Echo's orb: a shapeless blue light with a gold rim that breathes while listening, swirls while thinking and pulses with Echo's voice" width="240">
  <br><em>Echo's orb: it listens, thinks, then pulses with Echo's real voice.</em>
</p>

<p align="center">
  <img src="docs/media/echo_demo.gif" alt="Demo: Echo wakes on 'Hey Echo, come online', the orb appears, Echo finds and opens the requested homework PDF, then goes to sleep on 'goodbye'" width="640">
  <br><em>Live demo (2× speed): "Hey Echo, come online" → "show my hw5" → Echo finds and opens the PDF → "goodbye". Private details are blurred.</em>
</p>

<p align="center">
  <img src="docs/media/echo_study_jobs.gif" alt="Demo: Echo quizzes the user on union find from their own slides and marks the answer, then compares a sample resume with a job post and scores the fit at 45 out of 100, listing the skills it shows and the ones it is missing" width="640">
  <br><em>Study and job helpers: a quiz from your own slides, then a resume compared with a job post. Real replies from a test run with sample files (1.6× speed).</em>
</p>

A voice-first AI assistant for Windows. You talk, Echo listens, thinks with a cloud LLM (with offline fallbacks), acts through skills, remembers what matters to you, and answers out loud. The long-term goal is an assistant that can safely operate your desktop on its own.

> **Status: v1.4 is out. All 8 planned phases are built and tested.** Echo sleeps until "Hey Echo, come online", answers by voice with an on-screen orb, finds and opens your files, carries out whole tasks in your apps by looking at the screen, quizzes you on your own slides, takes lecture notes, and compares your resumes with job posts. You can cut it off mid-sentence by saying "Echo, stop", even over laptop speakers. It asks first before anything risky and never applies or submits anything for you. See the [roadmap](docs/PRODUCT_PLAN.md#8-roadmap) and the [changelog](CHANGELOG.md).

## What Echo can do

| Ask | What happens |
|---|---|
| "Hey Echo, come online" | The orb appears in the middle of the screen: listening, thinking, then pulsing as Echo speaks |
| "Tell me about black holes" | Answered by the language model (Groq `gpt-oss-120b`, about 0.4 s) |
| "What time is it?" · "Open YouTube" · "Open Notepad" · "Search for Python tutorials" | Runs a skill |
| "Remember that my sister Priya's birthday is on 3 June" | Saves a personal fact locally (passwords and card numbers are refused) |
| "When is Priya's birthday?" · "What do you know about me?" · "Forget the parking thing" | Recalls, lists, or deletes (after asking you) |
| "What did we talk about yesterday?" | Recalls summaries of past conversations |
| "Take notes for this class" | Asks if recording is allowed, then transcribes on your PC (no audio kept) until "Echo, stop taking notes", and saves key points, definitions and to-dos |
| "Explain weighted quick union like I'm new to it" | Explains from your own slides out loud and names the pages it used (or says they don't cover it) |
| "Plan 3 study sessions before Friday's exam" | Finds free times in your calendar, reads them back, and adds them after you say yes |
| "How well do my resumes fit this job?" (after copying the job post) | Scores each resume in your Echo Resumes folder, names matching and missing skills, and adds the job to your list. Never applies for you |
| "Tailor my resume for this job" | Writes a tailored resume draft and a cover letter draft in Word, using only what your resume says, for you to edit |
| "Quiz me on the Union-Find slides" | Asks questions out loud from your own slides, marks your spoken answers and names the page to review ("skip", "stop the quiz") |
| "What does my HW3 ask me to write?" · "Summarise my calculus cheat sheet" | Answers from your own documents in Downloads / Documents / Desktop, naming the source |
| "What's new in my Downloads?" · "Find my percolation files" · "Open HW3" | Lists, finds and opens files in your allowed folders |
| "Delete my old drafts" · "Move these to Documents" · "Rename it to notes" | **Reads the exact files back and asks "yes?"** first. Deletes go to the Recycle Bin, and nothing is overwritten |
| "Any duplicate files in Downloads?" | Finds identical copies and counts them by type (read-only) |
| "Turn the volume down" · "Next song" · "Brightness to 60" | Volume, media and brightness |
| "Open VS Code" · "Switch to Chrome" · "Show the desktop" · "Take a screenshot" | Apps and windows |
| "Close Word" · "Lock my computer" · "Go to sleep" | **Asks first** |
| "Open Notepad, write a shopping list with milk and eggs, and save it as list.txt" | **Does it on the screen**, step by step, checking each step. Say "stop" or press Ctrl+Alt+E to stop it ([how it stays safe](#screen-tasks)) |

Echo also:
- **keeps listening** if you pause mid-sentence ("call Arjun and…").
- **tells you out loud** when a free quota or rate limit is hit, and switches to a backup.
- **keeps working offline**, with simpler answers from local Whisper and the offline brain.
- **notices new files**: re-indexes at startup and every 10 minutes while running, or when you say "refresh my files".

## Quick start

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env      # add GROQ_API_KEY (free) and optionally OPENROUTER_API_KEY

.\.venv\Scripts\python.exe -m echo --mic-test   # check your microphone level first
.\.venv\Scripts\python.exe -m echo              # talk to Echo
.\.venv\Scripts\python.exe -m echo --text       # type instead (no mic needed)
```

Say **"goodbye"** to put Echo to sleep, and **"Echo, shut down"** (or Ctrl+C) to quit.

### Hands-free: "Hey Echo, come online"
```powershell
.\.venv\Scripts\python.exe -m echo --install-startup     # start with Windows, asleep (+ Start menu)
.\.venv\Scripts\python.exe -m echo --uninstall-startup   # undo
.\.venv\Scripts\python.exe -m echo --background          # start now, no window, asleep
```
- **Asleep**: a small offline model on this PC listens only for **"Hey Echo, come online"**. Everything else is thrown away and **nothing is sent online**. Sentences longer than 4 seconds aren't even transcribed.
- **Online**: Echo greets you. Start with "Echo, …"; for 15 seconds after each answer you can reply without it, so a conversation flows.
- **Cut Echo off** mid-sentence with **Ctrl+Alt+E**. Saying "stop" or "Echo, wait" works too when Echo's voice doesn't reach your microphone (e.g. headphones).
- **Back to sleep**: say "goodbye" or "go offline", or leave it quiet for 10 minutes. **"Echo, shut down"** stops it completely.
- **Ctrl+Alt+E** also wakes it (push-to-talk).
- Needs the offline Whisper `base.en` model in `data/models/whisper/`. Without it, background Echo is push-to-talk only.

### Screen tasks
Ask Echo to do something in an app, and it works through it on the screen: it looks at the window, acts, then looks again to check.
- **Stop it any time:** say **"stop"** or press **Ctrl+Alt+E**.
- **You come first:** while you're typing or using the mouse, Echo waits.
- **Your open windows are off limits:** Echo only works in windows it opened for the task. It asks before using one you already had open.
- **Asks first:** sending, deleting, buying, closing and similar steps. Text on a page that tries to give Echo orders makes it ask before *every* step in that window.
- **Never:** password or card fields, installers, security settings, private or banking windows.
- **Limits:** at most 25 actions and 4 minutes per task. Every step is logged locally in `data/agent/tasks/` and deleted after 7 days.
- Settings are in `[agent]`, e.g. `autonomy = "ask_each_step"` to approve every single step.

| Key in `.env` | Used for | Cost |
|---|---|---|
| `GROQ_API_KEY` (from console.groq.com, starts with `gsk_`) | Speech recognition and the main brain | Free tier |
| `OPENROUTER_API_KEY` | Backup brain | Free models, about 50 requests a day |

Without keys, Echo still runs. It uses local Whisper (offline) for hearing and offline keyword mode for thinking.

## Other commands

```powershell
.\.venv\Scripts\python.exe -m echo --list-devices                # pick a microphone ([audio].input_device)
.\.venv\Scripts\python.exe -m echo.knowledge ingest              # index documents in your allowed folders now
.\.venv\Scripts\python.exe -m echo.knowledge search "notice period"
.\.venv\Scripts\python.exe -m echo.evals.stt record              # record the 30-phrase speech test
.\.venv\Scripts\python.exe -m echo.evals.stt score               # word error rate per engine
.\.venv\Scripts\python.exe -m echo.evals.rag                     # questions about your own documents
```

Settings live in [config/settings.toml](config/settings.toml), and every option is commented. Useful ones:
- `[audio].continuation_wait`: how long Echo waits when you pause mid-sentence.
- `[stt].providers`: the order of speech engines.
- `[stt].learn_names_from_facts`: opt-in name hints.
- `[notices].spoken`: turn the spoken rate-limit notices on or off.
- `[memory].save_conversations`: turn past-conversation memory on or off.
- `[files].allowed_folders` / `[files].private_words`: what Echo may see, and extra words that mark a file private.
- `[system].enabled`: turn PC controls on or off.

## Privacy, in short
- **Stays on your PC:** saved facts, conversation summaries and the document index (`data/echo.db`), your eval recordings (`data/eval/`) and the log (`logs/`). All of it is git-ignored.
- **Sent to the cloud:** your voice recordings, to Groq for speech recognition (or nothing, if local Whisper is used). Your question plus the **few relevant passages** of your facts, documents or past conversations, to the language model. Free models may log prompts, so don't index highly sensitive files.
- **Echo only sees the folders you allow** (Downloads, Documents, Desktop, Screenshots by default). The Echo project folder and **private files are always hidden**: IDs, visa, transcripts, medical, finance and resumes, detected by file name and by filled-in fields like "Date of birth: …". They're never read or indexed, and Echo tells you when a file is private.
- **Screen tasks:** Echo reads the task's own windows as text (Windows UI Automation) and sends that text to the language model, with secrets hidden. It doesn't send screenshots, and it never reads windows you had open before the task unless you say yes.
- **Nothing changes without a yes.** Deleting, moving and renaming files, closing apps, locking and sleeping all ask you first. Deletes go to the Recycle Bin, and every action is written to the log.

## Repository layout

```
echo/
├── src/echo/
│   ├── __main__.py         CLI entry point  (python -m echo)
│   ├── app.py              wires providers together from config
│   ├── config.py           typed settings loaded from config/settings.toml
│   ├── core/               orchestrator loop · conversation · safety policy · tool executor · notices
│   ├── brain/              rule-based · OpenAI-compatible LLM (tool calling) · fallback chain
│   ├── skills/             skill registry · built-in skills · knowledge and memory skills
│   ├── speech/             Silero VAD recorder · stt/ (Groq, local Whisper, Google) · tts/ · mic test
│   ├── channels/           voice and console input/output (incl. "keep listening" logic)
│   ├── knowledge/          local index: loaders · chunker · store · retriever · facts · episodes
│   ├── files/              the file-access gate (allowed folders, private-file rules) · duplicates
│   ├── system/             PC controls (volume, brightness, apps, windows, lock, sleep)
│   ├── accounts/           Outlook / Google calendar and email
│   ├── agent/              the desktop agent: screen reading, act/verify loop, guard, stop listener
│   ├── study/              quiz, explain, lecture notes, study plans (Phase 7)
│   ├── resumes/            resume match, tailored drafts, job list (Phase 8)
│   ├── ui/                 the orb and Echo's on-screen presence (Phase 6)
│   └── evals/              speech test on your voice · questions about your own documents
├── config/settings.toml    behaviour settings (secrets go in .env)
├── tests/                  run without mic, speakers or network
├── docs/
│   ├── PRODUCT_PLAN.md     vision, requirements, roadmap, risks, metrics
│   ├── phases/             per-phase plans and results
│   ├── ARCHITECTURE.md     layers, dependency rules, extension points
│   └── adr/                architecture decision records
├── legacy/echo_v1.py       the original v0.1 prototype
└── CONTRIBUTING.md         git workflow, commit conventions, release process
```

## Development

```powershell
.\.venv\Scripts\python.exe -m pytest           # tests (no mic, speakers or network needed)
.\.venv\Scripts\python.exe -m ruff check src tests
```

Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a branch.
