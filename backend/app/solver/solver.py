"""Build one week's schedule from stored rules with OR-Tools CP-SAT.

Every event becomes an interval in one CP-SAT model:
- fixed events (work, commute, appointments) have a start with a single
  allowed value
- soft goals (exercise, sleep) have starts the solver chooses on a 15-minute
  grid (see goals.py)

One no-overlap constraint keeps all of them apart. Event times are read back
from the solver, so the solver output is the only source of truth for the
calendar.

Soft goals are optimized one at a time, most important first (see
priority.py). After each pass its result is locked in as a constraint, so a
less important goal can never make a more important one worse.

Given the previous schedule for the week, each pass also pays a cost for
every event it moves (config.MOVE_COST), and a final pass moves as few
events as possible. The differences are then listed with their causes
(changes.py). Given the current time (`frozen_before`), nothing that has
already started moves.

A Pause takes its rules out for a date range (pauses.py): paused fixed
occurrences are not expanded, and a paused session goal places fewer
sessions, none on a paused day.

When the sessions do not all fit around the hard rules, a normal session
goal places as many as fit and is reported with the rules that take the
time (scenario 7). Only a `must` goal makes the week infeasible.

User-supplied buffers (buffers.py) keep free time between kinds of event.
Each is a soft goal ranked like the others; a buffer that is not kept is
reported, never dropped silently.

Weeks are solved one at a time. Given last week's final schedule
(`last_week`), the week starts where last week really ended (boundary.py);
without it the week is a loop. Next Monday's fixed events are always in
the model as context, so nothing this week runs into them.
"""

import math
import time as clock
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from itertools import combinations

from ortools.sat.python import cp_model

from app.solver.boundary import carried_in, check_last_week, last_week_ends
from app.solver.buffers import (
    add_buffer,
    buffer_report,
    covers_goal,
    fixed_spans,
    movable_spans,
    schedule_spans,
)
from app.solver.changes import compare_schedules
from app.core.config import MOVE_COST, TIME_LIMIT_SECONDS
from app.solver.goals import (  # noqa: F401  (WEEK_MINUTES, spacing_score: public API)
    DAY_SLOTS,
    WEEK_MINUTES,
    Blocked,
    Frozen,
    GoalParts,
    LastWeek,
    Placement,
    PreviousSlot,
    add_frozen,
    add_session_goal,
    add_sleep,
    add_sleep_rhythm,
    count_moves,
    spacing_score,
)
from app.solver.pauses import check_pauses, paused_days, paused_reports, scaled_count
from app.solver.priority import is_must, rank_goals
from app.solver.shortfall import count_reason, largest_first, sleep_reason, time_taken
from app.core.recurrence import (
    DAYS_PER_WEEK,
    Occurrence,
    expand_next_monday,
    expand_week,
    from_minutes,
    occurs_on,
    owner_rule_id,
    to_minutes,
)
from app.core.schema import (
    Buffer,
    Conflict,
    EventCategory,
    Facts,
    FixedEvent,
    Override,
    Pause,
    Rule,
    ScheduledEvent,
    ScheduleResult,
    SLOT_MINUTES,
    SessionGoal,
    SleepRhythmRule,
    SleepRule,
    SoftGoal,
    UnmetGoal,
)


@dataclass
class BuiltModel:
    model: cp_model.CpModel
    placements: list[Placement]
    penalties: dict[str, cp_model.LinearExprT]  # goal id -> its penalty


# (placement, start minutes, duration minutes) for every event
Snapshot = list[tuple[Placement, int, int]]


