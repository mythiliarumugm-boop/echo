"""Phase 7.4: study sessions planned around a fake calendar (no real events are added)."""

from __future__ import annotations

import datetime as dt

import pytest

from echo.accounts.base import Event
from echo.core.executor import ToolExecutor
from echo.core.safety import PermissionPolicy
from echo.skills.base import SkillRegistry
from echo.study import register_study_skills
from echo.study.plan import StudyPlanner, first_free, parse_hours, spread

HOURS = parse_hours("09:00-21:00")
NOW = dt.datetime(2026, 12, 14, 10, 7)    # Monday morning


def at(day: int, hour: int, minute: int = 0) -> dt.datetime:
    return dt.datetime(2026, 12, day, hour, minute)


class FakeCalendar:
    name = "outlook"

    def __init__(self, events=()):
        self.list = list(events)
        self.added: list[tuple[str, dt.datetime, dt.datetime]] = []

    def events(self, start, end):
        return [e for e in self.list if e.start < end and e.end > start]

    def add_event(self, title, start, end, location=""):
        self.added.append((title, start, end))
        return "added"


def planner(events=(), now=NOW):
    cal = FakeCalendar(events)
    return StudyPlanner([cal], HOURS, now=lambda: now), cal


def test_parse_hours():
    assert parse_hours("08:30-22:00") == (dt.time(8, 30), dt.time(22))
    for bad in ("nine to five", "21:00-09:00"):
        with pytest.raises(ValueError):
            parse_hours(bad)


def test_spread_keeps_the_day_before_and_spaces_out():
    assert spread(4, 3) == [0, 2, 3]   # Mon, Wed, Thu before a Friday exam
    assert spread(4, 1) == [3]
    assert spread(2, 5) == [0, 1]


def test_first_free_steps_round_events_with_a_buffer():
    busy = [(at(15, 9), at(15, 10, 30)), (at(15, 11), at(15, 12))]
    # 9-10:30 and 11-12 are busy: 10:45-11:45 clashes with the buffer, so 12:15
    assert first_free(dt.date(2026, 12, 15), busy, dt.timedelta(hours=1), HOURS,
                      NOW) == at(15, 12, 15)
    late = [(at(15, 9), at(15, 20, 30))]
    assert first_free(dt.date(2026, 12, 15), late, dt.timedelta(hours=1), HOURS, NOW) is None


def test_plan_spreads_sessions_before_the_exam():
    p, _ = planner([Event("CS240", at(16, 9), at(16, 11)),
                    Event("Holiday", at(17, 0), at(18, 0), all_day=True)])
    times = p.plan("Algorithms", "2026-12-18", 3, 60)
    # Mon from 10:30 (10:07 + 15 min, on the quarter hour), Wed after class + buffer,
    # Thu (the all-day event doesn't block)
    assert times == [at(14, 10, 30), at(16, 11, 15), at(17, 9)]


def test_plan_errors():
    p, _ = planner()
    with pytest.raises(ValueError, match="today or already past"):
        p.plan("x", "2026-12-14")
    with pytest.raises(ValueError, match="isn't a date"):
        p.plan("x", "Friday")
    full = [Event("busy", at(14, 0), at(14, 23, 59))]
    p, _ = planner(full)
    with pytest.raises(ValueError, match="no free 60 minutes"):
        p.plan("x", "2026-12-15")


def test_two_a_day_when_days_run_out():
    p, _ = planner()
    times = p.plan("x", "2026-12-16", 4, 60)
    assert len(times) == 4 and len({t.date() for t in times}) == 2


def run(executor_answer: bool, events=(), before="2026-12-18"):
    p, cal = planner(events)
    registry = register_study_skills(SkillRegistry(), planner=p)
    asked: list[str] = []

    def confirm(question):
        asked.append(question)
        return executor_answer

    result = ToolExecutor(registry, PermissionPolicy(confirm)).execute(
        "plan_study_sessions", {"subject": "Algorithms", "before": before, "sessions": 3})
    return result, asked, cal


def test_reads_the_exact_times_back_then_adds_them():
    result, asked, cal = run(True)
    assert asked == ["Should I add 3 60-minute study sessions for Algorithms to your "
                     "calendar: Monday 14 December at 10:30 AM; Wednesday 16 December at "
                     "9:00 AM; Thursday 17 December at 9:00 AM?"]
    assert [t for _, t, _ in cal.added] == [at(14, 10, 30), at(16, 9), at(17, 9)]
    assert cal.added[0][0] == "Study: Algorithms (1/3)"
    assert result.startswith("Added 3 study sessions for Algorithms")


def test_no_means_nothing_added():
    result, asked, cal = run(False)
    assert len(asked) == 1 and cal.added == [] and "did not allow" in result


def test_impossible_plan_is_refused_without_a_question():
    result, asked, cal = run(True, before="2026-12-01")
    assert asked == [] and cal.added == []
    assert result.startswith("Not allowed: I can't plan that: that date is today")


def test_never_adds_times_that_were_not_read_back():
    p, cal = planner()
    assert p.add("x", "2026-12-18").startswith("Not done") and cal.added == []
