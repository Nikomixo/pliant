"""Reference scenario 3: sleep.

At least 6 hours, ideally 8. On days off, do not flip the sleep schedule
unless strictly necessary. Split into two goals: SleepRule (length) and
SleepRhythmRule (steady start time). Also covers goal priority: ranked
passes, `must`, and goals that cannot be met.
"""

from datetime import date, datetime, time, timedelta

import pytest

import app.solver.solver
from app.core.schema import (
    EventCategory,
    Facts,
    FixedEvent,
    Importance,
    Recurrence,
    SessionGoal,
    SleepRhythmRule,
    SleepRule,
    Weekday,
)
from app.solver.solver import solve_week, spacing_score
from app.core.recurrence import to_minutes
from conftest import ANCHOR_WEEK

SOLVED = {"optimal", "feasible"}
OFF_WEEK = date(2026, 12, 14)  # no Saturday shift: days off Sat, Sun, Mon, Tue
WEEK_BEGIN = datetime.combine(ANCHOR_WEEK, time.min)
COMMUTE = Facts(commute_minutes=30)


@pytest.fixture
def sleep() -> SleepRule:
    return SleepRule(id="sleep", min_minutes=360, target_minutes=480)


@pytest.fixture
def rhythm() -> SleepRhythmRule:
    return SleepRhythmRule(id="rhythm")


@pytest.fixture
def exercise() -> SessionGoal:
    return SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4, session_minutes=60)


def fixed(rule_id, start, end, days, **recurrence):
    return FixedEvent(
        id=rule_id,
        title=rule_id.capitalize(),
        category=EventCategory.APPOINTMENT,
        start_time=start,
        end_time=end,
        recurrence=Recurrence(weekdays=days, **recurrence),
    )


def busy_every_day(start, end):
    return fixed("busy", start, end, set(Weekday))


def sleeps_in_week(result, week_start=ANCHOR_WEEK):
    """Sleeps that start inside the week (not last week's carried-in one)."""
    begin = datetime.combine(week_start, time.min)
    return [e for e in result.events if e.category == EventCategory.SLEEP and e.start >= begin]


def of(result, category):
    return [e for e in result.events if e.category == category]


def hours(event) -> float:
    return (event.end - event.start) / timedelta(hours=1)


def start_times(events):
    return {e.start.time() for e in events}


def overlaps(a, b) -> bool:
    return a.start < b.end and b.start < a.end


# --- Sleep length -------------------------------------------------------------

def test_seven_sleeps_of_eight_hours_when_there_is_room(scenario1_rules, sleep, rhythm):
    result = solve_week([*scenario1_rules, sleep, rhythm], ANCHOR_WEEK, COMMUTE)
    assert result.status in SOLVED
    assert result.unmet == ()
    sleeps = sleeps_in_week(result)
    assert len(sleeps) == 7
    assert all(hours(s) == 8 for s in sleeps)


def test_sleep_never_overlaps_work_or_commute(scenario1_rules, sleep, rhythm):
    result = solve_week([*scenario1_rules, sleep, rhythm], ANCHOR_WEEK, COMMUTE)
    busy = of(result, EventCategory.WORK) + of(result, EventCategory.COMMUTE)
    assert busy
    for s in of(result, EventCategory.SLEEP):
        assert not any(overlaps(s, b) for b in busy), s


def test_squeezed_week_sleeps_less_but_at_least_the_minimum(sleep, rhythm):
    # Busy 00:00-17:00 every day leaves 7 free hours a day.
    result = solve_week([busy_every_day(time(0), time(17)), sleep, rhythm], ANCHOR_WEEK, Facts())
    assert result.status in SOLVED
    assert result.unmet == ()
    assert [hours(s) for s in sleeps_in_week(result)] == [7] * 7


def test_no_room_for_the_minimum_is_reported_with_a_reason(sleep, rhythm):
    # Busy 00:00-19:00 every day leaves only 5 free hours a day.
    result = solve_week([busy_every_day(time(0), time(19)), sleep, rhythm], ANCHOR_WEEK, Facts())
    assert result.status == "infeasible"
    assert result.events == ()
    # Only sleep is reported: the rhythm is soft, so it cannot be "unmet".
    assert result.unmet_goals == ("sleep",)
    assert "6 hours" in result.unmet[0].reason


# --- Rhythm on days off -------------------------------------------------------

