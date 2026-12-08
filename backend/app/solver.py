"""Build one week's schedule from stored rules with OR-Tools CP-SAT.

Every event becomes an interval in one CP-SAT model:
- fixed events (work, commute, appointments) have a start with a single
  allowed value
- session goals (exercise) have starts the solver chooses on a 15-minute grid

One no-overlap constraint keeps all of them apart. Event times are read back
from the solver, so the solver output is the only source of truth for the
calendar.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import combinations

from ortools.sat.python import cp_model

from app.recurrence import (
    DAYS_PER_WEEK,
    MINUTES_PER_DAY,
    Occurrence,
    expand_week,
    from_minutes,
    to_minutes,
)
from app.schema import (
    SLOT_MINUTES,
    Conflict,
    EventCategory,
    Facts,
    FixedEvent,
    Rule,
    ScheduledEvent,
    ScheduleResult,
    SessionGoal,
    UnmetGoal,
)

WEEK_MINUTES = DAYS_PER_WEEK * MINUTES_PER_DAY
WEEK_SLOTS = WEEK_MINUTES // SLOT_MINUTES

# Stop searching after this long. If a schedule was found but not proven
# best, the result is "feasible" instead of "optimal".
TIME_LIMIT_SECONDS = 10.0

STATUS_NAMES = {
    cp_model.OPTIMAL: "optimal",
    cp_model.FEASIBLE: "feasible",
    cp_model.INFEASIBLE: "infeasible",
}


@dataclass(frozen=True)
class Placement:
    """An event in the model, waiting for the solver to fix its start."""

    rule_id: str
    title: str
    category: EventCategory
    start_minutes: cp_model.LinearExprT  # minutes from the week start
    duration_minutes: int


def solve_week(rules: Sequence[Rule], week_start: date, facts: Facts) -> ScheduleResult:
    """Schedule every rule for the week starting Monday `week_start`."""
    fixed = [r for r in rules if isinstance(r, FixedEvent)]
    goals = [r for r in rules if isinstance(r, SessionGoal)]
    missing = find_missing_facts(fixed, facts)

    occurrences = expand_week(fixed, week_start, facts.commute_minutes or 0)

    # Fixed events cannot move, so an overlap can only be fixed by changing a
    # rule. Report which rules clash instead of handing CP-SAT a model that
    # is just "infeasible" with no explanation.
    conflicts = find_conflicts(occurrences)
    if conflicts:
        return ScheduleResult(
            status="infeasible", conflicts=tuple(conflicts), missing_facts=missing
        )

    model = cp_model.CpModel()
    placements, intervals = add_fixed_events(model, occurrences, week_start)
    penalties = []
    for goal in goals:
        goal_placements, goal_intervals, penalty = add_session_goal(model, goal)
        placements += goal_placements
        intervals += goal_intervals
        penalties.append(penalty)
    model.add_no_overlap(intervals)
    if penalties:
        model.minimize(sum(penalties))

    solver = make_solver()
    status = solver.solve(model)
    if status == cp_model.INFEASIBLE:
        # The fixed events were checked above and fit together, so the
        # session goals are what cannot be met. With several goals this
        # names all of them; scenario 7 will narrow it down.
        return ScheduleResult(
            status="infeasible",
            unmet=tuple(
                UnmetGoal(
                    rule_id=g.id,
                    reason=(
                        f"{g.min_sessions_per_week} sessions of {g.session_minutes} "
                        "minutes do not fit around the fixed events this week"
                    ),
                )
                for g in goals
            ),
            missing_facts=missing,
        )
    if status not in STATUS_NAMES:
        # UNKNOWN: the time limit ran out before any schedule was found.
        raise RuntimeError(f"CP-SAT returned {solver.status_name(status)}")

    events = sorted(
        (read_event(p, solver, week_start) for p in placements),
        key=lambda e: (e.start, e.rule_id),
    )
    return ScheduleResult(
        status=STATUS_NAMES[status], events=tuple(events), missing_facts=missing
    )


def find_missing_facts(fixed: list[FixedEvent], facts: Facts) -> tuple[str, ...]:
    """Facts the rules depend on that the user has not given yet."""
    has_work = any(e.category == EventCategory.WORK for e in fixed)
    if has_work and facts.commute_minutes is None:
        return ("commute_minutes",)
    return ()


def find_conflicts(occurrences: list[Occurrence]) -> list[Conflict]:
    """Every pair of occurrences that overlap in time.

    Touching is allowed: a shift ending at 07:30 and one starting at 07:30 do
    not conflict.
    """
    conflicts = []
    for a, b in combinations(occurrences, 2):
        overlap_start = max(a.start, b.start)
        overlap_end = min(a.end, b.end)
        if overlap_start < overlap_end:
            conflicts.append(Conflict(
                rule_ids=(a.rule_id, b.rule_id),
                overlap_start=overlap_start,
                overlap_end=overlap_end,
            ))
    return conflicts


def add_fixed_events(
    model: cp_model.CpModel, occurrences: list[Occurrence], week_start: date
) -> tuple[list[Placement], list[cp_model.IntervalVar]]:
    """One interval per fixed occurrence, with a start that cannot move.

    The start is still a variable (with a single allowed value) so it is
    read back from the solver like every other event.
    """
    placements, intervals = [], []
    for i, occ in enumerate(occurrences):
        start_min = to_minutes(occ.start, week_start)
        size = to_minutes(occ.end, week_start) - start_min
        start = model.new_int_var(start_min, start_min, f"start_{occ.rule_id}_{i}")
        intervals.append(
            model.new_fixed_size_interval_var(start, size, f"interval_{occ.rule_id}_{i}")
        )
        placements.append(Placement(occ.rule_id, occ.title, occ.category, start, size))
    return placements, intervals


def add_session_goal(
    model: cp_model.CpModel, goal: SessionGoal
) -> tuple[list[Placement], list[cp_model.IntervalVar], cp_model.LinearExprT]:
    """Movable sessions for one goal, and that goal's spacing penalty."""
    count = goal.min_sessions_per_week
    size_slots = goal.session_minutes // SLOT_MINUTES

    # Each session starts on a 15-minute slot and must end inside the week.
    slots = [
        model.new_int_var(0, WEEK_SLOTS - size_slots, f"slot_{goal.id}_{i}")
        for i in range(count)
    ]

    # Sessions are interchangeable, so fix their order: session i ends before
    # session i+1 starts. Without this the solver would explore the same
    # schedule once for every ordering of the sessions.
    for earlier, later in zip(slots, slots[1:]):
        model.add(earlier + size_slots <= later)

    placements, intervals = [], []
    for i, slot in enumerate(slots):
        start = slot * SLOT_MINUTES
        intervals.append(
            model.new_fixed_size_interval_var(start, goal.session_minutes, f"interval_{goal.id}_{i}")
        )
        placements.append(Placement(goal.id, goal.title, goal.category, start, goal.session_minutes))

    return placements, intervals, spacing_penalty(model, slots, goal.id)