def solve_week(
    rules: Sequence[Rule],
    week_start: date,
    facts: Facts,
    previous: ScheduleResult | None = None,
    frozen_before: datetime | None = None,
    last_week: ScheduleResult | None = None,
) -> ScheduleResult:
    """Schedule every rule for the week starting Monday `week_start`.

    `previous` is the schedule the user has for this week now, if any.
    Events are then only moved when it is worth it, and the result lists
    what changed and why.

    `frozen_before` is the current time: sleeps and sessions in `previous`
    that started before it stay exactly as they were, nothing new is placed
    before it, and an override may not change a shift that already started.
    It needs `previous`, since otherwise the past is unknown.

    Pauses in `rules` take their rules out for their dates; what they do to
    this week is reported in `paused`.

    `last_week` is the final schedule of the week before, if planned. Its
    sleeps and sessions that run into this Monday stay where they are, the
    first sleep and session follow its last ones, and its bedtimes count in
    the rhythm. A clash between those and this week's fixed events is a
    conflict. Without it, the week is a loop: Monday morning is assumed to
    look like this Sunday night.
    """
    check_previous(previous, week_start)
    check_last_week(last_week, week_start)
    if frozen_before is not None and previous is None:
        raise ValueError("frozen_before needs the previous schedule: the past is unknown without it")
    check_overrides(rules)
    check_pauses(rules)
    check_buffers(rules)
    rule_ids = {r.id for r in rules}
    fixed = [r for r in rules if isinstance(r, FixedEvent)]
    overrides = [r for r in rules if isinstance(r, Override)]
    pauses = [r for r in rules if isinstance(r, Pause)]
    goals, unmet = usable_goals([r for r in rules if not isinstance(r, FixedEvent | Override | Pause)])
    carried, ends = [], None
    if last_week is not None:
        carried = carried_in(last_week, week_start, {g.id for g in goals})
        ends = last_week_ends(last_week, week_start, goals)
    missing = find_missing_facts(fixed, facts)

    commute = facts.commute_minutes or 0
    occurrences = expand_week(fixed, week_start, commute, overrides, pauses)
    # Next Monday's fixed events stay in the model as context, so this
    # week's late-Sunday sleep cannot run into them (they are not output).
    context = expand_next_monday(fixed, week_start, commute, overrides, pauses)
    if frozen_before is not None:
        check_not_started(occurrences, rules, frozen_before, previous)
        check_pauses_not_started(fixed, pauses, week_start, frozen_before, previous)

    frozen = None
    if frozen_before is not None:
        frozen = frozen_past(previous, {g.id for g in goals}, to_minutes(frozen_before, week_start))
    goals, blocked, counts = plan_sessions(goals, pauses, week_start, frozen)
    paused = tuple(paused_reports(rules, week_start, counts))

    # Fixed events cannot move, so an overlap can only be fixed by changing a
    # rule. Report which rules clash instead of handing CP-SAT a model that
    # is just "infeasible" with no explanation.
    # Last week's events carried into Monday are fixed here, so a clash with
    # them is reported like any clash between fixed events.
    occurrences += carried
    conflicts = find_conflicts(occurrences, context)
    occurrences += merge_blocks(context)
    if conflicts:
        return ScheduleResult(
            status="infeasible", week_start=week_start, conflicts=tuple(conflicts),
            unmet=tuple(unmet), missing_facts=missing, paused=paused,
        )

    deadline = clock.monotonic() + TIME_LIMIT_SECONDS
    old_slots = previous_slots(previous, rule_ids) if previous is not None else None
    snapshot, all_optimal = solve_goals(occurrences, week_start, goals, frozen, blocked,
                                        old_slots, deadline, ends)
    shortfalls = []
    if snapshot is None:
        # The sessions may just not all fit: place as many as do (scenario 7).
        fitted = fit_session_counts(occurrences, week_start, goals, frozen, blocked, deadline, ends)
        if fitted is not None:
            goals, shortfalls, proven = fitted
            snapshot, all_optimal = solve_goals(occurrences, week_start, goals, frozen, blocked,
                                                old_slots, deadline, ends)
            all_optimal &= proven
    if snapshot is None:
        unmet += explain_unmet(occurrences, week_start, goals, frozen, blocked, ends)
        return ScheduleResult(
            status="infeasible", week_start=week_start, unmet=tuple(unmet), missing_facts=missing,
            paused=paused,
        )
    unmet += shortfalls
    unmet += sleep_cut_by_others(snapshot, occurrences, week_start, goals, frozen, deadline, ends)
    unmet += unkept_buffers(snapshot, goals, week_start, {r.id for r in fixed})

    events = read_events(snapshot, week_start)
    changes = []
    if previous is not None:
        fixed_ids = {r.id for r in fixed}
        changes = compare_schedules(
            previous.events, events, week_start, rule_ids, fixed_ids, pauses, shortfalls,
        )
    return ScheduleResult(
        status="optimal" if all_optimal else "feasible",
        week_start=week_start,
        events=tuple(events),
        unmet=tuple(unmet),
        missing_facts=missing,
        changes=tuple(changes),
        paused=paused,
    )


# --- Checking the rules ------------------------------------------------------

def usable_goals(goals: list[SoftGoal]) -> tuple[list[SoftGoal], list[UnmetGoal]]:
    """Goals the solver can act on, and the ones it cannot, with reasons."""
    sleep_rules = [g for g in goals if isinstance(g, SleepRule)]
    rhythm_rules = [g for g in goals if isinstance(g, SleepRhythmRule)]
    if len(sleep_rules) > 1 or len(rhythm_rules) > 1:
        # Storage should never let this happen, so it is an error, not a report.
        raise ValueError("at most one sleep rule and one sleep rhythm rule are allowed")

    unmet = []
    if rhythm_rules and not sleep_rules:
        unmet.append(UnmetGoal(
            rule_id=rhythm_rules[0].id,
            reason="a steady sleep rhythm needs a sleep rule, and there is none",
        ))
        goals = [g for g in goals if not isinstance(g, SleepRhythmRule)]
    return goals, unmet


