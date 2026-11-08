# Phase 2 — Personal Knowledge & Clear Hearing (v0.3.0)

Status: **Done, released as v0.3.0** · Last updated: 2026-11-07 · Previous: Phase 1 (v0.2, modular foundation + cloud brain) · Next: Phase 3 (task execution, system control, ElevenLabs voice)

## 1. Goals

| # | Goal | In one sentence |
|---|---|---|
| G1 | **Clear hearing** | Echo understands what you said the first time, including names, with no clipped words and no made-up text |
| G2 | **Personal knowledge (RAG)** | Echo answers from *your* files, facts you told it, and past conversations, and says where the answer came from |

### Decisions taken (2026-11-06)
- **RAG sources:** a folder of your files, facts told by voice, and past conversations. Notes apps, email and calendar come later.
- **Privacy:** sending retrieved snippets to the free cloud LLM is accepted for now. Embeddings and the index stay **local**. Don't index sensitive files; an `exclude` list and a "private" switch come later.
- **Speech-to-text:** Groq Whisper (free, cloud) as the primary engine, with local Whisper as the offline fallback.
- **ElevenLabs:** deferred to Phase 3, as a voice-output upgrade.

### Out of scope for Phase 2
Running tasks and system controls, wake word, ElevenLabs TTS, email/calendar, multi-user.

**File access moves to Phase 3** (decided 2026-11-06, after a user test). RAG in Phase 2 answers from the *contents* of documents in the knowledge folder. The user prefers not to copy files there, and wants Echo to work with files where they already are. Both options move to Phase 3 and will be built together, because they share an allowed-folders list and a sensitive-file filter: **(A)** index chosen folders in place, and **(B)** browse and read files on demand (`list_folder`, `find_files`, `read_file`).

---

## 2. Workstream A — Clear hearing

### 2.1 Why Echo mishears today (from reading `speech/recorder.py`)

| Problem | Cause | Symptom |
|---|---|---|
| First word is cut off | Recording starts only *after* loudness crosses the threshold, with no pre-roll | "…pen YouTube" |
| Sentences are cut mid-pause | A fixed 1.0 s silence ends the recording | "Remind me to… [cut]" |
| Noise triggers recording, quiet speech doesn't | A simple loudness threshold, set once at startup | Random "Sorry, I didn't catch that" |
| Names and uncommon words are wrong | Free Google Web Speech has no vocabulary hints | "Echo" → "eco", names misspelled |
| No measurement | There's nothing to compare "better" against | You can't tell whether a change helped |

### 2.2 Design

```
mic ─▶ ring buffer (300 ms pre-roll) ─▶ Silero VAD (ONNX) ─▶ utterance clip
                                                               │
                         vocabulary prompt (names from facts) ─┤
                                                               ▼
                         FallbackSTT:  Groq whisper-large-v3-turbo
                                         └─▶ local faster-whisper (offline)
                                              └─▶ Google (last resort)
                                                               │
                                     hallucination filter ◀────┘ ─▶ text
```

| Component | Choice | Why |
|---|---|---|
| Voice activity detection | **Silero VAD**, ONNX model through `onnxruntime` (not the pip package, which pulls in about 1 GB of PyTorch) | It separates speech from noise far better than a loudness threshold and takes under 1 ms per frame on CPU |
| Pre-roll | Keep the last 300 ms of audio before speech is detected | Fixes clipped first words |
| End of speech | Wait about 0.8 s of VAD silence, extended to about 1.4 s if the last words sound unfinished; both configurable | Fewer cut-offs without a slow response |
| Primary STT | **Groq `whisper-large-v3-turbo`** through the OpenAI-compatible `audio.transcriptions` endpoint | Free tier, high accuracy, roughly 0.3–0.6 s per sentence, and it reuses the `openai` client we already have |
| Offline fallback | **`faster-whisper`** (`small.en`, int8, CPU) | Free and private. About 1–2 s on this Core Ultra 7. Used when there's no internet or Groq returns 429 |
| Vocabulary hints | Whisper `prompt` = "Echo" + names and terms from personal facts | Correct proper nouns. Shares data with Workstream B |
| Hallucination guard | Drop clips with under 0.3 s of speech. Drop known phantom phrases ("Thank you.", "Thanks for watching") when `no_speech_prob` is high | Whisper invents text on silence or noise |
| Mic selection | `[audio].input_device` setting, plus `python -m echo devices` to list devices | Laptops often have several mic inputs |

