# Echo — Product Plan

**E.C.H.O. — Enhanced Computer Helping Operator**
Status: Phase 5 (desktop agent) built, v1.0 evaluation pending · Last updated: 2026-12-08

---

## 1. Vision

A personal assistant you **talk to like a person** that understands what you mean, answers out loud, and over time **operates your computer for you**. Think of Jarvis: you speak, it reasons, it acts, and it tells you what it did.

## 2. Problem

- Today's voice assistants (Cortana, Siri, Alexa) only understand fixed commands and can't act inside your desktop apps.
- Chat-based LLMs are smart but you have to type, and they can't touch your machine.
- Echo combines the two: **voice in and voice out, an LLM to reason, and skills to act**, with a safety layer that makes it reasonable to let it act on its own.

## 3. Target user (v1)

A single power user on a Windows PC: a student, developer or knowledge worker who wants hands-free help with everyday computer tasks. Multi-user, mobile and enterprise use are out of scope until after v1.0.

## 4. Product principles

1. **Voice first.** Every feature must work by voice alone; the screen is optional.
2. **Fast enough to feel conversational.** Target under 2 s from the end of speech to the first spoken word (see §7).
3. **Swap any part.** STT, TTS, LLM and channels sit behind interfaces, and no vendor is hard-wired.
4. **Safe by construction.** Every action goes through one permission policy and one audit log. Autonomy is earned through risk tiers and never assumed.
5. **Degrade gracefully.** No internet or no API key means a smaller Echo, not a dead one.

## 5. Scope

### Must have now (Phases 1–2)

| # | Requirement | How Echo meets it |
|---|---|---|
| F1 | **Listen** to the user through the microphone | `speech/recorder.py` with voice-activity detection |
| F2 | **Perceive**, i.e. turn speech into text | `speech/stt/*`, starting with Google Web Speech |
| F3 | **Connect to a cloud LLM** (GPT or similar) | `brain/openai_brain.py`, plus the provider-agnostic `Brain` interface |
| F4 | **Process** the input with context | `core/conversation.py` holds the recent turns, and the brain gets the full window |
| F5 | **Act** on requests | `skills/*`, exposed to the LLM as tool calls |
| F6 | **Answer out loud** | `speech/tts/*`, starting with pyttsx3 |
| F7 | Work fully **by voice** | `channels/voice.py`. The console channel exists only for development |
| F8 | Keep working **offline** | `brain/rules.py` and `FallbackBrain` |

### Future (Phases 3–5)

| # | Requirement |
|---|---|
| F9 | Wake word ("Hey Echo") and always-on listening |
| F10 | Streaming STT and TTS, plus barge-in (interrupting Echo mid-sentence) |
| F11 | Long-term memory: preferences, facts about the user, past tasks |
| F12 | Integrations: calendar, email, files, music, smart home |
| F13 | **Autonomous desktop agent**: sees the screen, plans multi-step tasks, clicks and types, verifies results |
| F14 | User-tunable autonomy: per-skill and per-app permission settings |

### Explicitly out of scope (for now)

Mobile apps, multiple users, voice cloning, local LLM training, macOS/Linux packaging. The architecture doesn't prevent any of these, but none are planned.

## 6. User journeys

1. **Quick question.** "Echo, what's the capital of Peru?" → the LLM answers in one spoken sentence.
2. **Command.** "Open YouTube" → the `open_website` skill runs and Echo says "Opening YouTube."
3. **Multi-step (Phase 2).** "Search for flights to Goa and tell me the time" → the LLM calls two tools and gives one combined reply.
4. **Risky action (Phase 4+).** "Delete my old screenshots" → Echo asks "Should I delete 214 files in Screenshots?", and only a clear "yes" runs it.
5. **Autonomous (Phase 5).** "Fill in this week's timesheet from my calendar" → Echo reads the screen, plans the steps, acts while narrating, asks before submitting, then reports back.

## 7. Non-functional requirements

| Area | Target |
|---|---|
| Latency (end of speech to first audio) | v0.3 under 3 s · v0.4 under 1.5 s (needs streaming) |
| Availability | Rule-based fallback whenever the LLM or network fails |
| Privacy | No audio stored by default. Secrets only in `.env`. Screen captures never leave the machine without consent (Phase 5) |
| Safety | 100 % of actions go through `ToolExecutor` (enforced in code review). Every action is audit-logged |
| Cost | Stays under a configurable monthly LLM budget, with token usage logged (Phase 3) |
| Quality | CI runs lint and tests on every PR, and `main` is always runnable |

