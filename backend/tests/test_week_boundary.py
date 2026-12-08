"""Milestone 8: consecutive weeks join up.

Weeks of Mon 2026-12-14 (off week: no Saturday shift) and Mon 2026-12-21
(on week). Next Monday's fixed events are context for this week, and
`last_week` links a week to the real end of the one before.
"""

from datetime import date, datetime, time, timedelta

import pytest

from app.solver.boundary import check_consecutive_weeks
from app.core.schema import (
    EventCategory,
    Facts,
    FixedEvent,
    Importance,
    Recurrence,
    ScheduledEvent,
    ScheduleResult,
    SessionGoal,
    SleepRhythmRule,
    SleepRule,
    Weekday,
)
from app.solver.solver import solve_week
from conftest import THIS_SATURDAY, shift

WEEK = date(2026, 12, 14)
NEXT_WEEK = date(2026, 12, 21)
NO_COMMUTE = Facts(commute_minutes=0)
COMMUTE = Facts(commute_minutes=30)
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


# --- Starting from last week ---------------------------------------------------

def base_rules(exercise=None) -> list:
    """Scenarios 1-3."""
    return [
        shift("shift-weekly", Recurrence(weekdays={Weekday.WED, Weekday.THU, Weekday.FRI})),
        shift("shift-sat", Recurrence(weekdays={Weekday.SAT}, interval_weeks=2, anchor=THIS_SATURDAY)),
        exercise or SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4,
                                session_minutes=60),
        SleepRule(id="sleep", min_minutes=360, target_minutes=480),
        SleepRhythmRule(id="rhythm"),
    ]


def too_much_exercise() -> SessionGoal:
    """Scenario 7: seven 12-hour sessions, more than fits."""
    return SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=7,
                       session_minutes=720)


def two_weeks(rules, facts=COMMUTE, linked=True):
    first = solve_week(rules, WEEK, facts)
    second = solve_week(rules, NEXT_WEEK, facts, last_week=first if linked else None)
    assert first.status in SOLVED and second.status in SOLVED
    return first, second


def bedtimes(result) -> set[time]:
    begin = datetime.combine(result.week_start, time.min)
    return {e.start.time() for e in result.events if e.rule_id == "sleep" and e.start >= begin}


@pytest.mark.slow
def test_base_weeks_solved_in_order_join_up():
    rules = base_rules()
    assert check_consecutive_weeks(*two_weeks(rules), rules) == []


@pytest.mark.slow
def test_bedtime_carries_over_to_the_next_week():
    first, second = two_weeks(base_rules())
    assert len(bedtimes(first)) == 1
    assert bedtimes(second) == bedtimes(first)


@pytest.mark.slow
def test_scenario7_weeks_solved_in_order_join_up():
    rules = base_rules(too_much_exercise())
    assert check_consecutive_weeks(*two_weeks(rules), rules) == []


@pytest.mark.slow
def test_scenario7_weeks_solved_as_loops_do_not_join_up():
    # The bug this milestone fixes: the second week shows a copy of its own
    # Sunday sleep on Monday morning, which overlaps the first week's events.
    rules = base_rules(too_much_exercise())
    problems = check_consecutive_weeks(*two_weeks(rules, linked=False), rules)
    assert {"overlap", "carry_over"} <= {p.kind for p in problems}


def test_last_week_carries_in_its_sleep_unchanged():
    rules = night_sleep_rules()
    first, second = two_weeks(rules, NO_COMMUTE)
    begin = datetime.combine(NEXT_WEEK, time.min)
    crossing = [e for e in first.events if e.end > begin]
    assert crossing and [e for e in second.events if e.start < begin] == crossing


@pytest.mark.slow
def test_first_session_keeps_its_distance_from_last_weeks_last():
    # Exercise only; last week ended with a session Sunday 23:00. Four
    # sessions are ideally 42 h apart, so the first is Tuesday 17:00.
    last = ScheduledEvent(rule_id="exercise", title="Exercise", category=EventCategory.EXERCISE,
                          start=datetime(2026, 12, 20, 23), end=datetime(2026, 12, 21))
    last_week = ScheduleResult(status="optimal", week_start=WEEK, events=(last,))
    rules = [SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4,
                         session_minutes=60)]
    result = solve_week(rules, NEXT_WEEK, NO_COMMUTE, last_week=last_week)
    assert result.status in SOLVED
    assert min(e.start for e in result.events) == last.start + timedelta(hours=42)


def test_a_clash_with_last_weeks_sleep_is_a_conflict():
    # Last week was planned without the Monday 02:00 one-off; its
    # Sunday-night sleep now covers it. Last week is not re-planned.
    first = solve_week(night_sleep_rules(), WEEK, NO_COMMUTE)
    result = solve_week([*night_sleep_rules(), next_monday_early()], NEXT_WEEK, NO_COMMUTE,
                        last_week=first)
    assert result.status == "infeasible"
    assert {frozenset(c.rule_ids) for c in result.conflicts} == {frozenset({"sleep", "early"})}


@pytest.mark.slow
def test_a_must_rhythm_solves_when_last_weeks_bedtime_no_longer_fits():
    # From 2026-12-21 the user is also busy 08:00-12:00 every day, so last
    # week's 09:00 bedtime no longer fits; the new week still gets one bedtime.
    mornings = FixedEvent(id="mornings", title="Class", category=EventCategory.APPOINTMENT,
                          start_time=time(8), end_time=time(12),
                          recurrence=Recurrence(weekdays=set(Weekday), anchor=NEXT_WEEK))
    rules = base_rules()
    rules[-1] = SleepRhythmRule(id="rhythm", importance=Importance.MUST)
    first = solve_week(rules, WEEK, COMMUTE)
    second = solve_week([*rules, mornings], NEXT_WEEK, COMMUTE, last_week=first)
    assert second.status in SOLVED
    assert len(bedtimes(second)) == 1
    assert bedtimes(second) != bedtimes(first)


def test_last_week_must_be_the_week_before():
    first = solve_week(night_sleep_rules(), WEEK, NO_COMMUTE)
    with pytest.raises(ValueError):
        solve_week(night_sleep_rules(), NEXT_WEEK + timedelta(days=7), NO_COMMUTE, last_week=first)
