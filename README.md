# E.C.H.O. — Enhanced Computer Helping Operator

A voice-first AI assistant for Windows. You talk, Echo listens, thinks with a cloud LLM (or offline rules), acts through skills, and answers out loud. The long-term goal is an assistant that can safely operate your desktop on its own.

> **Status: v0.2, modular foundation.** It does everything v0.1 did, on an architecture built for the [roadmap](docs/PRODUCT_PLAN.md#8-roadmap).

## Quick start

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env          # add OPENAI_API_KEY for the cloud brain (optional)

.\.venv\Scripts\python.exe -m echo                 # talk to Echo
.\.venv\Scripts\python.exe -m echo --text          # type instead (no mic needed)
.\.venv\Scripts\python.exe -m echo --brain rules   # force offline keyword mode
```

Without an API key, Echo runs in offline keyword mode automatically. Say **"goodbye"**, or press Ctrl+C, to quit.

Try: *"what time is it"*, *"search for python tutorials"*, *"open YouTube"*, *"tell me a joke"*, or any open-ended question when the cloud brain is on.

## Repository layout

```
echo/
├── src/echo/
│   ├── __main__.py         CLI entry point  (python -m echo)
│   ├── app.py              wires concrete providers together from config
│   ├── config.py           typed settings loaded from config/settings.toml
│   ├── errors.py           user-speakable exceptions
│   ├── core/               conversation memory · orchestrator loop · safety policy · tool executor
│   ├── brain/              Brain protocol · rule-based · OpenAI (tool calling) · fallback
│   ├── skills/             Skill + Risk + registry · built-in skills
│   ├── speech/             mic recorder · stt/ providers · tts/ providers
│   ├── channels/           voice and console input/output
│   └── agent/              (future) autonomous desktop agent; design notes only
├── config/settings.toml    behaviour settings (secrets go in .env)
├── tests/                  run without mic, speakers or network
├── docs/
│   ├── PRODUCT_PLAN.md     vision, requirements, roadmap, risks, metrics
│   ├── ARCHITECTURE.md     layers, dependency rules, extension points
│   └── adr/                architecture decision records
├── legacy/echo_v1.py       the original v0.1 prototype, kept for reference
├── .github/                CI workflow, PR and issue templates
└── CONTRIBUTING.md         git workflow, commit conventions, release process
```

## Development

```powershell
.\.venv\Scripts\python.exe -m pytest           # tests
.\.venv\Scripts\python.exe -m ruff check src tests
```

Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a branch.
