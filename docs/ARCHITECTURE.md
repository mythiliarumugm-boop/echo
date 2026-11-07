# Echo — Architecture

## The loop

```
      ┌──────────── channels/ ─────────────┐
 mic ─▶ VoiceInput ─▶ text                 │
      │   recorder → stt                   │
      │                                    │
      │            core/orchestrator.py    │
      │            Assistant.handle()      │
      │                 │                  │
      │                 ▼                  │
      │            brain/  (Brain)         │      skills/ (SkillRegistry)
      │   rules | openai | fallback  ──────┼──▶  core/executor.py ──▶ skill.run()
      │                 │       tool calls │        │
      │                 ▼                  │   core/safety.py (PermissionPolicy)
      │               reply                │        │  SAFE → run
 spk ◀─ VoiceOutput ◀─┘                    │        │  CONFIRM → ask user by voice
      │   tts                              │        │  BLOCKED → refuse
      └────────────────────────────────────┘        └─ audit log (echo.audit)
```

## Layers and dependency rules

Each layer may import only from the layers **below** it. This keeps changes local: swapping the STT provider never touches the brain, and adding the agent never touches the voice code.

| Layer | Package | Knows about |
|---|---|---|
| Composition root | `echo/app.py`, `echo/__main__.py` | everything (the only place concrete classes are chosen) |
| Agent *(future)* | `echo/agent/` | brain, core, skills |
| Orchestration | `echo/core/orchestrator.py` | Brain / channel **protocols**, conversation |
| Channels | `echo/channels/` | speech protocols |
| Brain | `echo/brain/` | core.conversation, core.executor, skills, knowledge (through a context provider) |
| Knowledge *(Phase 2)* | `echo/knowledge/` | config, foundation (local index of files, facts and past conversations, see ADR 0004). `skills/knowledge_skills.py` is the one skill module that depends on it |
| Speech | `echo/speech/` | config, audio types |
| Execution and safety | `echo/core/executor.py`, `safety.py` | skills |
| Skills | `echo/skills/` | nothing in Echo (plain functions + metadata) |
| Foundation | `config.py`, `errors.py`, `core/conversation.py` | stdlib |

## Extension points

| Want to add… | Do this | Touch |
|---|---|---|
| A new ability ("play music") | Write a function and register a `Skill` with a JSON schema and a `Risk` | `skills/` only. The LLM picks it up automatically as a tool |
| A new LLM (Claude, Gemini, local) | Implement `Brain.respond()` and add a branch in `build_brain` | `brain/<name>.py`, `app.py`, `settings.toml` |
| A new STT/TTS engine | Implement `SpeechToText` or `TextToSpeech` | `speech/stt/` or `speech/tts/`, plus `app.py` |
| A new front end (overlay UI, phone) | Implement `InputChannel` / `OutputChannel` | `channels/`, plus `app.py` |
| The desktop agent | Build `echo.agent` on top of `ToolExecutor`, with screen skills registered as normal skills | `agent/`, `skills/` |

## Why skills and the executor are the backbone

The future requirement, "an independent agent on the user's screen that makes decisions", is mainly a **safety and control** problem, not a voice problem. So the one abstraction everything shares is:

> **brain/agent decides → `ToolExecutor` checks `PermissionPolicy` → skill runs → audit log**

Voice commands already go through this path in v0.2. When the agent arrives, it adds new *callers* and new *skills* (click, type, read screen) but reuses the same gate. Nothing can act on the machine without passing through it.

## Error-handling contract

- `EchoError` subclasses carry user-facing messages. The orchestrator speaks them.
- Skill failures never raise. The executor returns `"Error: …"` text so the LLM can recover.
- If the LLM fails, `FallbackBrain` switches to the rule brain.
- Ctrl+C, or EOF in console mode, makes Echo say goodbye and shut down cleanly.

## Configuration

- `config/settings.toml` holds behaviour and is committed.
- `config/local.toml` holds personal overrides. Point `ECHO_CONFIG` at it. It is git-ignored.
- `.env` holds secrets (`OPENAI_API_KEY`). It is git-ignored, and `.env.example` is committed.
- Unknown keys are rejected at startup, so typos fail loudly.