def check_overrides(rules: Sequence[Rule]) -> None:
    """Raise if an override cannot apply: its rule is missing or is not a
    fixed event, the rule has no occurrence on that date, its start equals
    its (possibly kept) end time, or another override already changes the
    same occurrence.

    The storage and chat layer call this before saving an override, so the
    user is asked again instead of an override being silently ignored.
    """
    by_id = {r.id: r for r in rules}
    targeted = set()
    for o in (r for r in rules if isinstance(r, Override)):
        target = by_id.get(o.rule_id)
        if target is None:
            raise ValueError(f"override '{o.id}': there is no rule '{o.rule_id}'")
        if not isinstance(target, FixedEvent):
            raise ValueError(f"override '{o.id}': '{o.rule_id}' is not a fixed event")
        if not occurs_on(target.recurrence, o.date):
            raise ValueError(f"override '{o.id}': '{o.rule_id}' does not happen on {o.date}")
        if o.start_time == (o.end_time or target.end_time):
            # A start-only override that lands on the rule's end: 0 or 24 hours?
            raise ValueError(f"override '{o.id}': the new start equals the end time")
        if (o.rule_id, o.date) in targeted:
            raise ValueError(f"override '{o.id}': '{o.rule_id}' on {o.date} already has an override")
        targeted.add((o.rule_id, o.date))


def check_buffers(rules: Sequence[Rule]) -> None:
    """Raise if a buffer names a rule that does not exist, so the user is
    asked again instead of the buffer silently covering nothing."""
    rule_ids = {r.id for r in rules}
    for b in (r for r in rules if isinstance(r, Buffer)):
        for side in (b.first, b.then):
            if side is not None and side.rule_id is not None and side.rule_id not in rule_ids:
                raise ValueError(f"buffer '{b.id}': there is no rule '{side.rule_id}'")


def check_not_started(
    occurrences: list[Occurrence],
    rules: Sequence[Rule],
    frozen_before: datetime,
    previous: ScheduleResult,
) -> None:
    """Raise if an override changes a shift that already started, or would
    move its start into the past.

    An override the previous schedule already shows is not a change, so it
    passes even once its shift is under way.
    """
    overrides = {r.id: r for r in rules if isinstance(r, Override)}
    fixed = {r.id: r for r in rules if isinstance(r, FixedEvent)}
    shown = {e.override_id for e in previous.events if e.override_id}
    for occ in occurrences:
        if occ.override_id is None or occ.override_id in shown or occ.rule_id not in fixed:
            continue  # commute blocks are checked through their shift
        o = overrides[occ.override_id]
        normal_start = datetime.combine(o.date, fixed[o.rule_id].start_time)
        if min(normal_start, occ.start) < frozen_before:
            raise ValueError(
                f"override '{o.id}': '{o.rule_id}' on {o.date} has already started "
                f"(or would start) before {frozen_before:%a %Y-%m-%d %H:%M}"
            )


def frozen_past(previous: ScheduleResult, goal_ids: set[str], minute: int) -> Frozen:
    """The previous sleeps and sessions that started before `minute`."""
    kept = [slot for slot in previous_slots(previous, goal_ids) if slot[1] < minute]
    return Frozen(kept, minute)


def check_pauses_not_started(
    fixed: list[FixedEvent],
    pauses: list[Pause],
    week_start: date,
    frozen_before: datetime,
    previous: ScheduleResult,
) -> None:
    """Raise if a pause takes out a fixed occurrence that already started.

    A pause the previous schedule already shows (the occurrence is not in
    it) is not a change, so it passes.
    """
    shown = {(e.rule_id, e.start) for e in previous.events}
    for pause in pauses:
        for event in (e for e in fixed if e.id in pause.rule_ids):
            for offset in range(-1, DAYS_PER_WEEK):
                day = week_start + timedelta(days=offset)
                start = datetime.combine(day, event.start_time)
                if (
                    pause.covers(day) and occurs_on(event.recurrence, day)
                    and start < frozen_before and (event.id, start) in shown
                ):
                    raise ValueError(
                        f"pause '{pause.id}': '{event.id}' on {day} has already started "
                        f"before {frozen_before:%a %Y-%m-%d %H:%M}"
                    )


