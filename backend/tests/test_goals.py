"""Session goals with paused (blocked) days, on a bare model."""

from ortools.sat.python import cp_model

from app.goals import DAY_SLOTS, WEEK_SLOTS, add_session_goal, allowed_starts, spacing_score
from app.schema import SLOT_MINUTES, SessionGoal

DAY = DAY_SLOTS * SLOT_MINUTES  # one day in minutes
THU_TO_SUN = [(3 * DAY_SLOTS, WEEK_SLOTS)]  # blocked slots


def solve_sessions(count, blocked):
    goal = SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=count,
                       session_minutes=60)
    model = cp_model.CpModel()
    parts = add_session_goal(model, goal, blocked)
    model.minimize(parts.penalty)
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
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
