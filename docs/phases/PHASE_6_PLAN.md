# Phase 6+ — Show it, study with it, apply with it (v1.1 → v1.3)

Status: **Phase 6 in progress** (the orb is built and hooked into Echo, and the README has its demo GIF; still to do: ripples with your voice inside Echo, ; a live demo GIF of Echo at work is in the README) · Written: 2026-12-10 · Previous: [Phase 5](PHASE_5_PLAN.md) (v1.0)

## Why this order
Echo is mainly a **portfolio project**: most people will see the README and a short demo, not run the code. So the order is:
1. what people **see** (the orb and a demo),
2. what makes Echo **useful for school** (studying),
3. the most sensitive feature last (resumes and jobs).

Each phase ships on its own and is small enough to finish in a few sessions.

| Phase | Version | Theme | Done when |
|---|---|---|---|
| 6 | **v1.3 ✅** | **The orb + demo**: a visual presence on screen, plus a README that shows it | The orb reacts to listening, thinking and speaking. A 30–60 s demo GIF/video is in the README |
| 7 | **v1.3 ✅** | **Study helper**: class notes and quizzes from your own material | Notes from a lecture recording; a 5-question quiz from a slide deck, graded by voice |
| 8 | **v1.3 ✅** | **Resume helper**: match resumes to job posts, draft tailored versions | A job post gets a match score, the gaps and a tailored draft. **Echo never submits an application** |

---

## Phase 6 — The orb (v1.1)
An original, **shapeless** blue light (layers of light whose edges keep flowing, not a ball) that appears in the middle of the screen when Echo wakes. **The orb itself pulses with Echo's voice**: the window stays still and only the shape moves, like the voice mode of chat assistants. The design is Echo's own, not a copy of any film's interface.

### States
| Echo is… | The orb |
|---|---|
| asleep | hidden |
| awake, listening | soft "breathing" glow; ripples with **your** voice level (from the microphone) |
| thinking | slow swirl / rotating light |
| speaking | **pulses with Echo's voice**: size and glow follow the loudness, about 30 times a second |
| doing a screen task | shrinks to a small corner badge, so it never covers the window Echo is working in |
| error / offline mode | brief colour change (e.g. amber), with the spoken notice |

### How it works
- **The window:** a borderless, transparent, always-on-top window. It is **click-through and never takes focus**, so it can't steal typing or block a click. The agent's perception ignores it (it's Echo's own window).
- **Drawing:** PySide6 (Qt) with a radial gradient and a few layered rings. Animation runs at 60 fps on its own thread, so the voice and the brain are never slowed down.
- **Voice level:** the speech is rendered to audio first and played by Echo itself. While it plays, the loudness of each short chunk (RMS) drives the pulse. This keeps "barge-in" (interrupting Echo) working.
- **Events:** the orchestrator already knows when Echo wakes, listens, thinks, speaks and sleeps. Those states are published to the orb through a small event bus, so the orb has no other ties to the rest of Echo.
- **Settings:** `[orb] enabled`, `size`, `position` (`center` / `corner`), `colour`. `--no-orb` turns it off.

### Milestones
| # | Deliverable | Done when |
|---|---|---|
| 6.1 | State events from the orchestrator (wake, listen, think, speak, sleep, task) | Unit tests see the right event sequence for a conversation |
| 6.2 | The orb window: transparent, click-through, never focused, states and animation | Live: no focus stolen during a Notepad screen task; 60 fps with under 5 % CPU |
| 6.3 | Voice-reactive: TTS played by Echo, with loudness driving the pulse; mic level while listening | Live: the pulse follows the speech; barge-in still stops Echo within 1 s |
| 6.4 | **Portfolio polish**: a demo GIF/video, an architecture diagram and a "features" section at the top of the README | A visitor understands Echo in 30 s |

---

## Phase 7 — Study helper (v1.2)
- **Lecture notes** ✅: "Echo, take notes for this class" records and transcribes, then saves a summary (key points, definitions, to-dos) to Echo Notes. **Record only where the instructor allows it.** No audio is ever saved: it is transcribed in memory, on this PC by default.
- **Quiz me** ✅: "Quiz me on the Union-Find slides" asks 5 questions from your own files (the knowledge index), hears your answer, says if it's right and points to the page.
- **Explain** ✅: "Explain path compression like I'm new to it", using your slides as the source and naming the page.
- **Study plan** ✅: with the calendar tools (asking first), "plan 3 study sessions before Friday's exam".

Done when: notes from one real lecture recording, and a quiz from one slide deck, graded by voice.

**Done (2026-12-18):** every feature passed an end-to-end run with the real speech recognition, language model, skills and voice (speech fed straight into the recorder; notes in a sandbox). The user also tried the quiz, explain and lecture notes by voice.

---

## Phase 8 — Resume helper (v1.3)
**Privacy first:**
- Resumes are hidden from Echo today. This phase reads them only from one folder you choose (`[resumes].folder`), and only when you ask.
- Resume text is sent to the cloud model to compare it with a job post. Echo says so the first time, and you can choose a local model instead.

Features:
- **Match** ✅ (the job post comes from the clipboard): "How well do my resumes fit this job?" (a pasted link or the page open in Chrome) gives a score per resume, the matching skills and the missing ones.
- **Tailor** ✅: writes a tailored resume draft and a cover letter draft to Documents, as Word files. You review and edit them.
- **Track** ✅: a simple list of jobs you've looked at, with the match score and status.
- **Applying stays with you.** Echo never submits an application, sends an email to an employer or creates accounts. A stretch goal: Echo fills in an application form on screen **and stops before Submit** (the safety layer already asks before any submit button).

**Not in scope:** auto-applying to jobs. A submitted application can't be taken back, and job sites usually forbid bots.

Done when: one real job post gets a score, the gaps and a tailored draft, with nothing sent anywhere.

**Done (2026-12-18):** checked end to end with a made-up resume and job post: a score with the real gaps, both drafts and the job list, with consent asked once and nothing sent.