def plan_sessions(
    goals: list[SoftGoal], pauses: list[Pause], week_start: date, frozen: Frozen | None
) -> tuple[list[SoftGoal], dict[str, Blocked], dict[str, int]]:
    """Fit each session goal to its paused days this week.

    Returns the goals (a paused session goal with its count for this week,
    and left out if that is 0), the slot ranges each may not start in, and
    the count of every paused session goal. The past stays as it was: only
    the part of a paused day after the frozen minute is blocked, and the
    count never drops below the sessions already done.
    """
    planned, blocked, counts = [], {}, {}
    for goal in goals:
        days = paused_days(pauses, goal.id, week_start) if isinstance(goal, SessionGoal) else []
        if not days:
            planned.append(goal)
            continue
        done = len([s for s in frozen.kept if s[0] == goal.id]) if frozen else 0
        counts[goal.id] = max(scaled_count(goal.min_sessions_per_week, len(days)), done)
        blocked[goal.id] = blocked_slots(days, week_start, frozen)
        if counts[goal.id] > 0:
            # model_copy skips validation, which would refuse a count below
            # the goal's own; this copy only lives for this week's model.
            planned.append(goal.model_copy(update={"min_sessions_per_week": counts[goal.id]}))
    return planned, blocked, counts


def blocked_slots(days: list[date], week_start: date, frozen: Frozen | None) -> Blocked:
    """The paused days as merged slot ranges, minus the frozen past."""
    first_free = math.ceil(frozen.minute / SLOT_MINUTES) if frozen else 0
    ranges = []
    for day in days:
        index = (day - week_start).days
        start = max(index * DAY_SLOTS, first_free)
        end = (index + 1) * DAY_SLOTS
        if start >= end:
            continue  # the whole day is already in the past
        if ranges and ranges[-1][1] == start:
            ranges[-1] = (ranges[-1][0], end)
        else:
            ranges.append((start, end))
    return ranges


def check_previous(previous: ScheduleResult | None, week_start: date) -> None:
    """The previous schedule must be for this same week, or the comparison
    would report nonsense changes."""
    if previous is not None and previous.week_start != week_start:
        raise ValueError(
            f"the previous schedule is for the week of {previous.week_start}, not {week_start}"
        )


def previous_slots(previous: ScheduleResult, rule_ids: set[str]) -> list[PreviousSlot]:
    """Previous events that moves are counted against, in solver minutes.

    Events of deleted rules are left out (they are reported as removed by
    compare_schedules). So are events starting before the week: a sleep
    there is the copy of this week's last sleep, which already counts.
    """
    slots = []
    for e in previous.events:
        start = to_minutes(e.start, previous.week_start)
        if owner_rule_id(e.rule_id) in rule_ids and start >= 0:
            slots.append((e.rule_id, start, to_minutes(e.end, previous.week_start) - start))
    return slots


def find_missing_facts(fixed: list[FixedEvent], facts: Facts) -> tuple[str, ...]:
    """Facts the rules depend on that the user has not given yet."""
    has_work = any(e.category == EventCategory.WORK for e in fixed)
    if has_work and facts.commute_minutes is None:
        return ("commute_minutes",)
    return ()


def find_conflicts(
    occurrences: list[Occurrence], context: Sequence[Occurrence] = ()
) -> list[Conflict]:
    """Every pair of occurrences that overlap in time, including this week's
    occurrences against next week's `context`. Two context occurrences that
    clash are next week's problem, so they are not reported here.

    Touching is allowed: a shift ending at 07:30 and one starting at 07:30 do
    not conflict.
    """
    pairs = [*combinations(occurrences, 2), *((a, b) for a in occurrences for b in context)]
    conflicts = []
    for a, b in pairs:
        overlap_start = max(a.start, b.start)
        overlap_end = min(a.end, b.end)
        if overlap_start < overlap_end:
            # An override that causes a clash is the rule to change, so it is
            # named instead of the rule it overrides.
            conflicts.append(Conflict(
                rule_ids=(a.override_id or a.rule_id, b.override_id or b.rule_id),
                overlap_start=overlap_start,
                overlap_end=overlap_end,
            ))
    return conflicts


def merge_blocks(context: list[Occurrence]) -> list[Occurrence]:
    """Next Monday's occurrences as non-overlapping blocks. They only keep
    this week's events out, and two of them may clash with each other
    (next week reports that), which one no-overlap constraint would refuse.
    A merged block keeps the first occurrence's rule id."""
    blocks: list[Occurrence] = []
    for occ in sorted(context, key=lambda o: o.start):
        if blocks and occ.start < blocks[-1].end:
            blocks[-1] = replace(blocks[-1], end=max(blocks[-1].end, occ.end))
        else:
            blocks.append(occ)
    return blocks


# Longest a single "does it fit?" check may take, in seconds (wall clock and
# deterministic work).
CHECK_SECONDS = 2.0


# --- Building the model ------------------------------------------------------

