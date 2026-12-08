"""check_consecutive_weeks on hand-built schedules (no solver)."""

from datetime import date, datetime, timedelta

import pytest

from app.solver.boundary import check_consecutive_weeks
from app.core.schema import (
    EventCategory,
    PausedRule,
    ScheduledEvent,
    ScheduleResult,
    SessionGoal,
    SleepRule,
)

FIRST = date(2026, 12, 14)
SECOND = date(2026, 12, 21)
RULES = [
    SleepRule(id="sleep", min_minutes=360, target_minutes=480),
    SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4, session_minutes=60),
]


def sleep(day: date, hour: int = 22) -> ScheduledEvent:
    """8 hours of sleep starting at `hour` on `day`."""
    start = datetime(day.year, day.month, day.day, hour)
    return ScheduledEvent(rule_id="sleep", title="Sleep", category=EventCategory.SLEEP,
                          start=start, end=start + timedelta(hours=8))


def session(start: datetime) -> ScheduledEvent:
    return ScheduledEvent(rule_id="exercise", title="Exercise", category=EventCategory.EXERCISE,
                          start=start, end=start + timedelta(hours=1))


def nightly(week: date, skip: int | None = None) -> list[ScheduledEvent]:
    """A 22:00 sleep every night of the week, plus last Sunday's carried in."""
    days = [week + timedelta(days=i) for i in range(-1, 7) if i != skip]
    return [sleep(d) for d in days]


def sessions(week: date, hour: int = 12) -> list[ScheduledEvent]:
    """Four sessions, Monday, Wednesday, Friday, Saturday."""
    return [session(datetime.combine(week + timedelta(days=d), datetime.min.time())
                    + timedelta(hours=hour)) for d in (0, 2, 4, 5)]


def week(start: date, events, paused=()) -> ScheduleResult:
    return ScheduleResult(status="optimal", week_start=start,
                          events=tuple(sorted(events, key=lambda e: e.start)), paused=tuple(paused))


def clean_pair():
    return week(FIRST, nightly(FIRST) + sessions(FIRST)), week(SECOND, nightly(SECOND) + sessions(SECOND))


def kinds(problems):
    return [p.kind for p in problems]


def test_weeks_that_join_up_have_no_problems():
    assert check_consecutive_weeks(*clean_pair(), RULES) == []


def test_the_second_week_must_follow_the_first():
    first, second = clean_pair()
    with pytest.raises(ValueError):
        check_consecutive_weeks(second, first, RULES)


def test_an_event_running_into_the_next_week_must_be_shown_there():
    first, _ = clean_pair()
    second = week(SECOND, [e for e in nightly(SECOND) if e.start.date() >= SECOND] + sessions(SECOND))
    assert kinds(check_consecutive_weeks(first, second, RULES)) == ["carry_over"]


def test_a_carried_in_event_the_week_before_does_not_have_is_caught():
    # The old loop: the second week shows its own Sunday sleep (here 20:00)
    # carried in, not the first week's real one (22:00).
    first, _ = clean_pair()
    copy = sleep(SECOND - timedelta(days=1), hour=20)
    in_week = [e for e in nightly(SECOND) if e.start.date() >= SECOND]
    second = week(SECOND, [copy, *in_week, *sessions(SECOND)])
    problems = check_consecutive_weeks(first, second, RULES)
    assert kinds(problems).count("carry_over") == 2  # the real one missing, the copy extra
    assert "overlap" in kinds(problems)  # the copy overlaps the real Sunday sleep


def test_overlapping_events_across_the_boundary_are_caught():
    first, _ = clean_pair()
    early = session(datetime(2026, 12, 21, 1))  # inside Sunday's sleep
    second = week(SECOND, nightly(SECOND) + [early] + sessions(SECOND)[1:])
    problems = check_consecutive_weeks(first, second, RULES)
    assert [(p.kind, set(p.rule_ids)) for p in problems] == [("overlap", {"sleep", "exercise"})]


def test_a_missing_night_is_a_sleep_gap():
    first = week(FIRST, nightly(FIRST, skip=6) + sessions(FIRST))  # no Sunday-night sleep
    second = week(SECOND, [e for e in nightly(SECOND) if e.start.date() >= SECOND] + sessions(SECOND))
    problems = check_consecutive_weeks(first, second, RULES)
    assert kinds(problems) == ["sleep_gap"]
    assert problems[0].at == datetime(2026, 12, 21, 22)


def test_sessions_bunched_at_the_boundary_are_an_exercise_gap():
    late_sunday = session(datetime(2026, 12, 20, 18))
    first = week(FIRST, nightly(FIRST) + sessions(FIRST)[:3] + [late_sunday])
    second = week(SECOND, nightly(SECOND) + sessions(SECOND, hour=12))  # Monday noon: 18 h later
    problems = check_consecutive_weeks(first, second, RULES)
    assert kinds(problems) == ["exercise_gap"]


def test_a_paused_goal_is_not_checked_for_its_gap():
    late_sunday = session(datetime(2026, 12, 20, 18))
    trip = PausedRule(pause_id="trip", rule_id="exercise", first_day=FIRST,
                      last_day=date(2026, 12, 19))
    first = week(FIRST, nightly(FIRST) + [late_sunday], paused=[trip])
    second = week(SECOND, nightly(SECOND) + sessions(SECOND))
    assert check_consecutive_weeks(first, second, RULES) == []


def test_sessions_packed_back_to_back_everywhere_are_not_an_exercise_gap():
    # Sessions that barely fit are back to back inside the weeks too, so a
    # boundary just as packed is not flagged.
    def packed(week_start):
        begin = datetime.combine(week_start, datetime.min.time())
        return [session(begin + timedelta(hours=h)) for h in (0, 1, 2, 3)]
    late_sunday = session(datetime(2026, 12, 20, 23))
    first = week(FIRST, packed(FIRST) + [late_sunday])
    second = week(SECOND, packed(SECOND))
    assert "exercise_gap" not in kinds(check_consecutive_weeks(first, second, RULES[1:]))
