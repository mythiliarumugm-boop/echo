# E.C.H.O. — Enhanced Computer Helping Operator

A voice-first AI assistant for Windows. You talk, Echo listens, thinks with a cloud LLM (with offline fallbacks), acts through skills, remembers what matters to you, and answers out loud. The long-term goal is an assistant that can safely operate your desktop on its own.

> **Status: v0.3.0, personal knowledge and clear hearing.** See the [roadmap](docs/PRODUCT_PLAN.md#8-roadmap). Next is Phase 3: file access and doing things on the PC.

## What Echo can do

| Ask | What happens |
|---|---|
| "Tell me about black holes" | Answered by the language model (Groq `gpt-oss-120b`, about 0.4 s) |
| "What time is it?" · "Open YouTube" · "Open Notepad" · "Search for Python tutorials" | Runs a skill |
| "Remember that my sister Priya's birthday is on 3 June" | Saves a personal fact locally (passwords and card numbers are refused) |
| "When is Priya's birthday?" · "What do you know about me?" · "Forget the parking thing" | Recalls, lists, or deletes (after asking you) |
| "What did we talk about yesterday?" | Recalls summaries of past conversations |
| "How much notice does my lease need?" | Answers from documents you indexed, naming the source |

Echo also:
- **keeps listening** if you pause mid-sentence ("call Arjun and…").
- **tells you out loud** when a free quota or rate limit is hit, and switches to a backup.
- **keeps working offline**, with simpler answers from local Whisper and the offline brain.

## Quick start

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env      # add GROQ_API_KEY (free) and optionally OPENROUTER_API_KEY

.\.venv\Scripts\python.exe -m echo --mic-test   # check your microphone level first
.\.venv\Scripts\python.exe -m echo              # talk to Echo
.\.venv\Scripts\python.exe -m echo --text       # type instead (no mic needed)
```

Say **"goodbye"**, or press Ctrl+C, to quit.

| Key in `.env` | Used for | Cost |
|---|---|---|
| `GROQ_API_KEY` (from console.groq.com, starts with `gsk_`) | Speech recognition and the main brain | Free tier |
| `OPENROUTER_API_KEY` | Backup brain | Free models, about 50 requests a day |

Without keys, Echo still runs. It uses local Whisper (offline) for hearing and offline keyword mode for thinking.

## Other commands

```powershell
.\.venv\Scripts\python.exe -m echo --list-devices                # pick a microphone ([audio].input_device)
.\.venv\Scripts\python.exe -m echo.knowledge ingest              # index documents in [knowledge].folder
.\.venv\Scripts\python.exe -m echo.knowledge search "notice period"
.\.venv\Scripts\python.exe -m echo.evals.stt record              # record the 30-phrase speech test
.\.venv\Scripts\python.exe -m echo.evals.stt score               # word error rate per engine
```

Settings live in [config/settings.toml](config/settings.toml), and every option is commented. Useful ones:
- `[audio].continuation_wait`: how long Echo waits when you pause mid-sentence.
- `[stt].providers`: the order of speech engines.
- `[stt].learn_names_from_facts`: opt-in name hints.
- `[notices].spoken`: turn the spoken rate-limit notices on or off.
- `[memory].save_conversations`: turn past-conversation memory on or off.

## Privacy, in short
- **Stays on your PC:** saved facts, conversation summaries and the document index (`data/echo.db`), your eval recordings (`data/eval/`) and the log (`logs/`). All of it is git-ignored.
- **Sent to the cloud:** your voice recordings, to Groq for speech recognition (or nothing, if local Whisper is used). Your question plus the **few relevant passages** of your facts, documents or past conversations, to the language model. Free models may log prompts, so don't index highly sensitive files.
- **Echo can't browse your PC.** It only knows documents you index and facts you tell it. File access is planned for Phase 3, limited to folders you allow.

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
│   ├── evals/              speech-recognition test on your own voice
│   └── agent/              (future) autonomous desktop agent; design notes only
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
