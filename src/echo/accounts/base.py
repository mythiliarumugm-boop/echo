from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Protocol


def _clock(d: dt.datetime) -> str:
    return d.strftime("%I:%M %p").lstrip("0")


@dataclass(frozen=True)
class Event:
    title: str
    start: dt.datetime
    end: dt.datetime
    location: str = ""
    account: str = ""
    all_day: bool = False

    def describe(self) -> str:
        when = ("all day" if self.all_day
                else f"{_clock(self.start)} to {_clock(self.end)}")
        where = f" at {self.location}" if self.location else ""
        return f"{self.start:%a %d %b}, {when}: {self.title}{where}"


@dataclass(frozen=True)
class Mail:
    id: str
    sender: str
    subject: str
    received: dt.datetime
    unread: bool
    preview: str = ""
    body: str = ""
    account: str = ""

    def describe(self) -> str:
        flag = "unread, " if self.unread else ""
        return (f"[{self.id[-8:]}] {flag}{self.received:%a %d %b %I:%M %p} from {self.sender}: "
                f"{self.subject}")


class CalendarProvider(Protocol):
    name: str

    def events(self, start: dt.datetime, end: dt.datetime) -> list[Event]: ...
    def add_event(self, title: str, start: dt.datetime, end: dt.datetime,
                  location: str = "") -> str: ...


class MailProvider(Protocol):
    name: str

    def recent(self, count: int = 10, unread_only: bool = False) -> list[Mail]: ...
    def search(self, query: str, count: int = 10) -> list[Mail]: ...
    def get(self, mail_id: str) -> Mail | None: ...
    def send(self, to: str, subject: str, body: str) -> str: ...


def day_range(when: str, now: dt.datetime | None = None) -> tuple[dt.datetime, dt.datetime, str]:
    """'today' | 'tomorrow' | 'this week' | 'next week' | 'YYYY-MM-DD' -> [start, end), label."""
    now = now or dt.datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    w = (when or "today").strip().lower()
    if w in ("today", "now", "tonight"):
        return today, today + dt.timedelta(days=1), "today"
    if w == "tomorrow":
        start = today + dt.timedelta(days=1)
        return start, start + dt.timedelta(days=1), "tomorrow"
    if w in ("this week", "week", "upcoming", "next 7 days"):
        return today, today + dt.timedelta(days=7), "in the next 7 days"
    if w == "next week":
        start = today + dt.timedelta(days=7 - today.weekday())
        return start, start + dt.timedelta(days=7), "next week"
    try:
        day = dt.datetime.strptime(w, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"I can't work out the date {when!r}. Try today, tomorrow, "
                         "this week, next week or YYYY-MM-DD.") from exc
    return day, day + dt.timedelta(days=1), f"on {day:%A %d %B}"
