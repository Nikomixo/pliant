"""Build one week's schedule from stored rules with OR-Tools CP-SAT.

Milestone 1 only has fixed events, so CP-SAT has nothing to choose yet. The
model is still built the same way movable events will be (interval
variables plus a no-overlap constraint), and event times are read back from
the solver, so the solver output is the only source of truth for the calendar.
"""

from datetime import date
from itertools import combinations

from ortools.sat.python import cp_model

from app.recurrence import Occurrence, expand_week, from_minutes, to_minutes
from app.schema import Conflict, FixedEvent, ScheduledEvent, ScheduleResult

STATUS_NAMES = {
    cp_model.OPTIMAL: "optimal",
    cp_model.FEASIBLE: "feasible",
    cp_model.INFEASIBLE: "infeasible",
}


def solve_week(events: list[FixedEvent], week_start: date) -> ScheduleResult:
    """Schedule every rule for the week starting Monday `week_start`."""
    occurrences = expand_week(events, week_start)

    # Fixed events cannot move, so an overlap can only be fixed by changing a
    # rule. Report which rules clash instead of handing CP-SAT a model that
    # is just "infeasible" with no explanation.
    conflicts = find_conflicts(occurrences)
    if conflicts:
        return ScheduleResult(status="infeasible", conflicts=tuple(conflicts))

    model, starts = build_model(occurrences, week_start)
    solver = cp_model.CpSolver()
    status = solver.solve(model)
    if status not in STATUS_NAMES:
        raise RuntimeError(f"CP-SAT returned {solver.status_name(status)}")
    if status == cp_model.INFEASIBLE:
        return ScheduleResult(status="infeasible")

    events_out = [
        read_event(occ, solver.value(start), week_start)
        for occ, start in zip(occurrences, starts)
    ]
    events_out.sort(key=lambda e: (e.start, e.rule_id))
    return ScheduleResult(status=STATUS_NAMES[status], events=tuple(events_out))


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


def build_model(
    occurrences: list[Occurrence], week_start: date
) -> tuple[cp_model.CpModel, list[cp_model.IntVar]]:
    """One interval per occurrence, and no two intervals may overlap.

    A fixed event's start is a variable whose domain is a single value. When
    movable events (exercise, sleep) arrive, they get the same kind of
    interval with a wider start domain, and the shared no-overlap constraint
    keeps them out of work hours.
    """
    model = cp_model.CpModel()
    starts = []
    intervals = []
    for i, occ in enumerate(occurrences):
        start_min = to_minutes(occ.start, week_start)
        size = to_minutes(occ.end, week_start) - start_min
        start = model.new_int_var(start_min, start_min, f"start_{occ.rule_id}_{i}")
        intervals.append(
            model.new_fixed_size_interval_var(start, size, f"interval_{occ.rule_id}_{i}")
        )
        starts.append(start)
    model.add_no_overlap(intervals)
    return model, starts


def read_event(occ: Occurrence, start_min: int, week_start: date) -> ScheduledEvent:
    """Turn a solved start time back into a calendar event."""
    start = from_minutes(start_min, week_start)
    return ScheduledEvent(
        rule_id=occ.rule_id,
        title=occ.title,
        category=occ.category,
        start=start,
        end=start + (occ.end - occ.start),
    )
