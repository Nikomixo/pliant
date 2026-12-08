"""Reference scenario 7: more exercise than the free time allows.

The system warns and names the conflicting rules instead of breaking a hard
rule. A normal session goal places as many sessions as fit around the hard
rules (fixed events, commutes, the sleep minimum, `must` goals) and is
reported with the rules that take the time. Only a `must` goal makes the
week infeasible. The week is the on week of 2026-12-21 (Saturday shift on
2026-12-26), with scenario 1 shifts and a 30-minute commute.
"""

from datetime import date, datetime, time, timedelta

import pytest

import app.solver.solver
from app.core.schema import (
    EventCategory,
    Facts,
    FixedEvent,
    Importance,
    Pause,
    Recurrence,
    SessionGoal,
    SleepRhythmRule,
    SleepRule,
    Weekday,
)
from app.solver.solver import solve_week
from conftest import ANCHOR_WEEK, THIS_SATURDAY, shift

WEEK = date(2026, 12, 21)
COMMUTE = Facts(commute_minutes=30)
SOLVED = {"optimal", "feasible"}
SHIFT_IDS = {"shift-weekly", "shift-sat"}


@pytest.fixture
def rules():
    return [
        shift("shift-weekly", Recurrence(weekdays={Weekday.WED, Weekday.THU, Weekday.FRI})),
        shift("shift-sat", Recurrence(weekdays={Weekday.SAT}, interval_weeks=2, anchor=THIS_SATURDAY)),
        SleepRule(id="sleep", min_minutes=360, target_minutes=480),
        SleepRhythmRule(id="rhythm"),
    ]


def exercise(count=7, minutes=720, **kw):
    return SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=count,
                       session_minutes=minutes, **kw)


def busy_every_day(start, end):
    return FixedEvent(id="busy", title="Busy", category=EventCategory.APPOINTMENT,
                      start_time=start, end_time=end, recurrence=Recurrence(weekdays=set(Weekday)))


def of(result, category):
    return [e for e in result.events if e.category == category]


def sleeps_in_week(result):
    begin = datetime.combine(result.week_start, time.min)
    return [e for e in of(result, EventCategory.SLEEP) if e.start >= begin]


def unmet(result, rule_id):
    [report] = [u for u in result.unmet if u.rule_id == rule_id]
    return report


@pytest.fixture
def too_much(rules):
    """Seven 12-hour sessions: 84 hours, far more than the free time."""
    return solve_week([*rules, exercise()], WEEK, COMMUTE)


# --- As many as fit, no hard rule broken ------------------------------------

def test_too_much_exercise_still_gives_a_schedule(too_much):
    assert too_much.status in SOLVED
    assert 0 < len(of(too_much, EventCategory.EXERCISE)) < 7


def test_no_hard_rule_is_broken(rules, too_much):
    without = solve_week(rules, WEEK, COMMUTE)
    fixed = (EventCategory.WORK, EventCategory.COMMUTE)
    assert [e for e in too_much.events if e.category in fixed] == \
        [e for e in without.events if e.category in fixed]
    events = sorted(too_much.events, key=lambda e: e.start)
    assert all(a.end <= b.start for a, b in zip(events, events[1:]))
    assert all(e.end - e.start >= timedelta(hours=6) for e in of(too_much, EventCategory.SLEEP))


def test_the_report_names_the_rules_taking_the_time(too_much):
    report = unmet(too_much, "exercise")
    placed = len(of(too_much, EventCategory.EXERCISE))
    assert report.sessions_placed == placed
    assert f"only {placed} of 7" in report.reason
    assert set(report.conflicts_with) == SHIFT_IDS | {"sleep"}
    assert "need 84 h" in report.reason


def test_one_more_session_does_not_fit(rules, too_much):
    placed = unmet(too_much, "exercise").sessions_placed
    one_more = exercise(count=placed + 1, importance=Importance.MUST)
    assert solve_week([*rules, one_more], WEEK, COMMUTE).status == "infeasible"


def test_a_must_goal_that_does_not_fit_is_still_infeasible(rules):
    result = solve_week([*rules, exercise(importance=Importance.MUST)], WEEK, COMMUTE)
    assert result.status == "infeasible"
    assert result.unmet_goals == ("exercise",)


# --- Normal-goal versions of the two all-or-nothing tests -----------------------

def test_sessions_that_fit_nowhere_are_reported_with_short_gaps():
    # As test_scenario2's test_goal_that_cannot_fit_is_named, with a normal
    # goal: one-hour gaps cannot hold two-hour sessions. Three sessions (6 h)
    # would fit in the 7 free hours if those were in one piece.
    result = solve_week([busy_every_day(time(0), time(23)), exercise(count=3, minutes=120)],
                        ANCHOR_WEEK, Facts())
    assert result.status in SOLVED
    assert of(result, EventCategory.EXERCISE) == []
    report = unmet(result, "exercise")
    assert report.sessions_placed == 0
    assert "gaps shorter than a 120-minute session" in report.reason
    assert report.conflicts_with == ("busy",)


