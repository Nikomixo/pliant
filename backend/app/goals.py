"""CP-SAT model pieces for soft goals: exercise sessions and sleep.

Each add_* function puts one goal's events into the model and returns a
penalty: an expression that is 0 when the soft part of the goal is fully
met and grows the further the schedule is from it. solver.py decides in
which order the penalties are minimized (see priority.py).

All movable times are in 15-minute slots from Monday 00:00. Intervals are
built in minutes so they share one no-overlap constraint with fixed events.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from ortools.sat.python import cp_model

from app.core.recurrence import DAYS_PER_WEEK, MINUTES_PER_DAY
from app.core.schema import (
    SLOT_MINUTES,
    EventCategory,
    SessionGoal,
    SleepRhythmRule,
    SleepRule,
)

WEEK_MINUTES = DAYS_PER_WEEK * MINUTES_PER_DAY
WEEK_SLOTS = WEEK_MINUTES // SLOT_MINUTES
DAY_SLOTS = MINUTES_PER_DAY // SLOT_MINUTES

SLEEPS_PER_WEEK = 7
# Consecutive main sleeps start 12 to 36 hours apart: roughly one a day, with
# room to move a sleep when something forces it.
MIN_SLEEP_GAP_SLOTS = 12 * 60 // SLOT_MINUTES
MAX_SLEEP_GAP_SLOTS = 36 * 60 // SLOT_MINUTES


@dataclass(frozen=True)
class Placement:
    """An event in the model, waiting for the solver to fix it.

    Both values are in minutes; start counts from Monday 00:00 of the week.
    """

    rule_id: str
    title: str
    category: EventCategory
    start_minutes: cp_model.LinearExprT
    duration_minutes: cp_model.LinearExprT
    # True for events the solver chooses (sleeps, sessions), which cost a
    # move when they leave their previous slot. False for fixed events and
    # for the wrapped copy of the last sleep (it moves with the original).
    movable: bool = False
    override_id: str | None = None  # for fixed events set by an override


@dataclass
class GoalParts:
    placements: list[Placement]
    intervals: list[cp_model.IntervalVar]
    penalty: cp_model.LinearExprT  # 0 when the soft part is fully met

    @property
    def must_part(self) -> cp_model.LinearExprT:
        """What `must` forces to 0: the whole penalty, unless a goal says
        otherwise."""
        return self.penalty


@dataclass
class RhythmParts(GoalParts):
    # This week's deviations only, without last week's bedtimes: a `must`
    # rhythm holds this week to one bedtime, whatever last week did.
    this_week: cp_model.LinearExprT = 0

    @property
    def must_part(self) -> cp_model.LinearExprT:
        return self.this_week


@dataclass(frozen=True)
class LastWeek:
    """How the real week before ended, in minutes from this week's Monday
    00:00 (so negative). Given, it replaces the loop assumption at the start
    of the week (see boundary.py); without it each week is a loop.
    """

    sleep_starts: tuple[int, ...] = ()  # each of last week's sleeps
    last_sessions: Mapping[str, int] = field(default_factory=dict)  # goal id -> last session start


@dataclass
class SleepParts(GoalParts):
    slots: list[cp_model.IntVar]  # start slot of each sleep, for the rhythm
    lengths: list[cp_model.IntVar]  # length of each sleep in slots


# --- Exercise sessions -----------------------------------------------------

# Slot ranges [start, end) in which a goal's sessions may not start, such as
# the days the goal is paused. Sorted and non-overlapping.
Blocked = Sequence[tuple[int, int]]


def add_session_goal(
    model: cp_model.CpModel, goal: SessionGoal, blocked: Blocked = (),
    last_start: int | None = None,
) -> GoalParts:
    """Movable sessions for one goal, and their spacing penalty.

    No session starts inside a `blocked` range (a session that starts just
    before one may run into it, the way an overnight shift belongs to the
    day it starts). `last_start` is last week's last session (minutes,
    negative), if known: the gap from it to the first session counts too.
    """
    count = goal.min_sessions_per_week
    size_slots = goal.session_minutes // SLOT_MINUTES

    # Each session starts on a 15-minute slot, outside the blocked ranges,
    # and must end inside the week.
    allowed = allowed_starts(WEEK_SLOTS - size_slots, blocked)
    slots = [
        model.new_int_var_from_domain(allowed, f"slot_{goal.id}_{i}")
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
        placements.append(
            Placement(goal.id, goal.title, goal.category, start, goal.session_minutes, movable=True)
        )

    last_slot = None if last_start is None else last_start // SLOT_MINUTES
    return GoalParts(placements, intervals,
                     spacing_penalty(model, slots, goal.id, blocked, last_slot))


def allowed_starts(last_slot: int, blocked: Blocked) -> cp_model.Domain:
    """Slots 0..last_slot, minus the blocked ranges."""
    bounds, start = [], 0
    for b_start, b_end in blocked:
        if b_start > start:
            bounds.append([start, min(b_start - 1, last_slot)])
        start = max(start, b_end)
    bounds.append([start, last_slot])
    return cp_model.Domain.from_intervals([b for b in bounds if b[0] <= b[1]])


def spacing_penalty(
    model: cp_model.CpModel, slots: list[cp_model.IntVar], name: str, blocked: Blocked = (),
    last_slot: int | None = None,
) -> cp_model.LinearExprT:
    """How unevenly the sessions are spread over the week (0 = perfectly even).

    Gaps are measured start to start, and the week is treated as a loop: the
    last gap runs from the last session to the first session of next week.
    The gaps always add up to one week, so the ideal gap is week / count.

    Penalty = sum over gaps of (count * gap - week)^2. That is
    count^2 * (gap - ideal)^2, scaled by count so it stays an integer.
    Squaring means one very long gap costs more than several slightly-off ones.
    See spacing_score below for the same formula on plain numbers.

    With blocked (paused) ranges, the week is measured as if they were cut
    out: each start is moved back by the blocked time before it, and the
    week is that much shorter. Gaps across a pause then count only the free
    time, so sessions spread over the free days instead of being pushed to
    their edges.

    With `last_slot` (last week's last session, a negative slot), the gap
    from it to the first session is one more gap with the same ideal. The
    loop gap stays too: it is the best guess of how next week starts.
    """
    count = len(slots)
    week = WEEK_SLOTS - sum(end - start for start, end in blocked)
    if blocked:
        slots = [_free_time_before(model, slot, blocked, f"{name}_{i}") for i, slot in enumerate(slots)]
    gaps = [later - earlier for earlier, later in zip(slots, slots[1:])]
    gaps.append(slots[0] + week - slots[-1])  # wrap around to next week

    squares = [_squared_deviation(model, gap, count, week, 1, f"{name}_{i}")
               for i, gap in enumerate(gaps)]
    if last_slot is not None:
        # Up to two weeks long: last week's start can be up to a week back.
        squares.append(_squared_deviation(model, slots[0] - last_slot, count, week, 2,
                                          f"{name}_last_week"))
    return sum(squares)


def _squared_deviation(model, gap, count, week, max_weeks, name) -> cp_model.IntVar:
    """(count * gap - week)^2 for a gap of at most `max_weeks` weeks."""
    deviation = model.new_int_var(-WEEK_SLOTS, max_weeks * count * WEEK_SLOTS, f"dev_{name}")
    model.add(deviation == count * gap - week)
    square = model.new_int_var(0, (max_weeks * count * WEEK_SLOTS) ** 2, f"sq_{name}")
    model.add_multiplication_equality(square, [deviation, deviation])
    return square


def _free_time_before(
    model: cp_model.CpModel, slot: cp_model.IntVar, blocked: Blocked, name: str
) -> cp_model.LinearExprT:
    """The slot with the blocked time before it taken out.

    A session never starts inside a blocked range, so for each range it is
    either before the range starts or after it ends; `after` says which.
    """
    shift = []
    for j, (start, end) in enumerate(blocked):
        after = model.new_bool_var(f"after_{name}_{j}")
        model.add(slot >= end).only_enforce_if(after)
        model.add(slot < start).only_enforce_if(~after)
        shift.append((end - start) * after)
    return slot - sum(shift)


def spacing_score(
    start_minutes: Sequence[int], blocked: Blocked = (), last_start: int | None = None
) -> int:
    """The spacing penalty for sessions at these starts (minutes from the
    week start, on the 15-minute grid), with last week's last session at
    `last_start` if given. Same formula as spacing_penalty."""
    def free(slot):
        return slot - sum(end - start for start, end in blocked if slot >= end)

    slots = sorted(free(m // SLOT_MINUTES) for m in start_minutes)
    week = WEEK_SLOTS - sum(end - start for start, end in blocked)
    count = len(slots)
    gaps = [b - a for a, b in zip(slots, slots[1:])] + [slots[0] + week - slots[-1]]
    if last_start is not None:
        gaps.append(slots[0] - last_start // SLOT_MINUTES)
    return sum((count * gap - week) ** 2 for gap in gaps)


# --- Sleep -----------------------------------------------------------------

def add_sleep(
    model: cp_model.CpModel, rule: SleepRule, last_week: LastWeek | None = None
) -> SleepParts:
    """Seven main sleeps, each between the minimum and the target length.

    The minimum is hard (it is the variable's lower bound). The penalty is
    the total time short of the target, in slots, so minimizing it gets every
    sleep as close to the target as the fixed events allow.

    Without `last_week`, the week is a loop (see below). With it, the first
    sleep follows last week's real last sleep instead, and whatever of last
    week runs into this Monday is a fixed event (the solver adds those).
    """
    min_len = rule.min_minutes // SLOT_MINUTES
    target_len = rule.target_minutes // SLOT_MINUTES
    slots = [
        model.new_int_var(0, WEEK_SLOTS - 1, f"sleep_start_{i}") for i in range(SLEEPS_PER_WEEK)
    ]
    lengths = [
        model.new_int_var(min_len, target_len, f"sleep_len_{i}") for i in range(SLEEPS_PER_WEEK)
    ]

    # Roughly one sleep a day: each sleep starts 12-36 hours after the last.
    # The week is a loop, so the last sleep and next week's first count too.
    gaps = [later - earlier for earlier, later in zip(slots, slots[1:])]
    gaps.append(slots[0] + WEEK_SLOTS - slots[-1])
    for gap in gaps:
        model.add(gap >= MIN_SLEEP_GAP_SLOTS)
        model.add(gap <= MAX_SLEEP_GAP_SLOTS)

    if last_week is not None and last_week.sleep_starts:
        # The gap from last week's real last sleep to this week's first.
        gap = slots[0] - max(last_week.sleep_starts) // SLOT_MINUTES
        model.add(gap >= MIN_SLEEP_GAP_SLOTS)
        model.add(gap <= MAX_SLEEP_GAP_SLOTS)

    placements, intervals = [], []
    for i, (slot, length) in enumerate(zip(slots, lengths)):
        placements.append(_sleep_placement(rule, slot, length, movable=True))
        intervals.append(_sleep_interval(model, slot, length, f"sleep_{i}"))

    shortfall = sum(target_len - length for length in lengths)
    if last_week is not None:
        return SleepParts(placements, intervals, shortfall, slots, lengths)

    # Only the last sleep can run past Sunday midnight. Because the week is a
    # loop, that overflow is also this Monday's early morning: add a copy of
    # the last sleep shifted back one week so nothing is scheduled there. The
    # 12-hour minimum gap keeps the copy clear of the first sleep.
    wrapped = slots[-1] - WEEK_SLOTS
    placements.append(_sleep_placement(rule, wrapped, lengths[-1]))
    intervals.append(_sleep_interval(model, wrapped, lengths[-1], "sleep_wrapped"))
    return SleepParts(placements, intervals, shortfall, slots, lengths)


def _sleep_placement(rule, slot, length, movable=False) -> Placement:
    return Placement(
        rule.id, rule.title, EventCategory.SLEEP, slot * SLOT_MINUTES, length * SLOT_MINUTES,
        movable,
    )


def _sleep_interval(model, slot, length, name) -> cp_model.IntervalVar:
    # CP-SAT needs the end to depend on a single variable, so the end gets
    # its own variable tied to start + length.
    end_slot = model.new_int_var(-WEEK_SLOTS, 2 * WEEK_SLOTS, f"{name}_end")
    model.add(end_slot == slot + length)
    return model.new_interval_var(
        slot * SLOT_MINUTES,
        length * SLOT_MINUTES,
        end_slot * SLOT_MINUTES,
        name,
    )


def add_sleep_rhythm(
    model: cp_model.CpModel, rule: SleepRhythmRule, sleep: SleepParts,
    last_week: LastWeek | None = None,
) -> RhythmParts:
    """Keep every sleep starting at the same time of day, days off included.

    The solver picks a usual bedtime. Each sleep pays for how far its start
    is from it, measured around the clock (23:00 and 01:00 are 2 hours
    apart, not 22). Each sleep pays on its own, so when something forces one
    sleep to move, the cheapest fix is to move only that sleep.

    Last week's bedtimes, if given, pay the same way. They cannot move, so
    they pull the usual bedtime toward last week's, and it only changes when
    this week forces it.
    """
    usual = model.new_int_var(0, DAY_SLOTS - 1, f"{rule.id}_usual_bedtime")
    this_week = []
    for i, slot in enumerate(sleep.slots):
        time_of_day = model.new_int_var(0, DAY_SLOTS - 1, f"{rule.id}_tod_{i}")
        model.add_modulo_equality(time_of_day, slot, DAY_SLOTS)
        this_week.append(_bedtime_deviation(model, time_of_day, usual, f"{rule.id}_{i}"))
    past = [
        # Python's % is never negative, so a negative start still gives its time of day.
        _bedtime_deviation(model, (start // SLOT_MINUTES) % DAY_SLOTS, usual, f"{rule.id}_last_{i}")
        for i, start in enumerate(last_week.sleep_starts if last_week else ())
    ]
    return RhythmParts([], [], sum(this_week) + sum(past), this_week=sum(this_week))


def _bedtime_deviation(model, time_of_day, usual, name) -> cp_model.IntVar:
    """How far a bedtime is from the usual one, around the clock."""
    distance = model.new_int_var(0, DAY_SLOTS - 1, f"dist_{name}")
    model.add_abs_equality(distance, time_of_day - usual)
    # Around the clock: going the other way round may be shorter.
    deviation = model.new_int_var(0, DAY_SLOTS // 2, f"dev_{name}")
    model.add_min_equality(deviation, [distance, DAY_SLOTS - distance])
    return deviation


# --- Moves since the previous schedule --------------------------------------

# (rule id, start minutes, duration minutes) of an event in the previous schedule
PreviousSlot = tuple[str, int, int]


def count_moves(
    model: cp_model.CpModel, placements: list[Placement], previous: list[PreviousSlot]
) -> cp_model.LinearExprT:
    """How many movable events are not exactly where they were before.

    An event stays put if its start and length equal those of any previous
    event of the same rule. Matching is against the old slots, not by order,
    so a session moving from Tuesday to Friday is one move, not several
    sessions trading places. Two events of a rule can never both match one
    old slot, because they would overlap.

    Only "matched => same start and length" is enforced. `kept` could still
    be 0 for an event that did stay; minimizing moves always sets it to 1.
    Events of rules with no previous events (new rules) cannot stay put, so
    they add a constant and are left out.
    """
    old_slots: dict[str, set[tuple[int, int]]] = defaultdict(set)
    for rule_id, start, duration in previous:
        old_slots[rule_id].add((start, duration))

    moved = []
    for i, p in enumerate(placements):
        if not p.movable or not old_slots[p.rule_id]:
            continue
        matches = []
        for j, (start, duration) in enumerate(sorted(old_slots[p.rule_id])):
            match = model.new_bool_var(f"same_{p.rule_id}_{i}_{j}")
            model.add(p.start_minutes == start).only_enforce_if(match)
            model.add(p.duration_minutes == duration).only_enforce_if(match)
            matches.append(match)
        kept = model.new_bool_var(f"kept_{p.rule_id}_{i}")
        model.add(kept <= sum(matches))
        moved.append(1 - kept)
    return sum(moved)


@dataclass
class Frozen:
    """What may not change because it is already in the past.

    `kept`: previous sleeps and sessions that started before `minute`
    (minutes from the week start). They stay exactly as they were.
    """

    kept: list[PreviousSlot]
    minute: int


def add_frozen(model: cp_model.CpModel, placements: list[Placement], frozen: Frozen) -> None:
    """Keep what already started, and place nothing new in the past.

    Each kept slot must be taken by exactly one event of its rule, with the
    same start and length. Every event that does not take a kept slot must
    start at or after the frozen minute. An event in progress at that
    minute is a kept slot, so it is neither moved nor cut short.
    """
    movable = [(i, p) for i, p in enumerate(placements) if p.movable]
    takes_kept_slot: dict[int, list[cp_model.IntVar]] = defaultdict(list)

    for j, (rule_id, start, duration) in enumerate(frozen.kept):
        takers = []
        for i, p in movable:
            if p.rule_id != rule_id:
                continue
            taker = model.new_bool_var(f"frozen_{j}_{i}")
            model.add(p.start_minutes == start).only_enforce_if(taker)
            model.add(p.duration_minutes == duration).only_enforce_if(taker)
            takers.append(taker)
            takes_kept_slot[i].append(taker)
        model.add_exactly_one(takers)

    for i, p in movable:
        if not takes_kept_slot[i]:
            model.add(p.start_minutes >= frozen.minute)
            continue
        # An event can take at most one kept slot: two kept slots of the same
        # rule never start at the same time.
        is_kept = model.new_bool_var(f"is_kept_{i}")
        model.add(is_kept == sum(takes_kept_slot[i]))
        model.add(p.start_minutes >= frozen.minute).only_enforce_if(~is_kept)