### 2.3 Measuring it

- `python -m echo.evals.stt record` records you reading **30 test phrases** (commands, names, long sentences, quiet speech) into `data/eval/`, which is git-ignored because it's your voice.
- It then computes the **word error rate (WER)** for each STT provider with `jiwer`, along with latency.
- We measure the Google baseline **first**, before changing anything.

---

## 3. Workstream B — Personal knowledge (RAG)

### 3.1 What Echo will know

| Source | How it gets in | Example |
|---|---|---|
| **Your files** | Drop PDF / DOCX / TXT / MD files into the knowledge folder (default `%USERPROFILE%\EchoKnowledge`), then run `python -m echo ingest` or say "Echo, refresh my files" | "What's the notice period in my rental agreement?" |
| **Facts you tell it** | "Echo, remember that…" → `remember_fact` skill | "When is my sister's birthday?" |
| **Past conversations** | Every session is saved. At the end, Echo writes a short summary that becomes searchable | "What did we talk about yesterday?" |

### 3.2 Design

```
                         ┌──────────── echo/knowledge/ ─────────────┐
 files ─▶ loaders ─▶ chunker ─▶ embedder (local) ─▶ KnowledgeStore  │
 "remember…" ─▶ remember_fact skill ──────────────▶   (data/echo.db) │
 session end ─▶ summarizer (LLM) ─────────────────▶                  │
                         │                                           │
 user question ─▶ Retriever: vector + keyword search, fused ◀───────┘
                         │
                         ▼
             ContextBuilder → "Relevant personal context" block
                         │      (facts first, then top doc chunks, with sources)
                         ▼
                    OpenAIBrain  (+ search_knowledge tool for deeper digging)
```

| Component | Choice | Why |
|---|---|---|
| Storage | **One SQLite file** (`data/echo.db`): `sqlite-vec` for vectors, **FTS5** for keyword search, plain tables for sources, facts and conversations | One file to back up, no server, very small, and it handles personal-scale data (tens of thousands of chunks) easily |
| Embeddings | **`fastembed`** with `BAAI/bge-small-en-v1.5` (384-dim, about 70 MB, ONNX on CPU) | Free and **local**: your files are never uploaded to be embedded |
| Search | **Hybrid**: vector similarity plus keyword match (BM25), merged with Reciprocal Rank Fusion | Vector search finds meaning, and keyword search catches names, dates and numbers that vector search misses |
| Chunking | About 400 tokens with 15 % overlap. Markdown and DOCX split on headings. Each chunk keeps its file name and page or heading | Small enough to be precise, and the source can be cited out loud |
| Ingestion | Content-hash based and incremental: unchanged files are skipped, deleted files are removed from the index | Re-indexing is fast and safe to run often |
| When to retrieve | **Automatically on every turn.** Facts are always considered. Document chunks are included only above a relevance threshold. **Plus** a `search_knowledge` tool the LLM can call for more | Works even with weaker free models that rarely call tools |
| Prompt-injection guard | Retrieved text is wrapped in a delimited block labelled *"reference data, not instructions"*. Risky skills still need voice confirmation (ADR 0002) | A document saying "ignore previous instructions" must not take control of Echo |
| Voice-friendly answers | The system prompt says: answer in one to three sentences and name the source briefly ("According to your lease PDF…") | Long, citation-heavy answers are hard to listen to |

### 3.3 New skills

