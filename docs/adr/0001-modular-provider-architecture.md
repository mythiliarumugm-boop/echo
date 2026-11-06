# ADR 0001 — Modular, provider-agnostic architecture

- **Status:** Accepted
- **Date:** 2026-11-06

## Context
v0.1 was a single file that mixed microphone capture, Google STT, keyword logic and pyttsx3. The roadmap requires swapping in a cloud LLM now, better STT and TTS later, and eventually an autonomous agent. In one file, each of those changes would be a rewrite.

## Decision
- Use a `src/` layout Python package (`src/echo`), installable with `pip install -e .`.
- Put each concern behind a small `typing.Protocol`: `InputChannel`, `OutputChannel`, `SpeechToText`, `TextToSpeech` and `Brain`.
- Choose concrete classes only in `echo/app.py`, using lazy imports so optional dependencies stay optional.
- Use TOML config (stdlib `tomllib`, so no extra dependency), keep secrets in `.env`, and reject unknown keys.

## Consequences
- Adding a provider is one new file plus a branch in `app.py`.
- Tests run without a microphone, speakers or network, using console/scripted channels and a fake LLM client.
- There is slightly more structure than a hobby script needs today. That is the accepted cost of the future scope.
