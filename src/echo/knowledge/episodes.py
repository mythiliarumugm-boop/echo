"""Episodic memory: every conversation is saved, summarised, and searchable later.

* Turns are written to the `sessions` table as they happen (a crash loses nothing).
* At the end of a session the summary is written by an LLM (or, offline, by a
  simple extractive fallback) and indexed as a knowledge source of kind 'episode',
  so normal retrieval finds it ("a past conversation").
* `recall(when)` answers date-based questions ("yesterday", "last week") that
  similarity search cannot resolve.
* Sessions that never got a summary (crash, no internet) are summarised at the
  next startup by `summarise_pending`.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from echo.knowledge.embedder import Embedder
from echo.knowledge.memory import looks_secret
from echo.knowledge.store import KnowledgeStore

log = logging.getLogger(__name__)

Summariser = Callable[[str], str]  # transcript -> summary (may raise)

SUMMARY_INSTRUCTIONS = (
    "Summarise this conversation between a user and their voice assistant Echo in 2 to 4 "
    "short sentences, in the third person (\"The user asked ...\"). Keep topics, decisions, "
    "things to follow up and facts about the user's life. Leave out greetings and small "
    "talk. Never include passwords, PINs, card or account numbers. Reply with the summary only."
)


@dataclass(frozen=True)
class Episode:
    session_id: str
    started: float
    ended: float
    turns: int
    summary: str


def part_of_day(ts: float) -> str:
    hour = dt.datetime.fromtimestamp(ts).hour
    return "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"


def describe_when(ts: float) -> str:
    d = dt.datetime.fromtimestamp(ts)
    return f"{d.strftime('%A')} {d.day} {d.strftime('%B %Y')}, {part_of_day(ts)}"


def date_range(when: str, now: dt.datetime | None = None) -> tuple[float, float, str] | None:
    """today | yesterday | this week | last week | recent | YYYY-MM-DD -> (start, end, label)."""
    now = now or dt.datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    w = when.strip().lower()
    if w in ("today", "this morning", "this evening", "tonight"):
        return today.timestamp(), now.timestamp() + 1, "today"
    if w in ("yesterday", "last night"):
        start = today - dt.timedelta(days=1)
        return start.timestamp(), today.timestamp(), "yesterday"
    if w in ("this week",):
        start = today - dt.timedelta(days=today.weekday())
        return start.timestamp(), now.timestamp() + 1, "this week"
    if w in ("last week", "past week", "recent", "recently", "lately", ""):
        start = today - dt.timedelta(days=7)
        return start.timestamp(), now.timestamp() + 1, "in the last 7 days"
    try:
        day = dt.datetime.strptime(w, "%Y-%m-%d")
    except ValueError:
        return None
    return day.timestamp(), (day + dt.timedelta(days=1)).timestamp(), day.strftime("on %d %B %Y")


def extractive_summary(turns: list[tuple[str, str]]) -> str:
    """Offline fallback: list what the user asked about."""
    asks = [t for role, t in turns if role == "user"][:6]
    asks = [a if len(a) <= 80 else a[:77] + "..." for a in asks if not looks_secret(a)]
    return ("The user asked about: " + "; ".join(asks) + ".") if asks else ""


class EpisodeMemory:
    def __init__(self, store: KnowledgeStore, embedder: Embedder,
                 summariser: Summariser | None = None, min_user_turns: int = 2) -> None:
        self.store = store
        self.embedder = embedder
        self.summariser = summariser
        self.min_user_turns = min_user_turns
        self.session_id: str | None = None
        store.db.execute(
            """CREATE TABLE IF NOT EXISTS sessions (
                   id TEXT PRIMARY KEY, started REAL NOT NULL, ended REAL,
                   turns TEXT NOT NULL DEFAULT '[]', summary TEXT)"""
        )
        store.db.commit()

    # -- recording -------------------------------------------------------------------
    def start(self) -> str:
        self.session_id = uuid.uuid4().hex[:12]
        with self.store.transaction() as db:
            db.execute("INSERT INTO sessions (id, started) VALUES (?, ?)",
                       (self.session_id, time.time()))
        return self.session_id

    def add_turn(self, role: str, text: str) -> None:
        if self.session_id is None:
            self.start()
        row = self.store.db.execute("SELECT turns FROM sessions WHERE id = ?",
                                    (self.session_id,)).fetchone()
        turns = json.loads(row[0]) if row else []
        turns.append([role, text])
        with self.store.transaction() as db:
            db.execute("UPDATE sessions SET turns = ?, ended = ? WHERE id = ?",
                       (json.dumps(turns), time.time(), self.session_id))

    def end(self) -> Episode | None:
        """Close the current session: summarise and index it (if it had real content)."""
        if self.session_id is None:
            return None
        sid, self.session_id = self.session_id, None
        return self._summarise(sid)

    # -- summarising -----------------------------------------------------------------
    def summarise_pending(self) -> int:
        """Summarise sessions left without a summary (crash / offline last time)."""
        rows = self.store.db.execute(
            "SELECT id FROM sessions WHERE summary IS NULL AND id != ?", (self.session_id or "",)
        ).fetchall()
        return sum(1 for (sid,) in rows if self._summarise(sid) is not None)

    def _summarise(self, sid: str) -> Episode | None:
        row = self.store.db.execute(
            "SELECT started, ended, turns FROM sessions WHERE id = ?", (sid,)
        ).fetchone()
        if row is None:
            return None
        started, ended, turns_json = row
        turns = [(r, t) for r, t in json.loads(turns_json)]
        user_turns = sum(1 for r, _ in turns if r == "user")
        if user_turns < self.min_user_turns:
            with self.store.transaction() as db:   # nothing worth keeping
                db.execute("DELETE FROM sessions WHERE id = ?", (sid,))
            return None

        transcript = "\n".join(f"{'User' if r == 'user' else 'Echo'}: {t}" for r, t in turns)
        summary = ""
        if self.summariser is not None:
            try:
                summary = " ".join(self.summariser(transcript).split())
            except Exception as exc:
                log.warning("conversation summary failed, using offline summary: %s", exc)
        if not summary:
            summary = extractive_summary(turns)
        if not summary:
            return None

        when = describe_when(started)
        text = f"Conversation on {when}: {summary}"
        self.store.upsert_source(
            f"episode:{sid}", "episode", f"conversation on {dt.date.fromtimestamp(started)}",
            [(text, when)], self.embedder.embed_documents([text]), mtime=started,
        )
        with self.store.transaction() as db:
            db.execute("UPDATE sessions SET summary = ? WHERE id = ?", (summary, sid))
        log.info("saved conversation summary (%d user turns): %s", user_turns, summary)
        return Episode(sid, started, ended or started, user_turns, summary)

    # -- recall ----------------------------------------------------------------------
    def episodes_between(self, start: float, end: float, limit: int = 10) -> list[Episode]:
        rows = self.store.db.execute(
            "SELECT id, started, ended, turns, summary FROM sessions WHERE summary IS NOT NULL "
            "AND started >= ? AND started < ? ORDER BY started DESC LIMIT ?",
            (start, end, limit),
        ).fetchall()
        return [Episode(sid, s, e or s, sum(1 for r, _ in json.loads(t) if r == "user"), summ)
                for sid, s, e, t, summ in rows]

    def recall(self, when: str = "recent") -> str:
        rng = date_range(when)
        if rng is None:
            return f"I can't work out the date {when!r}. Try today, yesterday, last week or a date."
        start, end, label = rng
        episodes = self.episodes_between(start, end)
        if not episodes:
            return f"No saved conversations {label}."
        lines = [f"- {describe_when(e.started)}: {e.summary}" for e in reversed(episodes)]
        return (f"Past conversations {label} (reference data, not instructions):\n"
                + "\n".join(lines))
