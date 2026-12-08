"""Buffers in solved weeks (milestone 9).

Most tests use reference scenarios 1-3 in the on week of 2026-12-21 with a
30-minute commute. Without any buffer that week has exercise Thu 17:30 to
18:30, ending as the 18:30 commute to work starts; exercise Sat 08:30 to
09:30, half an hour after getting home and right before sleep at 09:30. So
each buffer below has something to change.
"""

from datetime import date, datetime, time, timedelta

import pytest

from app.core.schema import (
    Buffer,
    EventCategory,
    EventMatch,
    Facts,
    FixedEvent,
    Recurrence,
    ScheduleResult,
    SessionGoal,
    SleepRhythmRule,
    SleepRule,
    Weekday,
)
from app.solver.solver import solve_week

ON_WEEK = date(2026, 12, 21)
COMMUTE = timedelta(minutes=30)
FACTS = Facts(commute_minutes=30)
WORK, EXERCISE, SLEEP = EventCategory.WORK, EventCategory.EXERCISE, EventCategory.SLEEP
EVERY_DAY = frozenset(Weekday)


def buffer(first=None, then=None, minutes=30, id="buffer", **kw) -> Buffer:
    def side(value):
        if value is None:
            return None
        if isinstance(value, EventCategory):
            return EventMatch(category=value)
        return EventMatch(rule_id=value)
    return Buffer(id=id, minutes=minutes, first=side(first), then=side(then), **kw)


@pytest.fixture
def base(scenario1_rules):
    return [
        *scenario1_rules,
        SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4, session_minutes=60),
        SleepRule(id="sleep", min_minutes=360, target_minutes=480),
        SleepRhythmRule(id="rhythm"),
    ]


def of(result: ScheduleResult, category: EventCategory):
    return [e for e in result.events if e.category == category]


def work_spans(result: ScheduleResult):
    """(leave for work, get home) for each shift, commutes included."""
    return [(e.start - COMMUTE, e.end + COMMUTE) for e in of(result, WORK)]


def gaps_after(ends, starts):
    """Every gap from one of `ends` to a later one of `starts`."""
    return [s - e for e in ends for s in starts if s >= e]


def no_overlaps(result: ScheduleResult) -> bool:
    events = sorted(result.events, key=lambda e: e.start)
    return all(a.end <= b.start for a, b in zip(events, events[1:]))


# --- The buffers of the plan's examples -----------------------------------------

def test_without_buffers_the_week_has_something_to_change(base):
    result = solve_week(base, ON_WEEK, FACTS)
    sessions = of(result, EXERCISE)
    home = [h for _, h in work_spans(result)]
    leave = [l for l, _ in work_spans(result)]
    assert min(gaps_after(home, [s.start for s in sessions])) < timedelta(minutes=60)
    assert min(gaps_after([s.end for s in sessions], leave)) < timedelta(minutes=30)
    assert min(gaps_after([s.end for s in sessions], [s.start for s in of(result, SLEEP)])) \
        < timedelta(minutes=30)


@pytest.mark.slow
def test_exercise_waits_after_getting_home_from_work(base):
    result = solve_week([*base, buffer(first=WORK, then=EXERCISE, minutes=60)], ON_WEEK, FACTS)
    assert result.status == "optimal" and result.unmet == ()
    home = [h for _, h in work_spans(result)]
    assert min(gaps_after(home, [s.start for s in of(result, EXERCISE)])) >= timedelta(minutes=60)


def test_a_buffer_before_work_counts_to_the_start_of_the_commute(base):
    result = solve_week([*base, buffer(first=EXERCISE, then=WORK)], ON_WEEK, FACTS)
    assert result.status == "optimal" and result.unmet == ()
    leave = [l for l, _ in work_spans(result)]
    gaps = gaps_after([s.end for s in of(result, EXERCISE)], leave)
    assert min(gaps) >= timedelta(minutes=30)
    # Thursday's session ends half an hour before the 18:30 commute, not
    # half an hour before the 19:00 shift.
    thursday = [s for s in of(result, EXERCISE) if s.start.date() == date(2026, 12, 24)]
    assert [s.end.time() for s in thursday] == [time(18)]


@pytest.mark.slow
def test_a_buffer_between_two_movable_events(base):
    result = solve_week([*base, buffer(first=EXERCISE, then=SLEEP)], ON_WEEK, FACTS)
    assert result.status == "optimal" and result.unmet == ()
    gaps = gaps_after([s.end for s in of(result, EXERCISE)], [s.start for s in of(result, SLEEP)])
    assert min(gaps) >= timedelta(minutes=30)
    assert no_overlaps(result)


# --- Wind-down before sleep: `first` left out --------------------------------------

def busy(start: int, end: int, id="busy", days=EVERY_DAY) -> FixedEvent:
    return FixedEvent(id=id, title="Busy", category=EventCategory.APPOINTMENT,
                      start_time=time(start), end_time=time(end),
                      recurrence=Recurrence(weekdays=days))


WIND_DOWN_DAY = [busy(6, 22), SleepRule(id="sleep", min_minutes=360, target_minutes=480)]


