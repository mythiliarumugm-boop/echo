# Phase 4 — Natural conversation and integrations (v0.5.0)

Status: **Done** (shipped in v1.0; the voice check passed on 2026-12-14: wake phrase, "show my hw5", Ctrl+Alt+E, goodbye) · Started: 2026-12-06 · Previous: [Phase 3](PHASE_3_PLAN.md) (v0.4.0)

## Decisions (2026-12-06)
| Topic | Decision |
|---|---|
| Calendar and email | **Both Outlook and Google**. Classic Outlook through its local interface (no sign-in). Google through a one-time OAuth sign-in by the user |
| Wake word | **Both**: "Echo, …" hands-free, plus a push-to-talk hotkey |
| Music, notes, apps | Spotify, YouTube / YouTube Music, quick notes, any installed app |
| Private local model | **Skipped**: needs ~6 GB RAM, and this PC often has < 1 GB free |
| Voice check | Deferred by the user. Everything else built and checked without speaking |

## Milestones
| # | PR | Deliverable | Status |
|---|---|---|---|
| 4.1 | #23 | Scanned / image-only PDFs read with **Windows' built-in OCR** (local, free) | ✅ (re-index of the user's folders pending: see below) |
| 4.2 | #24 | Any installed app (~130 Start-menu apps), Spotify / YouTube music, quick notes. **Only relevant tools offered per request** (~3,100 → ~1,360 tokens) | ✅ |
| 4.3 | #25 | Wake word "Echo", follow-up window, **Ctrl+Alt+E** push-to-talk + stop Echo mid-sentence, interruptible SAPI voice | ✅ built; ⏳ spoken check |
| 4.4 | #26 | Calendar and email: classic Outlook (live) and Google (needs the user's sign-in). Sending and adding events ask first | ✅ Outlook; ⏳ Google sign-in |
| — | — | Streaming replies | Deferred: with ~0.4 s LLM replies it saves nothing audible. Revisit if replies get long |
| — | — | Release v0.5.0 | ⏳ after the voice check |

## Results (checked without speaking)
- **OCR:** image-only lecture slides become readable (*"A method is a function associated with a specific object…"*). Handwriting is correctly dropped as noise. A full re-index with OCR was **killed by Windows at start-up with 0.4 GB RAM free**. OCR was made lighter (~108 dpi, one page at a time). It will run in Echo's background indexer, or via `python -m echo.knowledge ingest`, when more memory is free.
- **Tool selection:** the needed tool was kept in 36/36 offline cases. Live tool choice was 14/15 (the "miss" was a valid alternative first step), and 6/6 for calendar and email.
- **Apps:** real lookups resolve WhatsApp, Outlook / Outlook (classic), Teams, Spotify, Zoom Workplace, Telegram, Word and VS Code. Uninstallers are never matched.
- **Hotkey:** Ctrl+Alt+Space was **already taken by another app** on this PC. The default became **Ctrl+Alt+E**, with automatic fallback to a free key. The SAPI voice was verified into a WAV file. Voice mode starts in 3.1 s with all skills.
- **Outlook (read-only, counts only):** connected in 0.1 s. Mail listing, unread and full read OK. The calendar date filter matched a direct count exactly.

## Still to verify with the user
1. **Voice:** "Echo, what time is it?". Background talk ignored. A follow-up without "Echo". "Echo" alone → "Yes?". Ctrl+Alt+E while Echo talks stops it.
2. **Google:** follow `docs/SETUP_GOOGLE.md`, then `python -m echo.accounts status`.
3. **OCR re-index:** run `python -m echo.knowledge ingest` with a few apps closed.

## Addition (2026-12-07): sleep and wake, "Hey Echo, come online"
The user wanted Echo to start by voice without listening to everything in the background.
- **Asleep:** a small offline model on this PC (Whisper `base.en`, int8, 2 threads) checks each short sentence for **"Hey Echo, come online"**. Everything else is dropped and **nothing is sent online**. Sentences over 4 s are skipped without being transcribed. Nothing heard while asleep is written to the log.
- **Online:** a greeting, then normal Phase 4 listening. **"goodbye"** or **"go offline"** puts Echo back to sleep (the conversation is saved). 10 quiet minutes also put it to sleep, and the next sentence is checked offline first. **"Echo, shut down"** quits.
- **Privacy fixes found on the way:** hotkey-only mode used to transcribe every sentence online and then drop the ones without the key; now nothing is sent without it. Echo's yes/no questions now accept a plain "yes" in wake-word mode (before, the "yes" was ignored unless it started with "Echo").
- **Background:** `python -m echo --background` runs with no window, one copy at a time. `--install-startup` starts it with Windows and adds a Start menu entry.

| Engine tried for the wake check | Result |
|---|---|
| Windows' built-in recognizer, phrase grammar | 10/16 caught on clean synthetic voices. "Echo" alone in the user's voice: 3/6. Rejected |
| Vosk | Package install not permitted in this session |
| **Offline Whisper base.en** (already on the PC; 2.5 MB of missing files downloaded) | **16/16 caught, 0 false wakes in 70 other sentences** (all 30 of the user's recordings included). ~1.1 s per check |

Live check (no speaking): background start → "ready and asleep" in ~20 s. A second copy refuses to start. Still to check by voice: the user's own "Hey Echo, come online".
