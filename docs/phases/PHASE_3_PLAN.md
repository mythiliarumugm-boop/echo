# Phase 3 — Doing things on the PC (v0.4.0)

Status: **Done, released as v0.4.0 (2026-12-06)** · Started: 2026-11-15 · Previous: [Phase 2](PHASE_2_PLAN.md) (v0.3.0)

## Goals
Echo works with your files where they already are, and does tasks on the PC for you, always asking before anything that changes or could lose data.

## Decisions (2026-11-15)
| Topic | Decision |
|---|---|
| Folders Echo may see | **Downloads, Documents (local + OneDrive), Desktop (OneDrive)**. Nothing else. The Echo project folder is excluded |
| File mode | **Both**: (A) index readable documents *in place*, no copies, and (B) list / find / read / open on request |
| New files | Picked up automatically: re-index at startup, **every 10 min** while running, and on "refresh my files". `find_files` sees new files within 15 s |
| Private files | Hidden, never read or indexed. Detected **by name** (visa, I-94, transcript, resume, bank, medical, immigration, SOF…) and **by content** (filled-in fields: "Date of birth: …", "Passport No: …", "Patient ID: …"). The user chose to keep files named after them visible. `[files].private_words` is available |
| File tasks | Echo **finds the files, reads the list back, asks "yes?"**, then acts. Deletes go to the **Recycle Bin** |
| System controls | Volume and media · apps and windows · brightness, lock, sleep. Lock, sleep and closing apps ask first |
| Voice | **Keep the current Windows voice**. ElevenLabs is removed from the plan |

## Milestones
| # | Branch | Deliverable | Status |
|---|---|---|---|
| 3.1 | `feat/file-access` | `FileAccess` gate. `list_folder`, `find_files`, `read_file`, `open_file`. In-place indexing with private-file filters, remembered skips, background and periodic re-index. Honest "it's private" answers | ✅ |
| 3.2 | `feat/file-actions` | `delete_files` (Recycle Bin), `move_files`, `rename_file`, `create_folder`: `CONFIRM`, list read back before acting, bulk limit | ✅ |
| 3.3 | `feat/system-controls` | Volume / mute / media keys, open / close / switch apps, show desktop, screenshot, brightness, lock, sleep | ✅ |
| 3.4 | `feat/barge-in` | Interrupt Echo while it is speaking; push-to-talk hotkey; wake word | ➡️ moved to Phase 4 |
| — | `chore/release-v0.4.0` | Docs, own-files RAG eval (≥ 16/20), tag | ✅ |

## 3.1 results (live, 2026-11-15)
- 4 folders, **310 visible files**. Visa, I-94, transcripts, resumes, the bank-like SOF form and the immigration letter are hidden.
- In-place indexing: **159 documents, 2,712 passages in 5½ min** first time. Incremental re-run of 205 documents: **5 s**.
- Remembered skips: 34 scans with no text, 8 files over 25 MB, 1 unreadable. A **real medical lab report was caught by its content** (DOB + Patient ID) and kept out. 3 course files wrongly flagged by the first content rule were fixed (form fields with values, not topic words).
- New-file test: created → indexed in **0.4 s** → found by meaning (0.83). Deleted → removed in 0.3 s.
- Conversation: the newest Downloads files, the percolation assignment requirements and a cheat-sheet summary were all answered from real files. "Can you read my visa" → *"I can't access private files like a visa document."*

## 3.2 results (live, 2026-11-15)
"Delete my old draft files in the echo test cleanup folder" → *"Should I move these 3 files to the Recycle Bin: old_draft_1.txt, old_draft_2.txt and old_draft_3.txt?"* → "yes" → only those 3 went to the Recycle Bin, `final_report.txt` was untouched, and the audit log recorded it. In the first attempt the LLM also asked "shall I?" itself, a double confirmation. The prompt now leaves confirmation to the tool. A non-yes answer ("goodbye") was correctly treated as no.

## 3.3 results (live, 2026-11-15)
Real Windows calls checked: brightness read (39 %), volume keys (net-zero test), 15 visible windows enumerated. Conversation: "what's my screen brightness" → 39 %; "volume up a little" / "back down" → ±10 %; "lock my computer" → *"Should I lock the PC now?"* → "no" → not locked.

**Bug found and fixed:** the lock question was asked twice. Groq ran `lock_pc`, then hit its per-minute limit while writing the reply, and the backup brain re-ran the whole request. Side-effect actions could have repeated. Echo now never hands over after actions have run in the turn, and replies from their results.

## Release check (2026-12-06, done by Claude: the user couldn't do a voice test)
| Check | Result |
|---|---|
| Automated tests | ✅ 294 pass, CI green on Python 3.11 and 3.14 |
| Voice mode starts on this PC | ✅ after a fix: it had **crashed** with only 1.3 GB RAM free (offline Whisper load). Now lazy-loaded, failing engines are skipped, and indexing starts 30 s late. Builds in 6 s with 30 skills |
| 12 everyday tasks through the real brain and real folders | ✅ time, find + read HW3, newest screenshots, brightness, volume, "download a song" (honest refusal), "delete my visa" (private, refused), close Notepad → no (not closed), duplicates (22 sets / 298 MB, nothing deleted), remember a fact. Two issues fixed: raw tool text after a rate limit, and an empty reply after opening Notepad |
| **Own-files RAG eval** (`python -m echo.evals.rag`, 20 questions from the user's course documents) | ✅ **20/20 answers correct, 19/20 right document retrieved** (target ≥ 16/20) |
| Work found in progress in the working tree (duplicate finder, Screenshots folders, name ranking, "can't download" rule) | Reviewed, labelled sampled duplicates "very likely identical", tests added, shipped with the user's OK |
| Test data | Test facts and test-conversation summaries Claude created were removed from the user's memory afterwards. The user's own entries were kept |

**Not checked by voice:** spoken input and output on the user's mic and speakers. The text path, start-up of every voice component and the earlier voice test (v0.3) were checked.
