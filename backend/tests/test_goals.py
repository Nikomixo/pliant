"""Session goals with paused (blocked) days, and goals linked to last week,
on a bare model."""

import pytest
from ortools.sat.python import cp_model

from app.solver.goals import (
    DAY_SLOTS,
    WEEK_SLOTS,
    LastWeek,
    add_session_goal,
    add_sleep,
    add_sleep_rhythm,
    allowed_starts,
    spacing_score,
)
from app.core.schema import SLOT_MINUTES, Importance, SessionGoal, SleepRhythmRule, SleepRule

DAY = DAY_SLOTS * SLOT_MINUTES  # one day in minutes
THU_TO_SUN = [(3 * DAY_SLOTS, WEEK_SLOTS)]  # blocked slots


HOUR = 60


def make_solver():
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    return solver


def solve_sessions(count, blocked, last_start=None):
    goal = SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=count,
                       session_minutes=60)
    model = cp_model.CpModel()
    parts = add_session_goal(model, goal, blocked, last_start)
    model.minimize(parts.penalty)
    solver = make_solver()
    assert solver.solve(model) == cp_model.OPTIMAL
    return [solver.value(p.start_minutes) for p in parts.placements], solver.value(parts.penalty)


def test_allowed_starts_skip_blocked_ranges():
    domain = allowed_starts(100, [(10, 20), (50, 60)])
    assert domain.flattened_intervals() == [0, 9, 20, 49, 60, 100]
    assert allowed_starts(100, []).flattened_intervals() == [0, 100]
    assert allowed_starts(100, [(0, 10), (90, 200)]).flattened_intervals() == [10, 89]


def test_no_session_starts_on_a_blocked_day():
    starts, _ = solve_sessions(2, THU_TO_SUN)
    assert all(start < 3 * DAY for start in starts)


def test_sessions_spread_over_the_free_days_not_their_edges():
    # Two sessions in three free days: 1.5 days apart is perfectly even
    # once the blocked days are cut out.
    starts, penalty = solve_sessions(2, THU_TO_SUN)
    assert penalty == 0
    assert starts[1] - starts[0] == 3 * DAY // 2


def test_gaps_across_a_pause_count_only_free_time():
    # Mon 00:00 and Sun 00:00 around a Tue-Sat pause: 1 free day each way.
    blocked = [(DAY_SLOTS, 6 * DAY_SLOTS)]
    assert spacing_score([0, 6 * DAY], blocked) == 0
    assert spacing_score([0, 6 * DAY]) > 0


def test_without_blocked_days_the_score_is_unchanged():
    starts = [0, 2 * DAY, 3 * DAY, 5 * DAY]
    assert spacing_score(starts, []) == spacing_score(starts)


# --- Linked to last week -------------------------------------------------------

SLEEP = SleepRule(id="sleep", min_minutes=360, target_minutes=480)


@pytest.mark.slow
def test_first_session_keeps_an_even_gap_from_last_weeks_last():
    # Last week's last session was Sunday 23:00 (an hour before the week).
    # Four sessions are 42 h apart, so the first is Tuesday 17:00.
    starts, penalty = solve_sessions(4, [], last_start=-HOUR)
    assert penalty == 0
    assert starts[0] == 41 * HOUR
    assert spacing_score(starts, last_start=-HOUR) == 0


def test_spacing_score_counts_the_gap_from_last_week():
    starts = [0, 42 * HOUR, 84 * HOUR, 126 * HOUR]
    assert spacing_score(starts) == 0  # a perfect loop on its own
    assert spacing_score(starts, last_start=-HOUR) > 0  # but only 1 h after last week's


def solve_sleep(last_week, rhythm=None, objective=None):
    model = cp_model.CpModel()
    sleep = add_sleep(model, SLEEP, last_week)
    goal = add_sleep_rhythm(model, rhythm, sleep, last_week) if rhythm else None
    model.add_no_overlap(sleep.intervals)
    model.minimize(objective(sleep, goal))
    solver = make_solver()
    assert solver.solve(model) == cp_model.OPTIMAL
    return solver, sleep, goal


def test_first_sleep_follows_last_weeks_last_sleep():
    # Last week's last sleep started Sunday 22:00: this week's first sleep
    # starts at least 12 hours later, so no earlier than Monday 10:00.
    last_week = LastWeek(sleep_starts=(-2 * HOUR,))
    solver, sleep, _ = solve_sleep(last_week, objective=lambda s, _: s.slots[0])
    assert solver.value(sleep.slots[0]) * SLOT_MINUTES == 10 * HOUR
    assert len(sleep.placements) == 7  # no wrapped copy of the last sleep


def test_without_last_week_the_last_sleep_is_copied_to_monday():
    solver, sleep, _ = solve_sleep(None, objective=lambda s, _: s.penalty)
    assert len(sleep.placements) == 8


def test_last_weeks_bedtimes_pull_this_weeks_usual_bedtime():
    # Every bedtime is equally good on its own; last week's 09:00 decides.
    starts = tuple(-day * DAY_SLOTS * SLOT_MINUTES + 9 * HOUR for day in range(1, 8))
    rhythm = SleepRhythmRule(id="rhythm")
    solver, sleep, _ = solve_sleep(LastWeek(sleep_starts=starts), rhythm, lambda s, g: g.penalty)
    assert all(solver.value(slot) * SLOT_MINUTES % (24 * HOUR) == 9 * HOUR for slot in sleep.slots)


def test_a_must_rhythm_only_holds_this_week_to_one_bedtime():
    rhythm = SleepRhythmRule(id="rhythm", importance=Importance.MUST)
    model = cp_model.CpModel()
    last_week = LastWeek(sleep_starts=(-9 * HOUR,))  # 15:00 last Sunday
    sleep = add_sleep(model, SLEEP, last_week)
    parts = add_sleep_rhythm(model, rhythm, sleep, last_week)
    model.add(parts.must_part == 0)
    model.add(sleep.slots[0] == 22 * HOUR // SLOT_MINUTES)  # this week: 22:00
    solver = make_solver()
    assert solver.solve(model) == cp_model.OPTIMAL
    assert solver.value(parts.penalty) > 0  # last week still differs, softly
