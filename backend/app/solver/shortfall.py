"""Explaining a goal that only partly fits (scenario 7): which rules take the
time, and the reason text.

Plain Python with no solver: the solver decides how many sessions fit
(solver.fit_session_counts); this module only accounts for the time and
words the report. Hours are approximate on purpose ("about"): sleep can
move, so only its minimum is counted.
"""

from collections import defaultdict
from collections.abc import Sequence
from datetime import date

from app.solver.goals import WEEK_MINUTES, Blocked
from app.solver.priority import is_must
from app.core.recurrence import MINUTES_PER_DAY, Occurrence, owner_rule_id, to_minutes
from app.core.schema import SLOT_MINUTES, SessionGoal, SleepRule, SoftGoal

MINUTES_PER_HOUR = 60


def time_taken(
    occurrences: Sequence[Occurrence],
    week_start: date,
    others: Sequence[SoftGoal],
    blocked: Blocked = (),
) -> dict[str, int]:
    """Minutes each rule holds this week that a session cannot use.

    Only time outside the `blocked` (paused) slots counts, since the
    sessions cannot use those anyway. Fixed events count their time inside
    the week, a commute under its shift. Sleep counts its daily minimum (its
    target if `must`, see `sleep_minutes`) for each day not paused. Other
    session goals count the sessions they keep.
    """
    paused = [(start * SLOT_MINUTES, end * SLOT_MINUTES) for start, end in blocked]
    open_days = (WEEK_MINUTES - sum(end - start for start, end in paused)) / MINUTES_PER_DAY
    taken: dict[str, int] = defaultdict(int)
    for occ in occurrences:
        start = max(to_minutes(occ.start, week_start), 0)
        end = min(to_minutes(occ.end, week_start), WEEK_MINUTES)
        if end > start:
            hidden = sum(max(0, min(end, p_end) - max(start, p_start)) for p_start, p_end in paused)
            taken[owner_rule_id(occ.rule_id)] += end - start - hidden
    for goal in others:
        if isinstance(goal, SleepRule):
            taken[goal.id] += round(open_days * sleep_minutes(goal))
        elif isinstance(goal, SessionGoal):
            taken[goal.id] += goal.min_sessions_per_week * goal.session_minutes
    return {rule_id: minutes for rule_id, minutes in taken.items() if minutes > 0}


def sleep_minutes(goal: SleepRule) -> int:
    """The sleep a day that is a hard rule: the target if `must`, else the
    minimum."""
    return goal.target_minutes if is_must(goal) else goal.min_minutes


def largest_first(taken: dict[str, int]) -> tuple[str, ...]:
    return tuple(sorted(taken, key=lambda rule_id: (-taken[rule_id], rule_id)))


def count_reason(
    goal: SessionGoal, wanted: int, placed: int, taken: dict[str, int], blocked: Blocked
) -> str:
    """Why only `placed` of `wanted` sessions fit.

    Tells apart too little free time from free time in pieces shorter than
    a session. Paused (blocked) time is left out of the free time.
    """
    paused = sum(end - start for start, end in blocked) * SLOT_MINUTES
    free = WEEK_MINUTES - paused - sum(taken.values())
    needed = wanted * goal.session_minutes
    if needed > free:
        why = f"they need {hours(needed)} h and about {hours(max(free, 0))} h are free"
    else:
        why = (
            f"about {hours(free)} h are free, but in gaps shorter than "
            f"a {goal.session_minutes}-minute session"
        )
    uses = ", ".join(f"{rule_id} ({hours(taken[rule_id])} h)" for rule_id in largest_first(taken))
    return f"only {placed} of {wanted} sessions fit: {why}; the time goes to {uses}"


def sleep_reason(goal: SleepRule, short: int, without: int, causes: Sequence[str]) -> str:
    """Why sleep is `short` minutes under its target over the week, when it
    would be only `without` minutes short without the `causes`."""
    names = ", ".join(causes)
    return (
        f"sleep is {hours(short)} h short of the {hours(goal.target_minutes)}-hour target "
        f"over the week because {names} takes the time; without it, "
        f"{hours(without)} h short. Say which matters more to change this."
    )


def hours(minutes: int) -> str:
    return f"{round(minutes / MINUTES_PER_HOUR, 1):g}"