def test_sleep_and_exercise_that_only_fail_together_keep_the_sleep_minimum():
    # As test_scenario3's test_goals_that_only_fail_together_are_all_reported,
    # with a normal goal: sleep keeps its minimum, exercise gets what is left.
    sleep = SleepRule(id="sleep", min_minutes=360, target_minutes=480)
    result = solve_week([busy_every_day(time(0), time(12)), sleep, exercise(count=7, minutes=375)],
                        ANCHOR_WEEK, Facts())
    assert result.status in SOLVED
    assert all(e.end - e.start >= timedelta(hours=6) for e in sleeps_in_week(result))
    report = unmet(result, "exercise")
    assert report.sessions_placed == len(of(result, EventCategory.EXERCISE)) < 7
    # Sleep is never reported for its minimum, only for a target cut by exercise.
    assert all(u.conflicts_with == ("exercise",) for u in result.unmet if u.rule_id == "sleep")


# --- Sleep cut below its target -------------------------------------------------

def test_sleep_cut_by_exercise_names_exercise():
    # 12 free hours a day: 8 h of sleep fits, but not alongside a 5 h session.
    sleep = SleepRule(id="sleep", min_minutes=360, target_minutes=480)
    result = solve_week([busy_every_day(time(0), time(12)), sleep, exercise(count=7, minutes=300)],
                        ANCHOR_WEEK, Facts())
    assert result.status in SOLVED
    assert len(of(result, EventCategory.EXERCISE)) == 7  # the count wins (for now)
    report = unmet(result, "sleep")
    assert report.conflicts_with == ("exercise",)
    assert "7 h short of the 8-hour target" in report.reason


def test_sleep_shortfall_from_fixed_events_alone_is_not_reported():
    # 7 free hours a day: sleep is 7 h whatever the exercise does.
    sleep = SleepRule(id="sleep", min_minutes=360, target_minutes=480)
    result = solve_week([busy_every_day(time(0), time(17)), sleep], ANCHOR_WEEK, Facts())
    assert result.unmet == ()


def test_only_the_part_exercise_adds_is_blamed_on_it():
    # The fixed events already cost 7 h of sleep; one session costs 1 more.
    sleep = SleepRule(id="sleep", min_minutes=360, target_minutes=480)
    result = solve_week([busy_every_day(time(0), time(17)), sleep, exercise(count=1, minutes=60)],
                        ANCHOR_WEEK, Facts())
    report = unmet(result, "sleep")
    assert report.conflicts_with == ("exercise",)
    assert "8 h short" in report.reason and "without it, 7 h short" in report.reason


# --- Several goals, pauses, previous schedules ------------------------------------

def test_the_higher_ranked_session_goal_keeps_its_sessions(rules):
    run = SessionGoal(id="b-run", title="Run", min_sessions_per_week=4, session_minutes=720,
                      importance=Importance.HIGH)
    yoga = SessionGoal(id="a-yoga", title="Yoga", min_sessions_per_week=4, session_minutes=720,
                       importance=Importance.LOW)
    result = solve_week([*rules, yoga, run], WEEK, COMMUTE)
    assert result.status in SOLVED
    assert [e.rule_id for e in of(result, EventCategory.EXERCISE)] == ["b-run"] * 4
    assert result.unmet_goals == ("a-yoga",)
    assert "b-run" in unmet(result, "a-yoga").conflicts_with


def test_a_partial_pause_and_an_impossible_count_together(rules):
    # Away Mon-Wed: the 4 sessions left must fit around the Thu-Sat shifts.
    away = Pause(id="trip", rule_ids={"exercise"},
                 first_day=date(2026, 12, 21), last_day=date(2026, 12, 23))
    result = solve_week([*rules, exercise(), away], WEEK, COMMUTE)
    assert result.status in SOLVED
    sessions = of(result, EventCategory.EXERCISE)
    assert not any(date(2026, 12, 21) <= e.start.date() <= date(2026, 12, 23) for e in sessions)
    [paused] = result.paused
    assert paused.sessions == 4  # ceil(7 * 4 / 7): the pause's scaled count
    report = unmet(result, "exercise")
    assert report.sessions_placed == len(sessions) < 4
    # The report counts against this week's count after the pause.
    assert f"only {report.sessions_placed} of 4 sessions fit" in report.reason
    assert "about 0 h are free" not in report.reason


def test_a_session_forced_out_by_a_new_event_names_it(rules):
    four = exercise(count=4)
    before = solve_week([*rules, four], WEEK, COMMUTE)
    assert before.unmet == ()
    course = FixedEvent(id="course", title="Course", category=EventCategory.APPOINTMENT,
                        start_time=time(2), end_time=time(23),
                        recurrence=Recurrence.once(date(2026, 12, 22)))
    after = solve_week([*rules, four, course], WEEK, COMMUTE, previous=before)
    assert after.status in SOLVED
    dropped = [c for c in after.changes if c.kind == "removed" and c.rule_id == "exercise"]
    assert dropped
    assert all(c.caused_by for c in dropped)
    assert any(c.caused_by == ("course",) for c in dropped)
    assert all("of 4 sessions fit" in c.reason for c in dropped)


# --- Time limit and repeatability -------------------------------------------------

def test_the_count_search_shares_the_time_limit(monkeypatch, rules):
    # No time left at all: the search and the passes after it still return
    # a valid schedule, marked as not proven best.
    monkeypatch.setattr(app.solver.solver, "TIME_LIMIT_SECONDS", 0.0)
    result = solve_week([*rules, exercise()], WEEK, COMMUTE)
    assert result.status == "feasible"
    assert "exercise" in result.unmet_goals
    events = sorted(result.events, key=lambda e: e.start)
    assert all(a.end <= b.start for a, b in zip(events, events[1:]))


def test_same_input_gives_same_result(rules, too_much):
    assert solve_week([*rules, exercise()], WEEK, COMMUTE) == too_much
