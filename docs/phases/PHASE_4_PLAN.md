# Phase 4 — Natural conversation and integrations (v0.5.0)

Status: **Built; release waiting for the user's voice check** · Started: 2026-12-06 · Previous: [Phase 3](PHASE_3_PLAN.md) (v0.4.0)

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