@pytest.mark.parametrize("week", [ANCHOR_WEEK, OFF_WEEK], ids=["anchor-week", "off-week"])
def test_days_off_keep_the_work_day_rhythm(scenario1_rules, sleep, rhythm, week):
    # Anchor week: off Sun, Mon, Tue. Off week: off Sat, Sun, Mon, Tue.
    # Work days force daytime sleep, so days off stay on daytime sleep too.
    result = solve_week([*scenario1_rules, sleep, rhythm], week, COMMUTE)
    assert result.status in SOLVED
    sleeps = sleeps_in_week(result, week)
    assert len(sleeps) == 7
    assert len(start_times(sleeps)) == 1, [s.start for s in sleeps]
    # And it is daytime sleep: every sleep starts in the morning.
    assert all(time(6) <= s.start.time() <= time(12) for s in sleeps)


def test_flip_only_when_necessary(scenario1_rules, sleep, rhythm):
    # A one-off appointment on Tuesday (a day off) during the usual sleep.
    doctor = fixed("doctor", time(10), time(11), {Weekday.TUE},
                   anchor=date(2026, 12, 8), until=date(2026, 12, 8))
    result = solve_week([*scenario1_rules, sleep, rhythm, doctor], ANCHOR_WEEK, COMMUTE)
    assert result.status in SOLVED
    sleeps = sleeps_in_week(result)
    tuesday = [s for s in sleeps if s.start.weekday() == Weekday.TUE]
    others = [s for s in sleeps if s.start.weekday() != Weekday.TUE]

    assert len(tuesday) == 1
    assert not overlaps(tuesday[0], of(result, EventCategory.APPOINTMENT)[0])
    assert hours(tuesday[0]) >= 6
    # The other six sleeps keep one shared start time; only Tuesday differs.
    assert len(start_times(others)) == 1
    assert tuesday[0].start.time() not in start_times(others)


def test_must_rhythm_that_cannot_hold_is_reported(sleep):
    # Tuesday only has room in the afternoon, Thursday only in the evening:
    # sleep fits, but not at the same time every day.
    must_rhythm = SleepRhythmRule(id="rhythm", importance=Importance.MUST)
    rules = [
        busy_every_day(time(0), time(12)),
        fixed("late", time(18), time(0), {Weekday.TUE}),
        fixed("early", time(12), time(18), {Weekday.THU}),
        sleep,
        must_rhythm,
    ]
    result = solve_week(rules, ANCHOR_WEEK, Facts())
    assert result.status == "infeasible"
    assert result.unmet_goals == ("rhythm",)
    assert "same time" in result.unmet[0].reason


def test_rhythm_without_a_sleep_rule_is_reported_not_dropped(rhythm):
    result = solve_week([rhythm], ANCHOR_WEEK, Facts())
    assert result.status in SOLVED
    assert result.unmet_goals == ("rhythm",)
    assert "needs a sleep rule" in result.unmet[0].reason


# --- Week edges -----------------------------------------------------------------

def test_sunday_sleep_overflow_blocks_monday_morning(sleep, rhythm, exercise):
    # Busy 07:00-22:00 every day, so sleep is at night and Sunday's sleep
    # runs into next Monday. Because the week is a loop, the same hours of
    # this Monday are sleep too, and nothing else may go there.
    rules = [busy_every_day(time(7), time(22)), sleep, rhythm, exercise]
    result = solve_week(rules, ANCHOR_WEEK, Facts())
    assert result.status in SOLVED

    sunday = sleeps_in_week(result)[-1]
    assert sunday.end > WEEK_BEGIN + timedelta(days=7)
    overflow_end = sunday.end - timedelta(days=7)

    carried_in = [s for s in of(result, EventCategory.SLEEP) if s.start < WEEK_BEGIN]
    assert len(carried_in) == 1 and carried_in[0].end == overflow_end
    for s in of(result, EventCategory.EXERCISE):
        assert s.start >= overflow_end or s.end <= WEEK_BEGIN, s


# --- Sleep and exercise together -------------------------------------------------

