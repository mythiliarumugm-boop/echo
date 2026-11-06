# ADR 0005 — Speech recognition: Silero VAD + Groq Whisper, with local fallback

- **Status:** Accepted
- **Date:** 2026-11-06

## Context
v0.2 uses a loudness threshold to detect speech and the free Google Web Speech API to transcribe it. That clips first words, cuts sentences at pauses, triggers on noise, and gets names wrong. Phase 2's goal is clearly understood speech.

## Options considered
| Option | Verdict |
|---|---|
| ElevenLabs Scribe | Best accuracy in benchmarks, but the free plan is small. Can be added later as a provider |
| Deepgram | Fast with a large free credit, but the credit runs out |
| Local Whisper only | Private, but about 1–2 s slower per sentence on this CPU |
| **Groq Whisper large-v3-turbo + local faster-whisper fallback** ✅ | Free, accurate, fast, OpenAI-compatible, and works offline through the fallback |

## Decision
- **VAD:** Silero, run as an ONNX model through `onnxruntime` (not the PyTorch package), with 300 ms pre-roll and adaptive end of speech.
- **STT chain:** `FallbackSTT(Groq → faster-whisper small.en → Google)`.
- **Vocabulary hints:** the Whisper `prompt` gets "Echo" plus names from personal facts.
- **Hallucination guard:** minimum speech length, plus a phantom-phrase filter when `no_speech_prob` is high.
- **Measure before changing:** a WER harness and a recorded Google baseline (milestone 2.1).

## Consequences
- Needs a free `GROQ_API_KEY`. Without one, Echo uses local Whisper.
- About 250 MB of model downloads the first time it runs offline.
- ElevenLabs (TTS in Phase 3, possibly Scribe) fits behind the same `SpeechToText` / `TextToSpeech` protocols.
