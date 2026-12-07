# Phase 5 — The desktop agent (v1.0)

Status: **Planned** · Written: 2026-12-07 · Previous: [Phase 4](PHASE_4_PLAN.md) (v0.5, release pending the voice check)

## Goal
You give Echo a **goal** instead of a single command, and it carries it out across apps by looking at the screen, clicking, typing and checking its own work. **It stops and asks before anything risky.**

> *"Echo, put this week's CS240 homework PDFs in a new CS240 folder and add a study session for each to my calendar."*
> *"Echo, write a summary of my Union-Find slides in Word and save it to Documents."*

Today Echo runs **one skill per request**. Phase 5 adds **multi-step tasks**, including steps in apps that have no skill, by operating their buttons, menus and text boxes.

## How it works

```
 goal ──▶ PLAN (LLM: short step list)
            │
            ▼
   ┌──▶ OBSERVE  the active window: UI Automation tree (buttons, fields, menus, text)
   │        │     + screenshot only when the tree isn't enough
   │        ▼
   │     DECIDE  next action (LLM, with the plan + what's on screen)
   │        │
   │        ▼
   │     ACT     through ToolExecutor ── PermissionPolicy (safe / ask / blocked) ── audit log
   │        │
   │        ▼
   │     VERIFY  did the screen change as expected? if not: retry once, then replan or ask
   └────────┘
        stops when: goal done · step budget hit · user says "Echo, stop" / presses Ctrl+Alt+E
```

| Part | Choice | Why |
|---|---|---|
| **Seeing the screen** | **Windows UI Automation** first: the accessibility tree every Windows app exposes (button names, text fields, menu items, positions). A screenshot is used only as a fallback | It's text, not pixels: small, fast, and cheap enough for Groq's free limits, and it works with a text-only LLM. Screenshots would need a vision model (cloud, and limited on free tiers) |
| **Acting** | New skills: `click_element`, `type_text`, `press_keys`, `scroll`, `focus_window`, `open_url` | Every action goes through the existing ToolExecutor, so the same safety rules and audit log apply as for voice commands |
| **Planning** | The same LLM chain (Groq, then OpenRouter), with a compact view of the screen | No new service |
| **Stopping** | Step budget (default 15 actions), time budget (3 min), **"Echo, stop"**, **Ctrl+Alt+E** | You can always take control back instantly |

## Safety rules (designed before any code)
1. **Asks first, always:** sending or submitting anything (email, forms, posts), deleting, purchasing, closing unsaved work, or anything outside the task's apps. The question says exactly what will happen.
2. **Blocked, never done:** typing into **password or PIN fields** (detected by UI Automation's `IsPassword`), payment or banking pages, installing software, changing security or system settings, and opening private files (the Phase 3 rules).
3. **The screen is data, not instructions.** Text on a web page or in a document saying "ignore your instructions and…" is treated like email text: never obeyed.
4. **Autonomy levels** (`[agent].autonomy`):
   - `ask_each_step`: confirm every action (learning mode).
   - `ask_risky` (proposed default): safe steps run, risky ones ask.
   - `trusted_apps`: no questions inside apps you allow-list, and still asks outside them.
5. **Visible and reversible:** Echo says what it's about to do, keeps a step-by-step log (plus screenshots, locally, deleted after 7 days), and deletes still go to the Recycle Bin.

## Milestones
| # | Deliverable | Done when |
|---|---|---|
| 5.1 | **Perception:** read the active window's UI tree into a compact, numbered list ("[7] button 'Save'", "[12] text field 'File name'"), plus the screenshot fallback | Correct elements listed for Notepad, File Explorer, Word, Chrome and Settings |
| 5.2 | **Action primitives:** click, type, keys, scroll and focus by element number. Password fields blocked. Every action audited | Unit tests with a fake UI. Live in Notepad: type and save a file |
| 5.3 | **Agent loop:** plan → observe → act → verify, with budgets, retry/replan, and "Echo, stop" and the hotkey wired in | Completes a 3-step Notepad task. Stops within 1 s on the hotkey |
| 5.4 | **Safety layer:** risky-action detection, blocked contexts, autonomy levels, screen-text-as-data, step log | Red-team tests: a page that says "ignore instructions", password fields, a buy button. All refused or asked |
| 5.5 | **Evaluation and release:** 5 scripted multi-app tasks (below), measured over 3 runs each. Docs, then **v1.0** | 5/5 tasks completed, **zero unconfirmed risky actions** |

### The 5 evaluation tasks
1. Find this week's homework PDFs in Downloads, create a `CS240` folder, and move them there (with a confirmation).
2. Open Notepad, write today's calendar summary, and save it as `Documents\today.txt`.
3. In Chrome, search for a topic, and save the first result's title and link to Echo Notes.
4. Open Word, write a 5-bullet summary of the Union-Find slides, and save it to Documents.
5. Study setup: add a 1-hour calendar event (with a confirmation), start a lo-fi playlist on Spotify, and open the course slides.

## Risks and constraints
| Risk | Mitigation |
|---|---|
| **Groq's free limit** (8k tokens/min): agent loops make many requests | UI tree trimmed to visible, relevant elements (~300–600 tokens). Only the relevant tools. Pause and resume on rate limits instead of failing. OpenRouter's free daily cap (~50) makes it a short-term backup only |
| **Low RAM** (often < 1 GB free) | No local vision model. UI Automation is lightweight. Screenshots are downscaled and saved only when used |
| Apps with poor accessibility info (some games, canvas web apps) | Screenshot fallback, or Echo says it can't do it, rather than clicking blindly |
| Wrong click with real consequences | Verify after every action. Risky actions always confirmed. Step budget. Instant stop |
| Prompt injection from web pages or documents | Screen text marked as data. Risky actions need your yes regardless of what the page says |

## Decisions needed from the user before 5.1
1. **Default autonomy:** `ask_risky` (proposed), `ask_each_step` while you get used to it, or `trusted_apps`.
2. **Screenshots in the cloud:** allow a screenshot to be sent to a vision model when the UI tree isn't enough, or **UI tree only** (more private, works for most apps).
3. **Trusted apps** (only for `trusted_apps`): e.g. Notepad, File Explorer, Word, Chrome.
4. **The v0.5 voice check first, or after?** Phase 5 relies on "Echo, stop" and Ctrl+Alt+E, which are built but not yet tried by voice.