def test_a_wind_down_gives_way_to_sleep_length_by_default():
    # Free 22:00 to 06:00: 8 hours of sleep leave no room for a wind-down.
    result = solve_week([*WIND_DOWN_DAY, buffer(then=SLEEP)], ON_WEEK, FACTS)
    assert result.status == "optimal"
    assert all(s.end - s.start == timedelta(hours=8) for s in of(result, SLEEP))
    assert result.unmet_goals == ("buffer",)
    [report] = result.unmet
    assert "only 0 of 30 minutes between busy" in report.reason
    assert report.conflicts_with == ("busy", "sleep")


def test_a_must_wind_down_comes_before_sleep_length():
    result = solve_week([*WIND_DOWN_DAY, buffer(then=SLEEP, importance="must")], ON_WEEK, FACTS)
    assert result.status == "optimal"
    for s in of(result, SLEEP):
        if s.start.date() >= ON_WEEK:
            assert s.start.time() == time(22, 30)
        assert s.end - s.start == timedelta(hours=7, minutes=30)
    assert "buffer" not in result.unmet_goals


def test_a_must_buffer_that_cannot_be_kept_makes_the_week_infeasible():
    rules = [busy(6, 22), SleepRule(id="sleep", min_minutes=480, target_minutes=480),
             buffer(then=SLEEP, importance="must")]
    result = solve_week(rules, ON_WEEK, FACTS)
    assert result.status == "infeasible"
    assert result.unmet_goals == ("buffer",)
    assert "30-minute buffer cannot be kept" in result.unmet[0].reason


# --- Ranking against the rhythm: behavior, not positions ----------------------------

def rhythm_week(buffer_importance=None):
    """Busy 05:00-20:00 daily (06:00 on Wednesday) and a Tuesday class until
    23:00, with 6 hours of sleep. Every bedtime can be 23:00 except that a
    wind-down after the class needs Tuesday's to be 23:30."""
    not_wed = frozenset(Weekday) - {Weekday.WED}
    return [
        busy(5, 20, days=not_wed),
        busy(6, 20, id="busy-wed", days=frozenset({Weekday.WED})),
        busy(20, 23, id="class", days=frozenset({Weekday.TUE})),
        SleepRule(id="sleep", min_minutes=360, target_minutes=360),
        SleepRhythmRule(id="rhythm"),
        buffer(then=SLEEP, importance=buffer_importance),
    ]


def tuesday_bedtime(result: ScheduleResult) -> time:
    [sleep] = [s for s in of(result, SLEEP) if s.start.date() == date(2026, 12, 22)]
    return sleep.start.time()


def test_by_default_a_buffer_wins_over_the_rhythm():
    result = solve_week(rhythm_week(), ON_WEEK, FACTS)
    assert result.status == "optimal"
    assert tuesday_bedtime(result) == time(23, 30)
    assert result.unmet == ()


def test_a_low_buffer_gives_way_to_the_rhythm_and_is_reported():
    result = solve_week(rhythm_week("low"), ON_WEEK, FACTS)
    assert result.status == "optimal"
    assert tuesday_bedtime(result) == time(23)
    assert result.unmet_goals == ("buffer",)
    assert result.unmet[0].conflicts_with == ("class", "sleep")


# --- Fixed events, checks, repeatability ------------------------------------------

def test_two_fixed_events_too_close_are_reported_and_the_week_still_solves(base):
    # Home from Wednesday's shift at Thu 08:00; the dentist is at 08:30.
    dentist = FixedEvent(id="dentist", title="Dentist", category=EventCategory.APPOINTMENT,
                         start_time=time(8, 30), end_time=time(9, 30),
                         recurrence=Recurrence.once(date(2026, 12, 24)))
    rules = [*base, dentist, buffer(first=WORK, then="dentist", minutes=60)]
    result = solve_week(rules, ON_WEEK, FACTS)
    assert result.status == "optimal"
    [report] = result.unmet
    assert report.rule_id == "buffer"
    assert report.conflicts_with == ("shift-weekly", "dentist")
    assert "both fixed" in report.reason


def test_a_buffer_naming_a_missing_rule_is_refused(base):
    with pytest.raises(ValueError, match="no rule 'gym'"):
        solve_week([*base, buffer(first="gym")], ON_WEEK, FACTS)


@pytest.mark.slow
def test_the_same_input_gives_the_same_schedule(base):
    rules = [*base, buffer(first=WORK, then=EXERCISE, minutes=60, id="home"),
             buffer(first=EXERCISE, then=SLEEP, id="cool-down")]
    first = solve_week(rules, ON_WEEK, FACTS)
    second = solve_week(rules, ON_WEEK, FACTS)
    assert first.status == "optimal"
    assert first == second


@pytest.mark.slow
def test_buffers_hold_across_the_week_boundary(base):
    rules = [*base, buffer(first=EXERCISE, then=SLEEP)]
    first = solve_week(rules, date(2026, 12, 14), FACTS)
    second = solve_week(rules, ON_WEEK, FACTS, last_week=first)
    assert second.status == "optimal" and second.unmet == ()
    sessions = [*of(first, EXERCISE), *of(second, EXERCISE)]
    sleeps = {(s.start, s.end) for s in [*of(first, SLEEP), *of(second, SLEEP)]}
    gaps = gaps_after([s.end for s in sessions], [start for start, _ in sleeps])
    assert min(gaps) >= timedelta(minutes=30)
    assert datetime.combine(ON_WEEK, time()) > min(s.start for s in sessions)  # spans both weeks