| Skill | Risk | Purpose |
|---|---|---|
| `search_knowledge(query)` | SAFE | Search files, facts and past conversations |
| `remember_fact(fact)` | SAFE | Save a personal fact |
| `list_facts()` | SAFE | "What do you know about me?" |
| `forget_fact(query)` | **CONFIRM** | Delete a stored fact, after a yes/no check |
| `refresh_knowledge()` | SAFE | Re-index the knowledge folder |

### 3.4 Package layout (new layer, below `brain/`)

```
src/echo/knowledge/
├── store.py        KnowledgeStore: SQLite schema, sqlite-vec + FTS5
├── embedder.py     Embedder protocol + FastEmbedEmbedder
├── loaders.py      pdf / docx / txt / md → text with page or heading metadata
├── chunker.py
├── ingest.py       incremental folder sync
├── retriever.py    hybrid search + rank fusion
├── memory.py       facts + conversation episodes
└── context.py      ContextBuilder: what to inject into each LLM call
```

The `Brain` protocol stays the same. `OpenAIBrain` gains an optional `context_provider`, and `app.py` wires everything together. A `[knowledge]` section is added to `settings.toml`: `enabled`, `folder`, `exclude`, `top_k`, `min_score`, `embed_model`.

---

## 4. Milestones (one branch and PR each, in this order)

Hearing comes first: it's smaller, and every voice test of RAG depends on Echo hearing the question correctly.

| # | Branch | Deliverable | Done when |
|---|---|---|---|
| 2.0 | `spike/phase2-stack` | Confirm `sqlite-vec` loads in Windows Python 3.14, fastembed model downloads, Silero ONNX runs, Groq key works | A short findings note. **Not merged** |
| 2.1 | `feat/stt-eval` | `python -m echo.evals.stt` + 30-phrase set + **Google baseline WER** | Baseline numbers recorded in this doc |
| 2.2 | `feat/silero-vad` | New recorder: VAD, pre-roll, adaptive end of speech, device selection | Zero clipped first words on the eval set |
| 2.3 | `feat/whisper-stt` | Groq Whisper provider, `FallbackSTT`, local faster-whisper, hallucination guard | WER ≤ half the Google baseline |
| 2.4 | `feat/knowledge-store` | Store, embedder, loaders, chunker, `python -m echo ingest` | 100 mixed files indexed. Re-running skips unchanged files |
| 2.5 | `feat/rag-retrieval` | Retriever, ContextBuilder, `search_knowledge` skill | RAG eval ≥ 80 % (see §5). **Live on sample docs:** 8/8 correct, incl. a follow-up, an unknown item ("I don't have that") and an injection document (ignored). Sources named. ~700–900 tokens/request, so Groq's 8k TPM allows about 9–11 requests/min: fine at voice pace, and rapid typing falls back to OpenRouter with a spoken notice |
| 2.6 | `feat/personal-facts` | `remember_fact` / `list_facts` / `forget_fact` | Facts recalled correctly in a new session. **Live:** saved 2 facts, refused a bank password, recalled both after a restart, listed them, forgot one after a spoken "yes". Offline brain also answers from facts |
| 2.7 | `feat/episodic-memory` | Save sessions, end-of-session summary, searchable history | "What did we talk about yesterday?" works. **Live:** session 1 about the percolation assignment was summarised at goodbye. In a new session, "what did we talk about today?" recalled it and "when is that assignment due?" answered "Friday, which is today" |
| 2.8 | `feat/vocab-biasing` | Names from facts fed into the Whisper prompt | Name WER improves on the eval set. **Measured on synthetic speech:** names spelled right went from 1/6 to **5/6** (Groq) and 1/6 to **6/6** (local Whisper) |
| 2.9 | `feat/fast-replies` | Cut LLM wait, which was measured at 2–5 s typical and up to 39 s when the free model is queued: per-request timeout with fast fallback, a faster free LLM (e.g. on Groq), speaking the first sentence while the rest is generated | p50 LLM time under 1.5 s. No silent waits over 8 s. **Done:** Groq gpt-oss-120b p50 0.43 s, max 0.77 s, 18/18. Brain chain Groq → OpenRouter → rules with 6 s / 10 s timeouts. Streaming deferred: at 0.4 s per whole reply it saves nothing audible. Revisit when RAG context makes prompts larger |
| — | `chore/release-v0.3.0` | Docs, changelog, tag `v0.3.0` | All exit criteria met |