def build_model(
    occurrences: list[Occurrence],
    week_start: date,
    goals: list[SoftGoal],
    frozen: Frozen | None = None,
    blocked: dict[str, Blocked] | None = None,
    last_week: LastWeek | None = None,
) -> BuiltModel:
    """Fixed events, every goal's events, one no-overlap, `must` goals
    turned into hard constraints, and the past kept as it was. `blocked`
    holds the slot ranges each session goal may not start in (paused days).
    `last_week` links the goals to how last week ended (None: a loop)."""
    model = cp_model.CpModel()
    placements, intervals = add_fixed_events(model, occurrences, week_start)
    penalties = {}

    parts: dict[str, GoalParts] = {}
    sleep_parts = None
    for goal in goals:
        if isinstance(goal, SessionGoal):
            last_start = last_week.last_sessions.get(goal.id) if last_week else None
            parts[goal.id] = add_session_goal(model, goal, (blocked or {}).get(goal.id, ()),
                                              last_start)
        elif isinstance(goal, SleepRule):
            parts[goal.id] = sleep_parts = add_sleep(model, goal, last_week)
    for goal in goals:
        if isinstance(goal, SleepRhythmRule):
            parts[goal.id] = add_sleep_rhythm(model, goal, sleep_parts, last_week)

    # Buffers act on every event, so they come last: the fixed events (a
    # shift joined with its commutes) and every sleep and session.
    buffers = [g for g in goals if isinstance(g, Buffer)]
    if buffers:
        fixed_items = [
            (o.rule_id, o.category, to_minutes(o.start, week_start), to_minutes(o.end, week_start))
            for o in occurrences
        ]
        movable = [p for part in parts.values() for p in part.placements]
        spans = fixed_spans(fixed_items) + movable_spans(movable)
        for goal in buffers:
            parts[goal.id] = add_buffer(model, goal, spans)

    for goal in goals:
        placements += parts[goal.id].placements
        intervals += parts[goal.id].intervals
        penalties[goal.id] = parts[goal.id].penalty
        # `must` on sleep length or rhythm: the soft part becomes hard.
        # `must` on a session goal changes nothing here: its count is
        # already hard, and spacing cannot be (it is just ranked first).
        if is_must(goal) and not isinstance(goal, SessionGoal):
            model.add(parts[goal.id].must_part == 0)

    model.add_no_overlap(intervals)
    if frozen is not None:
        add_frozen(model, placements, frozen)
    return BuiltModel(model, placements, penalties)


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
        placements.append(Placement(
            occ.rule_id, occ.title, occ.category, start, size, override_id=occ.override_id,
        ))
    return placements, intervals


# --- Solving in ranked passes -------------------------------------------------

def solve_goals(
    occurrences: list[Occurrence],
    week_start: date,
    goals: list[SoftGoal],
    frozen: Frozen | None,
    blocked: dict[str, Blocked],
    old_slots: list[PreviousSlot] | None,
    deadline: float,
    last_week: LastWeek | None = None,
) -> tuple[Snapshot | None, bool]:
    """Build the model and run the ranked passes (with move costs if there
    is a previous schedule)."""
    built = build_model(occurrences, week_start, goals, frozen, blocked, last_week)
    moves = None
    if old_slots is not None:
        moves = count_moves(built.model, built.placements, old_slots)
    return run_ranked_passes(built, goals, deadline, moves)


def plan_passes(
    built: BuiltModel, goals: list[SoftGoal], moves: cp_model.LinearExprT | None
) -> list[tuple[cp_model.LinearExprT | None, cp_model.LinearExprT | None]]:
    """(objective, value to lock in afterwards) for each pass, in order.

    One pass per goal, most important first. With a previous schedule, each
    goal's objective also charges its exchange rate per moved event, and a
    last pass moves as few events as possible. Only the goal's own penalty
    is locked in, never the moves, so a later goal can still move an event
    if it gains more than its own rate.
    """
    passes = []
    for goal in rank_goals(goals):
        penalty = built.penalties[goal.id]
        rate = MOVE_COST[goal.goal_category]
        objective = penalty if moves is None or rate is None else penalty + rate * moves
        passes.append((objective, penalty))
    if moves is not None and not isinstance(moves, int):  # int: nothing can move
        passes.append((moves, None))
    return passes or [(None, None)]