def test_exercise_fits_without_costing_sleep(scenario1_rules, sleep, rhythm, exercise):
    result = solve_week([*scenario1_rules, sleep, rhythm, exercise], ANCHOR_WEEK, COMMUTE)
    assert result.status in SOLVED
    sessions = of(result, EventCategory.EXERCISE)
    assert len(sessions) == 4
    busy = [e for e in result.events if e.category != EventCategory.EXERCISE]
    for s in sessions:
        assert not any(overlaps(s, b) for b in busy), s
    # Sleep is ranked above exercise, so it is exactly as good as without it.
    sleeps = sleeps_in_week(result)
    assert all(hours(s) == 8 for s in sleeps)
    assert len(start_times(sleeps)) == 1


def test_goals_that_only_fail_together_are_all_reported(sleep):
    """Two hard parts that each fit alone but not together are both named.

    Since scenario 7 (milestone 7), a normal session goal would just place
    fewer sessions, so this test marks the goal `must` to keep checking the
    report for hard parts that only fail together. The normal-goal version
    is in test_scenario7.py.
    """
    # 12 free hours a day: 6 hours of sleep fits, 7 sessions of 6h15 fit,
    # but not both.
    long_sessions = SessionGoal(id="exercise", title="Exercise",
                                min_sessions_per_week=7, session_minutes=375,
                                importance=Importance.MUST)
    result = solve_week([busy_every_day(time(0), time(12)), sleep, long_sessions],
                        ANCHOR_WEEK, Facts())
    assert result.status == "infeasible"
    assert set(result.unmet_goals) == {"sleep", "exercise"}
    assert all("cannot all fit together" in u.reason for u in result.unmet)


# --- Priority ---------------------------------------------------------------------

def test_must_on_sleep_length_makes_the_target_hard(sleep, rhythm):
    must_sleep = sleep.model_copy(update={"importance": Importance.MUST})
    seven_free_hours = busy_every_day(time(0), time(17))
    result = solve_week([seven_free_hours, must_sleep, rhythm], ANCHOR_WEEK, Facts())
    assert result.status == "infeasible"
    assert result.unmet_goals == ("sleep",)
    assert "8 hours" in result.unmet[0].reason


def test_importance_decides_which_goal_wins(sleep, exercise):
    # 10 free hours a day (14:00-24:00). Sleeping 8 hours every day leaves
    # 2 hours, so exercise cannot be spaced perfectly without cutting sleep.
    rules = [busy_every_day(time(0), time(14)), sleep]

    def sleep_short(result):
        return sum(8 - hours(s) for s in sleeps_in_week(result))

    def spacing(result):
        starts = [to_minutes(s.start, ANCHOR_WEEK) for s in of(result, EventCategory.EXERCISE)]
        return spacing_score(starts)

    sleep_first = solve_week([*rules, exercise], ANCHOR_WEEK, Facts())
    exercise_first = solve_week(
        [*rules, exercise.model_copy(update={"importance": Importance.MUST})],
        ANCHOR_WEEK, Facts(),
    )
    assert sleep_first.status in SOLVED and exercise_first.status in SOLVED
    assert sleep_short(sleep_first) == 0
    assert spacing(exercise_first) < spacing(sleep_first)
    assert sleep_short(exercise_first) > 0


# --- Time limit and repeatability -----------------------------------------------

def test_out_of_time_returns_feasible_with_a_valid_schedule(
    monkeypatch, scenario1_rules, sleep, rhythm, exercise
):
    # No time left after the first pass: later passes are skipped, the first
    # pass's schedule is kept, and the result says it is not proven best.
    monkeypatch.setattr(app.solver.solver, "TIME_LIMIT_SECONDS", 0.0)
    result = solve_week([*scenario1_rules, sleep, rhythm, exercise], ANCHOR_WEEK, COMMUTE)
    assert result.status == "feasible"
    assert len(sleeps_in_week(result)) == 7
    assert len(of(result, EventCategory.EXERCISE)) == 4
    events = sorted(result.events, key=lambda e: e.start)
    assert all(a.end <= b.start for a, b in zip(events, events[1:]))


def test_same_input_gives_same_schedule(scenario1_rules, sleep, rhythm, exercise):
    rules = [*scenario1_rules, sleep, rhythm, exercise]
    assert solve_week(rules, ANCHOR_WEEK, COMMUTE) == solve_week(rules, ANCHOR_WEEK, COMMUTE)


def test_only_one_sleep_rule_is_allowed(sleep):
    second = sleep.model_copy(update={"id": "sleep-2"})
    with pytest.raises(ValueError, match="at most one sleep rule"):
        solve_week([sleep, second], ANCHOR_WEEK, Facts())