## 8. Roadmap

| Phase | Version | Theme | Key deliverables | Exit criteria |
|---|---|---|---|---|
| 0 | v0.1 ✅ | Prototype | Single-file keyword bot (`legacy/echo_v1.py`) | Talks and opens apps |
| 1 | **v0.2 ✅** | **Modular foundation and cloud brain** | Package layout, interfaces, skills and risk tiers, safety policy, config, console mode, tests, CI, git workflow. LLM brain with tool calling on any OpenAI-compatible API (OpenRouter free models by default, with fallback models) | Live conversation with tool use works |
| 2 | **v0.3 ✅** | **Personal knowledge and clear hearing** ([plan](phases/PHASE_2_PLAN.md)) | RAG over your files, facts told by voice and past conversations (local index). Silero VAD and Groq Whisper STT with a local fallback. WER and RAG eval sets | WER ≤ ½ the Google baseline, RAG eval ≥ 80 % |
| 3 | **v0.4 ✅** | **Doing things** ([plan](phases/PHASE_3_PLAN.md)) | File access in Downloads / Documents / Desktop (index in place + list, find, read, open). Private files are hidden. File tasks (delete to Recycle Bin, move, rename) with a read-back and a yes/no check. System controls (volume, media, apps, windows, brightness, lock, sleep). Later: barge-in, push-to-talk, wake word. Voice stays as is (ElevenLabs dropped 2026-11-15) | 10 real daily tasks done by voice, zero unconfirmed risky actions, own-files RAG ≥ 16/20 |
| 4 | **v0.5 ✅** | **Natural conversation and integrations** ([plan](phases/PHASE_4_PLAN.md); shipped in v1.0, voice check passed 2026-12-14) | Barge-in (interrupt Echo while it talks), push-to-talk hotkey, wake word (moved from Phase 3). Calendar, email, music, notes apps. Text recognition for scanned PDFs. Streaming replies. Optional local or no-logging model for private data | Daily-driver for a week |
| 5 | **v1.0 ✅** | **Desktop agent** ([plan](phases/PHASE_5_PLAN.md)) | `echo.agent`: screen perception, planner, act/verify loop, step budget, kill word and hotkey, autonomy settings UI | Completes 5 scripted multi-app tasks unattended with zero unconfirmed risky actions (5/5 passed; 0 unconfirmed risky actions) |
| 6 | v1.1 | **The orb + demo** ([plan](phases/PHASE_6_PLAN.md)) | An original on-screen orb that listens, thinks and pulses with Echo's voice (click-through, never takes focus). Demo video and README polish | The orb follows Echo's states and voice; a demo is in the README |
| 7 | v1.2 (built; voice checks pending) | **Study helper** ([plan](phases/PHASE_6_PLAN.md#phase-7--study-helper-v12)) | Lecture notes from a recording, quizzes and explanations from your own slides, study sessions on the calendar | Notes from a real lecture; a voice-graded quiz from a slide deck |
| 8 | v1.3 | **Resume helper** ([plan](phases/PHASE_6_PLAN.md#phase-8--resume-helper-v13)) | Resume-to-job match score and gaps, tailored drafts in Word, a job list. **Never submits applications** | One real job post scored and a tailored draft made, with nothing sent |

## 9. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| The agent takes a destructive action | High | Risk tiers, a single executor choke point, confirmation by voice, BLOCKED tier, audit log, step budget, kill word |
| Prompt injection (a webpage or email tells Echo to do something) | High | Tool results are treated as data, risky skills always need confirmation, and the agent's screen text is quoted, never followed as instructions |
| LLM latency or cost | Medium | Streaming, a small fast model by default, rule fast-path for simple commands, budget cap |
| Vendor lock-in | Medium | `Brain`, `SpeechToText` and `TextToSpeech` protocols, with provider chosen in config |
| Free Google STT is rate-limited or deprecated | Medium | Whisper provider in Phase 3 |
| Always-on mic raises privacy concerns | Medium | Wake word runs locally, nothing is recorded until it fires, and there is a clear "listening" indicator |

## 10. Success metrics

- **Task success rate:** the share of spoken requests that are handled correctly (target 90 % by v0.5).
- **Latency p50/p95** from the end of speech to the first audio.
- **Fallback rate:** the share of turns that needed the rule brain, which is a proxy for reliability.
- **Unconfirmed risky actions:** must be **0**.

## 11. Decisions log

See [`docs/adr/`](adr/) for the full architectural decision records.