def run_ranked_passes(
    built: BuiltModel,
    goals: list[SoftGoal],
    deadline: float,
    moves: cp_model.LinearExprT | None = None,
) -> tuple[Snapshot | None, bool]:
    """Run the passes from plan_passes, locking in each goal's result.

    Returns the final schedule (None if the hard rules cannot all hold) and
    whether every pass was proven optimal. All passes share one deadline.
    """
    model = built.model
    snapshot, all_optimal = None, True

    for objective, penalty in plan_passes(built, goals, moves):
        remaining = deadline - clock.monotonic()
        if remaining <= 0 and snapshot is not None:
            all_optimal = False  # out of time: keep what we have
            break
        if objective is not None:
            model.minimize(objective)

        solver = make_solver(max(remaining, 0.1))
        status = solver.solve(model)
        if status == cp_model.INFEASIBLE:
            # Only the first pass can be infeasible: later passes start from
            # a schedule that already meets every lock.
            return None, False
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            if snapshot is None:
                raise RuntimeError(f"CP-SAT found no schedule in time ({solver.status_name(status)})")
            all_optimal = False
            break

        all_optimal &= status == cp_model.OPTIMAL
        snapshot = take_snapshot(solver, built.placements)
        if penalty is not None:
            # Lock in: later passes may not make this goal any worse. If the
            # pass ran out of time, its best value so far is what gets locked.
            model.add(penalty <= solver.value(penalty))
        start_from(model, solver)

    return snapshot, all_optimal


def make_solver(max_seconds: float) -> cp_model.CpSolver:
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max_seconds
    # Many schedules can be equally good. One worker and a fixed seed make
    # CP-SAT pick the same one every time, so tests and users see stable
    # results for the same input.
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    return solver


def start_from(model: cp_model.CpModel, solver: cp_model.CpSolver) -> None:
    """Give the next pass this pass's schedule as a starting point. It meets
    every lock, so the next pass always has a valid schedule to improve on."""
    model.clear_hints()
    for i in range(len(model.proto.variables)):
        var = model.get_int_var_from_proto_index(i)
        model.add_hint(var, solver.value(var))


def take_snapshot(solver: cp_model.CpSolver, placements: list[Placement]) -> Snapshot:
    return [
        (p, solver.value(p.start_minutes), solver.value(p.duration_minutes))
        for p in placements
    ]


# --- Explaining what cannot be met --------------------------------------------

def explain_unmet(
    occurrences: list[Occurrence],
    week_start: date,
    goals: list[SoftGoal],
    frozen: Frozen | None = None,
    blocked: dict[str, Blocked] | None = None,
    last_week: LastWeek | None = None,
) -> list[UnmetGoal]:
    """Why the hard parts of the goals cannot all hold.

    Only goals with a hard part can make the schedule impossible: session
    counts, the sleep minimum (or target, if `must`), and the rhythm if
    `must`. Each is tried alone with the fixed events. A goal that fails
    alone is reported with its own reason. If every goal fits alone, they
    only fail together: all are reported, so the user can say which one wins.
    """
    # Rhythm and buffers last: they are only checked once the goals they act
    # on are known to fit. Only `must` ones are hard.
    hard = [g for g in goals if not isinstance(g, SleepRhythmRule | Buffer)]
    hard += [g for g in goals if isinstance(g, SleepRhythmRule | Buffer) and is_must(g)]
    sleep_rules = [g for g in goals if isinstance(g, SleepRule)]

    alone_fails = []
    for goal in hard:
        if isinstance(goal, SleepRhythmRule):
            if any(f.rule_id in {s.id for s in sleep_rules} for f in alone_fails):
                continue  # sleep itself does not fit; that is the reason to report
            needed = [goal, *sleep_rules]
        elif isinstance(goal, Buffer):
            covered = [g for g in goals if isinstance(g, SleepRule | SessionGoal) and covers_goal(goal, g)]
            if any(f.rule_id in {g.id for g in covered} for f in alone_fails):
                continue  # what the buffer acts on does not fit; report that
            needed = [goal, *covered]
        else:
            needed = [goal]
        if not fits(occurrences, week_start, needed, frozen, blocked, last_week):
            alone_fails.append(UnmetGoal(rule_id=goal.id, reason=alone_reason(goal)))
    if alone_fails:
        return alone_fails

    names = ", ".join(g.id for g in hard)
    return [
        UnmetGoal(
            rule_id=g.id,
            reason=f"fits alone, but these goals cannot all fit together: {names}",
        )
        for g in hard
    ]


def fits(
    occurrences: list[Occurrence],
    week_start: date,
    goals: list[SoftGoal],
    frozen: Frozen | None = None,
    blocked: dict[str, Blocked] | None = None,
    last_week: LastWeek | None = None,
) -> bool:
    return check_fit(occurrences, week_start, goals, frozen, blocked, last_week=last_week) == "fits"


