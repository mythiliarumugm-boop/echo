"""Phase 7: "Plan 3 study sessions before Friday's exam".

The times are worked out here, not by the language model: Echo reads your calendar, spreads
the sessions over the days before the exam (the last one the day before), keeps clear of
your events with a short buffer, and stays inside your study hours. It reads the exact
times back and adds them only after you say yes.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable, Sequence
from typing import Any

from echo.skills.base import Risk

log = logging.getLogger(__name__)

BUFFER = dt.timedelta(minutes=15)   # around events: time to get there and back
STEP = dt.timedelta(minutes=15)     # sessions start on the quarter hour
MAX_SESSIONS = 7


def _clock(t: dt.datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0")


def parse_hours(spec: str) -> tuple[dt.time, dt.time]:
    """'09:00-21:00' -> (09:00, 21:00)."""
    try:
        first, last = (dt.time.fromisoformat(p.strip()) for p in spec.split("-"))
    except ValueError as exc:
        raise ValueError(f"study hours {spec!r} should look like 09:00-21:00") from exc
    if first >= last:
        raise ValueError(f"study hours {spec!r}: the start must be before the end")
    return first, last


def _round_up(t: dt.datetime) -> dt.datetime:
    t = t.replace(second=0, microsecond=0)
    extra = t.minute % 15
    return t + dt.timedelta(minutes=15 - extra) if extra else t


def first_free(day: dt.date, busy: Sequence[tuple[dt.datetime, dt.datetime]],
               length: dt.timedelta, hours: tuple[dt.time, dt.time],
               not_before: dt.datetime) -> dt.datetime | None:
    """The earliest start on `day` with `length` free (plus buffers), within `hours`."""
    start = max(dt.datetime.combine(day, hours[0]), _round_up(not_before))
    end_of_day = dt.datetime.combine(day, hours[1])
    while start + length <= end_of_day:
        clash = [e for s, e in busy if s - BUFFER < start + length and start < e + BUFFER]
        if not clash:
            return start
        start = _round_up(max(e for e in clash) + BUFFER)
    return None


def spread(n_days: int, sessions: int) -> list[int]:
    """Which day indexes to try first: evenly apart, the last one always included."""
    if sessions >= n_days:
        return list(range(n_days))
    if sessions == 1:
        return [n_days - 1]
    step = (n_days - 1) / (sessions - 1)
    return sorted({round(n_days - 1 - i * step) for i in range(sessions)})


class StudyPlanner:
    def __init__(self, calendars: Sequence[Any], hours: tuple[dt.time, dt.time],
                 now: Callable[[], dt.datetime] = dt.datetime.now) -> None:
        self.calendars = list(calendars)   # the first one is written to
        self.hours = hours
        self.now = now
        self._pending: dict[tuple, tuple[dt.datetime, list[dt.datetime]]] = {}

    def plan(self, subject: str, before: str, sessions: int = 3,
             minutes: int = 60) -> list[dt.datetime]:
        try:
            exam = dt.date.fromisoformat(str(before).strip()[:10])
        except ValueError as exc:
            raise ValueError(f"{before!r} isn't a date like 2026-12-18") from exc
        now = self.now()
        if exam <= now.date():
            raise ValueError("that date is today or already past, so there are no days "
                             "left to plan")
        sessions = max(1, min(int(sessions or 3), MAX_SESSIONS))
        length = dt.timedelta(minutes=max(15, min(int(minutes or 60), 240)))
        days = [now.date() + dt.timedelta(days=i) for i in range((exam - now.date()).days)]
        start = dt.datetime.combine(days[0], dt.time())
        events = [e for cal in self.calendars
                  for e in cal.events(start, dt.datetime.combine(exam, dt.time()))]
        busy = sorted((e.start, e.end) for e in events if not getattr(e, "all_day", False))

        chosen: list[dt.datetime] = []
        preferred = spread(len(days), sessions)
        order = preferred + [i for i in reversed(range(len(days))) if i not in preferred]
        for rounds in range(2):   # second round: a second session on a day, if needed
            for i in order:
                if len(chosen) == sessions:
                    break
                taken = [(t, t + length) for t in chosen]
                if rounds == 0 and any(t.date() == days[i] for t in chosen):
                    continue
                slot = first_free(days[i], busy + taken, length, self.hours, now + STEP)
                if slot is not None:
                    chosen.append(slot)
        if not chosen:
            raise ValueError(f"your calendar has no free {length.seconds // 60} minutes "
                             "in your study hours before then")
        return sorted(chosen)

    # -- the skill -------------------------------------------------------------------
    # Echo's executor calls risk_for (twice), then the yes/no question, then the skill. The
    # plan is made once in that sequence, so the times read back are exactly the ones added.
    @staticmethod
    def _key(args: dict) -> tuple:
        return (str(args.get("subject")), str(args.get("before")), args.get("sessions"),
                args.get("minutes"))

    def _planned(self, args: dict) -> list[dt.datetime]:
        key = self._key(args)
        made, times = self._pending.get(key, (None, None))
        if made is None or self.now() - made > dt.timedelta(minutes=2):
            times = self.plan(str(args.get("subject")), str(args.get("before")),
                              args.get("sessions") or 3, args.get("minutes") or 60)
            self._pending[key] = (self.now(), times)
        return times

    def risk_for(self, args: dict) -> tuple[Risk, str]:
        """Can't be planned: refused with the reason, and no yes/no question is asked."""
        try:
            self._planned(args)
        except ValueError as exc:
            return Risk.BLOCKED, f"I can't plan that: {exc}"
        return Risk.CONFIRM, ""

    def question(self, args: dict) -> str:
        times = self._planned(args)
        minutes = int(args.get("minutes") or 60)
        listed = "; ".join(f"{t:%A %d %B} at {_clock(t)}" for t in times)
        wanted = max(1, min(int(args.get("sessions") or 3), MAX_SESSIONS))
        short = f" (only {len(times)} fit)" if len(times) < wanted else ""
        return (f"Should I add {len(times)} {minutes}-minute study sessions for "
                f"{args.get('subject')}{short} to your calendar: {listed}?")

    def add(self, subject: str, before: str, sessions: int | None = None,
            minutes: int | None = None) -> str:
        args = {"subject": subject, "before": before, "sessions": sessions, "minutes": minutes}
        made, times = self._pending.pop(self._key(args), (None, None))
        if times is None:   # never add times that weren't read back
            return "Not done: I need to read the times back to you first."
        length = dt.timedelta(minutes=int(minutes or 60))
        cal = self.calendars[0]
        for n, t in enumerate(times, 1):
            cal.add_event(f"Study: {subject} ({n}/{len(times)})", t, t + length)
        listed = "; ".join(f"{t:%a %d %b} at {_clock(t)}" for t in times)
        return f"Added {len(times)} study sessions for {subject}: {listed}. Good luck!"
