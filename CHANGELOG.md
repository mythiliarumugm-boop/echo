# Changelog

All notable changes are documented here. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versioning: [SemVer](https://semver.org/).

## [Unreleased]
### Added
- `python -m echo --mic-test`: record 4 s and report your voice level (silent / too quiet / quiet / good / too loud) with what to change. Calibrated on the user's eval clips, where voices peaking at 1-7 % of full scale lost words like "Echo".

### Fixed
- Echo cut you off when you paused mid-sentence (it ends a turn after 0.7 s of silence). If the sentence sounds unfinished (Whisper writes "…", or it ends on a word like "and", "of", "about", "um"), Echo now keeps listening for up to `[audio].continuation_wait` = 4 s and joins the parts. Finished sentences are still answered right away. Audio is no longer thrown away between the parts.

### Changed
- Plan: file access (index folders in place, plus browse and read on demand) and the own-files RAG eval move to Phase 3.

### Added
- Name hints for speech recognition (milestone 2.8): proper nouns from saved facts (people, places, pets, brands) are added to the Whisper prompt, rebuilt every turn and capped at 40 words. **Opt-in:** `[stt].learn_names_from_facts = true`. On synthetic speech with 12 names from different backgrounds, exact spellings went from 1/12 to 5/12 (Groq, most misses one letter off) and 2/12 to 10/12 (local Whisper).
- Past-conversation memory (milestone 2.7): each session is saved locally as it happens and summarised by the LLM when you say goodbye (offline: a list of what you asked). Summaries are indexed as "a past conversation". New `recall_conversations` skill for "today / yesterday / this week / last week / a date". Sessions cut short are summarised at the next start. `[memory]` settings.
- The LLM is told the current date and time, so "due Friday" and "yesterday" make sense.
- Reply clean-up drops an accidentally repeated sentence and normalises non-breaking hyphens.

### Added
- `python -m echo.evals.stt record|score`: record 30 test phrases in your own voice, then measure word error rate and latency for each speech-to-text provider (milestone 2.1).
- Whisper speech recognition (milestone 2.3): `[stt].providers` is a fallback chain, default Groq `whisper-large-v3-turbo` → local `faster-whisper small.en` → Google. Includes `[stt].vocabulary` hints and a hallucination filter. Engines without a key or model are skipped at startup.
- Silero VAD recorder (milestone 2.2): the mic stays open all session, 0.3 s pre-roll so the first word isn't clipped, ends 0.7 s after you stop (was 1.0 s plus 0.5 s calibration each turn), ignores clicks and noise. `[audio].vad = "energy"` restores the old recorder. `python -m echo --list-devices` and `[audio].input_device` select the mic.
- Faster replies (milestone 2.9): the primary brain is Groq `openai/gpt-oss-120b` (measured p50 0.43 s vs 2.05 s on OpenRouter, 18/18 correct tool choices). `[brain.backup]` is OpenRouter, then the offline rules. Per-brain `timeout` with no automatic retries, so a slow or rate-limited model hands over at once instead of causing long silences. `[brain].extra_body` passes provider options such as `reasoning_effort`.
- Service notices (`[notices]`): Echo says out loud, once per session per service, when a free quota is nearly used up (from Groq's `x-ratelimit-*` headers; default at 10 % left), a rate limit is hit (per-minute vs daily, with reset time), a key is rejected, or the network or service is down. It names the backup it's using. Everything is also logged to `logs/echo.log` (rotating, 1 MB × 3).
- Knowledge store (milestone 2.4): `python -m echo.knowledge ingest|stats|search`. Indexes PDF / DOCX / TXT / MD from `[knowledge].folder` (default `~/EchoKnowledge`) into one local SQLite file (`sqlite-vec` + FTS5) with local `bge-small-en-v1.5` embeddings. Incremental (size/mtime/sha256), keeps page or heading per chunk, removes deleted files, refuses to mix embedding models. New `rag` extra.
- Retrieval-augmented answers (milestone 2.5): hybrid vector + BM25 search fused with RRF, a calibrated relevance bar (`[knowledge].min_score = 0.62`), and relevant passages added to each LLM call in a block marked as data, not instructions. New skills `search_knowledge` and `refresh_knowledge`. The prompt asks Echo to name its source and never guess personal details.
- Personal facts (milestone 2.6): "Echo, remember that…" saves a fact to the local index (`remember_fact`). Also `list_facts` and `forget_fact`, which asks a yes/no question naming the exact fact. Duplicates are skipped. Passwords, PINs and card/account numbers are refused. Facts persist across sessions and are found by the normal retrieval.
- The offline keyword brain can now remember facts and answer from the local index (facts and documents) when every cloud model is unavailable.
- Echo states its scope: it says when the knowledge folder is empty, and that it can't browse the PC's folders yet. File browsing is added to the Phase 3 plan.
### Fixed
- Questions like "tell me about…" opened a Google tab instead of being answered. The system prompt now says to answer from the model's own knowledge, and the skill is renamed `web_search` → `open_google_search`, with a description saying it returns no information. Live check: 18/18 correct tool choices (previously 2/5 knowledge questions answered).### Added
- The brain works with any OpenAI-compatible API through `[brain].base_url` and `api_key_env`. OpenRouter (free models) is the default, and Groq, Gemini and OpenAI presets are included.
- `[brain].fallback_models`: OpenRouter tries backup models when the primary is rate-limited.

### Fixed
- A crash on Windows consoles when an LLM reply contained characters outside cp1252 (e.g. U+202F in "6:42 PM").
- Replies are cleaned of markdown, curly quotes and odd spaces before they are printed or spoken.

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
