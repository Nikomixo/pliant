"""Reference scenario 2: exercise.

At least four sessions a week, at least one hour each, spaced as evenly as
possible, never during work, commute, or sleep.

Sleep is not modeled until milestone 3, so these tests use fixed sleep events
as a stand-in. They block time through the same no-overlap rule that real
sleep will use.
"""

from datetime import datetime, time, timedelta

import pytest

from app.core.recurrence import to_minutes
from app.core.schema import (
    SLOT_MINUTES,
    EventCategory,
    Facts,
    FixedEvent,
    Importance,
    Recurrence,
    SessionGoal,
    Weekday,
)
from app.solver.solver import WEEK_MINUTES, solve_week, spacing_score
from conftest import ANCHOR_WEEK

SOLVED = {"optimal", "feasible"}
WEEK_END = datetime.combine(ANCHOR_WEEK, time.min) + timedelta(days=7)


@pytest.fixture
def exercise() -> SessionGoal:
    return SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4, session_minutes=60)


@pytest.fixture
def stand_in_sleep() -> list[FixedEvent]:
    """Plausible sleep for the anchor week of scenario 1 (shifts Wed-Sat nights).

    Day sleep after each night shift (home at 08:00 with a 30-minute commute),
    night sleep on the other nights.
    """
    def sleep(rule_id, start, end, days):
        return FixedEvent(
            id=rule_id,
            title="Sleep",
            category=EventCategory.SLEEP,
            start_time=start,
            end_time=end,
            recurrence=Recurrence(weekdays=days),
        )

    after_shift = {Weekday.THU, Weekday.FRI, Weekday.SAT, Weekday.SUN}
    nights_off = {Weekday.SUN, Weekday.MON, Weekday.TUE}
    return [
        sleep("sleep-day", time(8, 30), time(15, 30), after_shift),
        sleep("sleep-night", time(23, 0), time(7, 0), nights_off),
    ]


@pytest.fixture
def scenario2_result(scenario1_rules, stand_in_sleep, exercise):
    rules = [*scenario1_rules, *stand_in_sleep, exercise]
    return solve_week(rules, ANCHOR_WEEK, Facts(commute_minutes=30))


def sessions(result):
    return [e for e in result.events if e.category == EventCategory.EXERCISE]


def overlaps(a, b) -> bool:
    return a.start < b.end and b.start < a.end


def earliest_free_slots(busy, count, minutes):
    """Naive baseline: put each session in the first free 15-minute slot."""
    taken = [(e.start, e.end) for e in busy]
    starts = []
    t = datetime.combine(ANCHOR_WEEK, time.min)
    length = timedelta(minutes=minutes)
    while len(starts) < count and t + length <= WEEK_END:
        if all(not (t < end and start < t + length) for start, end in taken):
            starts.append(t)
            taken.append((t, t + length))
        t += timedelta(minutes=SLOT_MINUTES)
    return starts


@pytest.mark.slow
def test_empty_week_spaces_four_sessions_exactly_42_hours_apart(exercise):
    result = solve_week([exercise], ANCHOR_WEEK, Facts())
    assert result.status == "optimal"
    starts = [e.start for e in sessions(result)]
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    gaps.append(starts[0] + timedelta(days=7) - starts[-1])  # wrap to next week
    assert gaps == [timedelta(hours=42)] * 4


def test_four_one_hour_sessions_inside_the_week(scenario2_result):
    assert scenario2_result.status in SOLVED
    found = sessions(scenario2_result)
    assert len(found) == 4
    for s in found:
        assert s.end - s.start == timedelta(hours=1)
        assert datetime.combine(ANCHOR_WEEK, time.min) <= s.start
        assert s.end <= WEEK_END
        assert s.start.minute % SLOT_MINUTES == 0


def test_sessions_never_overlap_work_commute_or_sleep(scenario2_result):
    blocked = {EventCategory.WORK, EventCategory.COMMUTE, EventCategory.SLEEP}
    busy = [e for e in scenario2_result.events if e.category in blocked]
    # Make sure all three kinds are really in the schedule being checked.
    assert {e.category for e in busy} == blocked
    for s in sessions(scenario2_result):
        assert not any(overlaps(s, b) for b in busy), s


def test_spacing_beats_earliest_free_slots_baseline(scenario2_result):
    busy = [e for e in scenario2_result.events if e.category != EventCategory.EXERCISE]
    baseline = earliest_free_slots(busy, count=4, minutes=60)
    assert len(baseline) == 4

    def score(starts):
        return spacing_score([to_minutes(s, ANCHOR_WEEK) for s in starts])

    solver_score = score([s.start for s in sessions(scenario2_result)])
    assert solver_score < score(baseline)


def test_commute_blocks_sit_right_before_and_after_each_shift(scenario2_result):
    events = scenario2_result.events
    shifts = [e for e in events if e.category == EventCategory.WORK]
    commutes = {(e.start, e.end) for e in events if e.category == EventCategory.COMMUTE}
    half_hour = timedelta(minutes=30)
    for s in shifts:
        assert (s.start - half_hour, s.start) in commutes
        assert (s.end, s.end + half_hour) in commutes
    assert scenario2_result.missing_facts == ()


@pytest.mark.slow
def test_missing_commute_is_reported_and_assumed_zero(scenario1_rules, exercise):
    result = solve_week([*scenario1_rules, exercise], ANCHOR_WEEK, Facts())
    assert result.status in SOLVED
    assert result.missing_facts == ("commute_minutes",)
    assert not any(e.category == EventCategory.COMMUTE for e in result.events)


@pytest.mark.slow
def test_commute_not_needed_without_work(exercise):
    result = solve_week([exercise], ANCHOR_WEEK, Facts())
    assert result.missing_facts == ()


def test_goal_that_cannot_fit_is_named(exercise):
    """A `must` session goal that cannot fit makes the week infeasible.

    Since scenario 7 (milestone 7), a normal session goal places as many
    sessions as fit instead, so this test marks the goal `must` to keep
    checking the all-or-nothing case. The normal-goal version is in
    test_scenario7.py.
    """
    # Busy 00:00-23:00 every day leaves only one-hour gaps,
    # so two-hour sessions cannot fit anywhere.
    busy = FixedEvent(
        id="busy",
        title="Busy",
        category=EventCategory.APPOINTMENT,
        start_time=time(0, 0),
        end_time=time(23, 0),
        recurrence=Recurrence(weekdays=set(Weekday)),
    )
    long_sessions = exercise.model_copy(
        update={"session_minutes": 120, "importance": Importance.MUST}
    )
    result = solve_week([busy, long_sessions], ANCHOR_WEEK, Facts())
    assert result.status == "infeasible"
    assert result.unmet_goals == ("exercise",)
    assert result.conflicts == ()
    assert result.events == ()


def test_same_input_gives_same_schedule(scenario1_rules, stand_in_sleep, exercise):
    rules = [*scenario1_rules, *stand_in_sleep, exercise]
    first = solve_week(rules, ANCHOR_WEEK, Facts(commute_minutes=30))
    second = solve_week(rules, ANCHOR_WEEK, Facts(commute_minutes=30))
    assert first == second


def test_spacing_score_is_zero_for_perfect_spacing():
    starts = [i * WEEK_MINUTES // 4 for i in range(4)]
    assert spacing_score(starts) == 0