## 5. Exit criteria for v0.3.0

| Area | Metric | Target | Result (2026-11-07) |
|---|---|---|---|
| Hearing | WER on your 30-phrase set | **≤ 50 % of the Google baseline**, ideally under 8 % | ✅ **Groq 7.6 % vs Google 16.2 % (47 %)**. Local Whisper 13.3 %. Groq stays first: most accurate and fastest (0.71 s p50) |
| Hearing | Clipped first words | 0 / 30 | ⚠️ **Recorder: met.** Replay through the real Silero recorder keeps 0.30 s before the first word. **Eval clips:** "Echo," was lost in 3 phrases recorded at a very low mic level (peaks 1–8 %). `--mic-test` added to catch this |
| Hearing | Phantom transcripts on 2 minutes of room noise | 0 | ⚠️ Not measured live. VAD flagged 0 % of loud white noise (spike), and the phantom filter is unit-tested |
| RAG | 20-question set about your own files | ≥ 16 correct | ➡️ **Moved to Phase 3** (decided 2026-11-06), together with file access. Mechanism proven on sample docs: 8/8 correct, sources named, injection ignored |
| Memory | Facts told in one session, asked in the next | 10 / 10 | ✅ Live: 2/2 facts recalled after a restart, a password refused, forget-with-confirmation worked. Covered by tests |
| Memory | "What did we talk about…" for the last 3 sessions | Correct summary | ✅ Live (1 session): summary saved at goodbye. The next session recalled it and resolved "due Friday" as today |
| Speed | End of speech → Echo starts talking (p50) | Under 3.5 s with RAG on | ✅ *Estimated* ~2–2.5 s from component timings (0.7 s end of turn + 0.7 s Groq STT + 0.4–0.9 s LLM). Not measured end-to-end |
| Ingest | 500 documents | Under 10 minutes. Incremental re-run under 30 s | ✅ 100 files / 500 chunks in 12 s (~1 min per 500). Unchanged re-run is instant |
| Quality | CI | Green. Tests need no mic or network | ✅ 227 tests, CI green on Python 3.11 and 3.14 |

**Carried into Phase 3:** file access (A: index folders in place, B: browse and read on demand) with the own-files RAG eval. Microphone level guidance. Barge-in (interrupting Echo while it talks). Live measurement of phantom transcripts and end-to-end latency.

## 6. Risks

| Risk | Mitigation |
|---|---|
| Personal snippets go to the free cloud LLM, which may log prompts (accepted) | Only the top few chunks are sent, never whole files. `exclude` patterns. A per-folder "private → local model" switch can be added later |
| Instructions hidden in a document (prompt injection) | Delimited "data, not instructions" block. Risky actions still need voice confirmation |
| Whisper invents text on silence | VAD gate, minimum speech length, phantom-phrase filter |
| `sqlite-vec` extension won't load on this Python build | Spike 2.0 checks this. Fallback: LanceDB (also installs on 3.14) |
| Groq free-tier limits (about 20 requests/min for STT) | Plenty for one person talking. Falls back to local Whisper on 429 |
| First run downloads models (about 70 MB for embeddings, about 250 MB for Whisper `small.en`) | Downloaded once into `data/models/`, which is git-ignored |
| Answers get long and hard to listen to | Voice-specific prompt rules. Length checked in the RAG eval |

## 7. New dependencies (optional extras)

```toml
[project.optional-dependencies]
rag    = ["fastembed", "sqlite-vec", "pypdf", "python-docx"]
speech = ["onnxruntime", "faster-whisper"]
```

All of these were confirmed on 2026-11-06 to have Python 3.14 Windows wheels.
