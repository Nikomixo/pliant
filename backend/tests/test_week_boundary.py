"""Milestone 8: consecutive weeks join up.

Weeks of Mon 2026-12-14 (off week: no Saturday shift) and Mon 2026-12-21
(on week). Next Monday's fixed events are context for this week, and
`last_week` links a week to the real end of the one before.
"""

from datetime import date, datetime, time

from app.schema import (
    EventCategory,
    Facts,
    FixedEvent,
    Recurrence,
    SleepRhythmRule,
    SleepRule,
    Weekday,
)
from app.solver import solve_week

WEEK = date(2026, 12, 14)
NEXT_WEEK = date(2026, 12, 21)
NO_COMMUTE = Facts(commute_minutes=0)
SOLVED = {"optimal", "feasible"}
NEXT_MONDAY_2AM = (datetime(2026, 12, 21, 2), datetime(2026, 12, 21, 3))


def busy_days() -> FixedEvent:
    """Busy 06:00-20:00 every day, so every sleep falls in 20:00-06:00 and
    the Sunday-night sleep runs past midnight into next Monday."""
    return FixedEvent(id="busy", title="Busy", category=EventCategory.APPOINTMENT,
                      start_time=time(6), end_time=time(20),
                      recurrence=Recurrence(weekdays=set(Weekday)))


def next_monday_early() -> FixedEvent:
    """A one-off at 02:00 on the Monday after the week of 2026-12-14."""
    return FixedEvent(id="early", title="Early appointment", category=EventCategory.APPOINTMENT,
                      start_time=time(2), end_time=time(3), recurrence=Recurrence.once(NEXT_WEEK))


def night_sleep_rules() -> list:
    return [busy_days(), SleepRule(id="sleep", min_minutes=360, target_minutes=480),
            SleepRhythmRule(id="rhythm")]


def overlaps(event, start, end) -> bool:
    return event.start < end and start < event.end


# --- Next Monday as context ----------------------------------------------------

def test_sunday_night_sleep_runs_past_next_mondays_2am_when_nothing_is_there():
    # Shows the next test is meaningful: the 8-hour Sunday sleep covers 02:00.
    result = solve_week(night_sleep_rules(), WEEK, NO_COMMUTE)
    assert result.status in SOLVED
    assert any(overlaps(e, *NEXT_MONDAY_2AM) for e in result.events)


def test_next_mondays_event_keeps_this_weeks_sleep_clear():
    result = solve_week([*night_sleep_rules(), next_monday_early()], WEEK, NO_COMMUTE)
    assert result.status in SOLVED
    assert not result.conflicts
    assert not any(overlaps(e, *NEXT_MONDAY_2AM) for e in result.events)


def test_next_mondays_events_are_not_this_weeks_events():
    result = solve_week([*night_sleep_rules(), next_monday_early()], WEEK, NO_COMMUTE)
    week_end = datetime.combine(NEXT_WEEK, time.min)
    assert all(e.start < week_end for e in result.events)
    assert "early" not in {e.rule_id for e in result.events}


def test_a_clash_between_this_week_and_next_monday_is_reported():
    # A Sunday overnight shift until 07:00 overlaps next Monday's 02:00 one-off.
    sunday_night = FixedEvent(id="sunday-shift", title="Shift", category=EventCategory.WORK,
                              start_time=time(22), end_time=time(7),
                              recurrence=Recurrence(weekdays={Weekday.SUN}))
    result = solve_week([sunday_night, next_monday_early()], WEEK, NO_COMMUTE)
    assert result.status == "infeasible"
    assert {frozenset(c.rule_ids) for c in result.conflicts} == {frozenset({"sunday-shift", "early"})}


def test_a_clash_inside_next_monday_is_not_this_weeks_problem():
    # Two of next Monday's events clash with each other; this week is fine.
    double = next_monday_early().model_copy(update={"id": "early-2"})
    result = solve_week([next_monday_early(), double], WEEK, NO_COMMUTE)
    assert result.status in SOLVED
    assert not result.conflicts