def spacing_penalty(
    model: cp_model.CpModel, slots: list[cp_model.IntVar], name: str
) -> cp_model.LinearExprT:
    """How unevenly the sessions are spread over the week (0 = perfectly even).

    Gaps are measured start to start, and the week is treated as a loop: the
    last gap runs from the last session to the first session of next week.
    The gaps always add up to one week, so the ideal gap is week / count.

    Penalty = sum over gaps of (count * gap - week)^2. That is
    count^2 * (gap - ideal)^2, scaled by count so it stays an integer.
    Squaring means one very long gap costs more than several slightly-off ones.
    See spacing_score below for the same formula on plain numbers.
    """
    count = len(slots)
    gaps = [later - earlier for earlier, later in zip(slots, slots[1:])]
    gaps.append(slots[0] + WEEK_SLOTS - slots[-1])  # wrap around to next week

    squares = []
    for i, gap in enumerate(gaps):
        deviation = model.new_int_var(-WEEK_SLOTS, count * WEEK_SLOTS, f"dev_{name}_{i}")
        model.add(deviation == count * gap - WEEK_SLOTS)
        square = model.new_int_var(0, (count * WEEK_SLOTS) ** 2, f"sq_{name}_{i}")
        model.add_multiplication_equality(square, [deviation, deviation])
        squares.append(square)
    return sum(squares)


def spacing_score(start_minutes: Sequence[int]) -> int:
    """The spacing penalty for sessions at these starts (minutes from the
    week start, on the 15-minute grid). Same formula as spacing_penalty."""
    slots = sorted(m // SLOT_MINUTES for m in start_minutes)
    count = len(slots)
    gaps = [b - a for a, b in zip(slots, slots[1:])] + [slots[0] + WEEK_SLOTS - slots[-1]]
    return sum((count * gap - WEEK_SLOTS) ** 2 for gap in gaps)


def make_solver() -> cp_model.CpSolver:
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = TIME_LIMIT_SECONDS
    # Many schedules can be equally good. One worker and a fixed seed make
    # CP-SAT pick the same one every time, so tests and users see stable
    # results for the same input.
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    return solver


def read_event(p: Placement, solver: cp_model.CpSolver, week_start: date) -> ScheduledEvent:
    """Turn a solved start time back into a calendar event."""
    start = from_minutes(solver.value(p.start_minutes), week_start)
    return ScheduledEvent(
        rule_id=p.rule_id,
        title=p.title,
        category=p.category,
        start=start,
        end=start + timedelta(minutes=p.duration_minutes),
    )