def check_fit(
    occurrences: list[Occurrence],
    week_start: date,
    goals: list[SoftGoal],
    frozen: Frozen | None = None,
    blocked: dict[str, Blocked] | None = None,
    deadline: float | None = None,
    last_week: LastWeek | None = None,
) -> str:
    """"fits", "does not fit", or "unknown" (out of time) for the hard
    parts of `goals` around the fixed events.

    With a `deadline` the check shares the solve's time limit, and also
    stops after a fixed amount of deterministic work, so a check that is
    cut short is cut short the same way on every run.
    """
    # The past only constrains the goals being tried.
    if frozen is not None:
        ids = {g.id for g in goals}
        frozen = Frozen([s for s in frozen.kept if s[0] in ids], frozen.minute)
    built = build_model(occurrences, week_start, goals, frozen, blocked, last_week)
    solver = make_solver(CHECK_SECONDS)
    if deadline is not None:
        solver.parameters.max_time_in_seconds = max(min(CHECK_SECONDS, deadline - clock.monotonic()), 0.1)
        solver.parameters.max_deterministic_time = CHECK_SECONDS
    status = solver.solve(built.model)
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return "fits"
    return "does not fit" if status == cp_model.INFEASIBLE else "unknown"


# --- Fitting as many sessions as possible (scenario 7) -----------------------

def fit_session_counts(
    occurrences: list[Occurrence],
    week_start: date,
    goals: list[SoftGoal],
    frozen: Frozen | None,
    blocked: dict[str, Blocked],
    deadline: float,
    last_week: LastWeek | None = None,
) -> tuple[list[SoftGoal], list[UnmetGoal], bool] | None:
    """Lower the counts of normal session goals until the week fits.

    The base is everything else that is hard: the fixed events, every other
    goal's hard part, and `must` session goals at their full count. If the
    base does not fit, lowering counts cannot help: returns None, and the
    week is explained as infeasible. Otherwise each normal session goal,
    most important first, keeps the most sessions that fit with the base and
    the goals already counted (a binary search), never fewer than it has
    already done. Returns the goals with their new counts, a report for each
    goal that lost sessions, and whether every check finished in time.
    """
    normal = [g for g in rank_goals(goals) if isinstance(g, SessionGoal) and not is_must(g)]
    base = [g for g in goals if g not in normal]
    if not normal or check_fit(occurrences, week_start, base, frozen, blocked, deadline,
                               last_week) != "fits":
        return None

    counted, reports, proven = [], [], True
    for goal in normal:
        def fits_with(count: int, goal=goal) -> bool:
            nonlocal proven
            result = check_fit(occurrences, week_start, [*base, *counted, *with_count(goal, count)],
                               frozen, blocked, deadline, last_week)
            proven &= result != "unknown"
            return result == "fits"

        done = len([s for s in frozen.kept if s[0] == goal.id]) if frozen else 0
        count = most_that_fit(done, goal.min_sessions_per_week, fits_with)
        if count is None:
            return None  # not even the sessions already done fit
        if count < goal.min_sessions_per_week:
            reports.append(count_report(goal, count, occurrences, week_start, [*base, *counted],
                                        blocked.get(goal.id, ())))
        counted += with_count(goal, count)
    order = {g.id: i for i, g in enumerate(goals)}
    return sorted([*base, *counted], key=lambda g: order[g.id]), reports, proven


def most_that_fit(low: int, high: int, fits_with) -> int | None:
    """The largest count in low..high that fits, assuming fewer sessions
    always fit if more do. None if even `low` does not fit."""
    if fits_with(high):
        return high
    if not fits_with(low):
        return None
    while high - low > 1:  # low fits, high does not
        middle = (low + high) // 2
        if fits_with(middle):
            low = middle
        else:
            high = middle
    return low


def with_count(goal: SessionGoal, count: int) -> list[SoftGoal]:
    """The goal with `count` sessions, or nothing for 0. model_copy skips
    validation, which would refuse a count of 0 or a lowered count."""
    if count == 0:
        return []
    return [goal.model_copy(update={"min_sessions_per_week": count})]


def count_report(
    goal: SessionGoal,
    count: int,
    occurrences: list[Occurrence],
    week_start: date,
    others: list[SoftGoal],
    blocked: Blocked,
) -> UnmetGoal:
    """The unmet report for a session goal that kept only `count` sessions:
    every hard rule taking time this week, largest first."""
    taken = time_taken(occurrences, week_start, others, blocked)
    return UnmetGoal(
        rule_id=goal.id,
        reason=count_reason(goal, goal.min_sessions_per_week, count, taken, blocked),
        conflicts_with=largest_first(taken),
        sessions_placed=count,
    )


def sleep_cut_by_others(
    snapshot: Snapshot,
    occurrences: list[Occurrence],
    week_start: date,
    goals: list[SoftGoal],
    frozen: Frozen | None,
    deadline: float,
    last_week: LastWeek | None = None,
) -> list[UnmetGoal]:
    """Report sleep that is short of its target because of other goals.

    Session counts are hard, so exercise can push sleep below its target
    (down to the minimum). That is reported, naming the session goals and
    any goal ranked above sleep. A shortfall the fixed events force anyway
    is not: the comparison is with the best sleep possible around the fixed
    events alone. Which goal should win is the user's call (asked later by
    the chat layer); until then the count wins.
    """
    sleep = next((g for g in goals if isinstance(g, SleepRule)), None)
    sessions = [g for g in goals if isinstance(g, SessionGoal)]
    if sleep is None or not sessions:
        return []
    short = sum(sleep.target_minutes - duration
                for p, start, duration in snapshot if p.rule_id == sleep.id and p.movable)
    if short == 0:
        return []
    without = least_sleep_shortfall(occurrences, week_start, sleep, goals, frozen, deadline,
                                    last_week)
    if without is None or without >= short:
        return []  # the fixed events force it (or the check ran out of time)
    ranked = rank_goals(goals)
    above = [g.id for g in ranked[:ranked.index(sleep)] if not isinstance(g, SessionGoal)]
    causes = [g.id for g in sessions] + above
    return [UnmetGoal(
        rule_id=sleep.id, reason=sleep_reason(sleep, short, without, causes),
        conflicts_with=tuple(causes),
    )]


def least_sleep_shortfall(
    occurrences: list[Occurrence],
    week_start: date,
    sleep: SleepRule,
    goals: list[SoftGoal],
    frozen: Frozen | None,
    deadline: float,
    last_week: LastWeek | None = None,
) -> int | None:
    """The smallest total shortfall (minutes) from the sleep target with no
    session goals, or None if the check runs out of time."""
    others = [g for g in goals if not isinstance(g, SessionGoal)]
    if frozen is not None:
        ids = {g.id for g in others}
        frozen = Frozen([s for s in frozen.kept if s[0] in ids], frozen.minute)
    built = build_model(occurrences, week_start, others, frozen, last_week=last_week)
    built.model.minimize(built.penalties[sleep.id])
    solver = make_solver(max(min(CHECK_SECONDS, deadline - clock.monotonic()), 0.1))
    solver.parameters.max_deterministic_time = CHECK_SECONDS
    if solver.solve(built.model) != cp_model.OPTIMAL:
        return None
    return int(solver.objective_value) * SLOT_MINUTES


def unkept_buffers(
    snapshot: Snapshot, goals: list[SoftGoal], week_start: date, fixed_ids: set[str]
) -> list[UnmetGoal]:
    """A report for each buffer the final schedule does not keep, including
    between two fixed events, which the solver could not change."""
    buffers = [g for g in goals if isinstance(g, Buffer)]
    if not buffers:
        return []
    items = [(p.rule_id, p.category, start, start + duration) for p, start, duration in snapshot]
    spans = schedule_spans(items, fixed_ids)
    reports = (buffer_report(b, spans, week_start, WEEK_MINUTES) for b in buffers)
    return [r for r in reports if r is not None]


def alone_reason(goal: SoftGoal) -> str:
    if isinstance(goal, SessionGoal):
        return (
            f"{goal.min_sessions_per_week} sessions of {goal.session_minutes} "
            "minutes do not fit around the fixed events this week"
        )
    if isinstance(goal, SleepRule):
        hours = (goal.target_minutes if is_must(goal) else goal.min_minutes) / 60
        return f"there is no room for {hours:g} hours of sleep every day around the fixed events"
    if isinstance(goal, Buffer):
        return f"the {goal.minutes}-minute buffer cannot be kept around the fixed events"
    return "sleep cannot start at the same time every day around the fixed events"


# --- Reading the schedule ---------------------------------------------------

def read_events(snapshot: Snapshot, week_start: date) -> list[ScheduledEvent]:
    """Calendar events for everything that overlaps the week, sorted.
    Next Monday's fixed events are context only and left out."""
    week_begin = datetime.combine(week_start, datetime.min.time())
    week_end = week_begin + timedelta(days=DAYS_PER_WEEK)
    events = []
    for p, start_min, duration in snapshot:
        start = from_minutes(start_min, week_start)
        end = start + timedelta(minutes=duration)
        if end <= week_begin:
            continue  # e.g. the wrapped copy of a sleep that ended by Sunday midnight
        if start >= week_end:
            continue  # next week's event, kept only as context
        events.append(ScheduledEvent(
            rule_id=p.rule_id, title=p.title, category=p.category, start=start, end=end,
            override_id=p.override_id,
        ))
    return sorted(events, key=lambda e: (e.start, e.rule_id))
