"""Where one planning week meets the next.

Each week is solved on its own, so the join between two weeks needs care:
an event can run across Sunday midnight, and sleep and exercise spacing
continue from one week into the next. This module is plain Python with no
solver. It turns last week's schedule into what this week's solve needs
(the events it carries in, and a `LastWeek`), and checks that two weekly
schedules join up: for tests, and later for storage to check the weeks it
keeps.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from itertools import combinations
from typing import Literal

from app.goals import MAX_SLEEP_GAP_SLOTS, MIN_SLEEP_GAP_SLOTS, WEEK_MINUTES, LastWeek
from app.recurrence import DAYS_PER_WEEK, Occurrence, to_minutes
from app.schema import (
    SLOT_MINUTES,
    Rule,
    ScheduledEvent,
    ScheduleResult,
    SessionGoal,
    SleepRule,
    SoftGoal,
)

MIN_SLEEP_GAP = timedelta(minutes=MIN_SLEEP_GAP_SLOTS * SLOT_MINUTES)
MAX_SLEEP_GAP = timedelta(minutes=MAX_SLEEP_GAP_SLOTS * SLOT_MINUTES)

# An event is the same event in both weeks if these match.
EventKey = tuple[str, datetime, datetime]


# --- Starting a week from last week -----------------------------------------------

def check_last_week(last_week: ScheduleResult | None, week_start: date) -> None:
    """`last_week` must be the schedule of the week right before."""
    if last_week is not None and last_week.week_start != week_start - timedelta(days=DAYS_PER_WEEK):
        raise ValueError(
            f"last_week is the schedule for the week of {last_week.week_start}, "
            f"not the week before {week_start}"
        )


def carried_in(
    last_week: ScheduleResult, week_start: date, goal_ids: set[str]
) -> list[Occurrence]:
    """Last week's sleeps and sessions that run past Sunday midnight, as
    fixed occurrences of this week. Only goals still in the rules count.
    Fixed events are not carried in: they come from the rules, so a
    Sunday-night shift is already expanded onto Monday."""
    begin = datetime.combine(week_start, time.min)
    return [
        Occurrence(e.rule_id, e.title, e.category, e.start, e.end, e.override_id)
        for e in last_week.events
        if e.end > begin and e.rule_id in goal_ids
    ]


def last_week_ends(
    last_week: ScheduleResult, week_start: date, goals: Sequence[SoftGoal]
) -> LastWeek:
    """Last week's sleep starts and each session goal's last session, in
    minutes from this week's start. Only events that start inside last week
    count (not the sleep it carried in from the week before)."""
    begin = datetime.combine(last_week.week_start, time.min)
    in_week = [e for e in last_week.events if e.start >= begin]
    sleep_ids = {g.id for g in goals if isinstance(g, SleepRule)}
    sleep_starts = tuple(to_minutes(e.start, week_start) for e in in_week if e.rule_id in sleep_ids)
    last_sessions = {}
    for goal in (g for g in goals if isinstance(g, SessionGoal)):
        starts = [e.start for e in in_week if e.rule_id == goal.id]
        if starts:
            last_sessions[goal.id] = to_minutes(max(starts), week_start)
    return LastWeek(sleep_starts, last_sessions)


# --- Checking two weeks ---------------------------------------------------------

@dataclass(frozen=True)
class JoinProblem:
    """One way two consecutive weeks do not fit together.

    - overlap: two events overlap
    - carry_over: an event running across Sunday midnight is not the same
      in both weeks
    - sleep_gap: two consecutive sleeps start less than 12 or more than 36
      hours apart (the solver's own limits)
    - exercise_gap: the gap from the first week's last session to the
      second week's first is under half or over twice the ideal gap
    """

    kind: Literal["overlap", "carry_over", "sleep_gap", "exercise_gap"]
    rule_ids: tuple[str, ...]
    at: datetime
    detail: str


def check_consecutive_weeks(
    first: ScheduleResult, second: ScheduleResult, rules: Sequence[Rule]
) -> list[JoinProblem]:
    """Everything that goes wrong where week `first` meets week `second`
    (empty if they join up). `rules` tells sleep and session goals apart
    from fixed events of the same category."""
    if first.week_start is None or second.week_start != first.week_start + timedelta(days=DAYS_PER_WEEK):
        raise ValueError("the second schedule must be for the week right after the first")
    boundary = datetime.combine(second.week_start, time.min)
    events = joined_events(first, second)
    problems = carry_over_problems(first, second, boundary)
    problems += overlap_problems(events)
    for rule in rules:
        if isinstance(rule, SleepRule):
            problems += sleep_gap_problems(events, rule.id)
        elif isinstance(rule, SessionGoal):
            problems += exercise_gap_problems(first, second, boundary, rule.id)
    return problems


def key(event: ScheduledEvent) -> EventKey:
    return (event.rule_id, event.start, event.end)


def joined_events(first: ScheduleResult, second: ScheduleResult) -> list[ScheduledEvent]:
    """Both weeks' events in time order, an event shown in both only once."""
    unique = {key(e): e for e in (*first.events, *second.events)}
    return sorted(unique.values(), key=lambda e: (e.start, e.rule_id))


def carry_over_problems(
    first: ScheduleResult, second: ScheduleResult, boundary: datetime
) -> list[JoinProblem]:
    """Events running across the boundary must appear the same in both weeks.

    The first week shows them because they start in it; the second because
    they still occupy its Monday morning.
    """
    crossing = {key(e): e for e in first.events if e.end > boundary}
    carried = {key(e): e for e in second.events if e.start < boundary}
    problems = []
    for k in sorted(crossing.keys() - carried.keys(), key=lambda k: k[1]):
        problems.append(JoinProblem("carry_over", (k[0],), k[1],
                                    f"'{k[0]}' runs into the next week, which does not show it"))
    for k in sorted(carried.keys() - crossing.keys(), key=lambda k: k[1]):
        problems.append(JoinProblem("carry_over", (k[0],), k[1],
                                    f"'{k[0]}' is shown carried in, but the week before does not have it"))
    return problems


def overlap_problems(events: list[ScheduledEvent]) -> list[JoinProblem]:
    problems = []
    for a, b in combinations(events, 2):
        start, end = max(a.start, b.start), min(a.end, b.end)
        if start < end:
            problems.append(JoinProblem(
                "overlap", (a.rule_id, b.rule_id), start,
                f"'{a.rule_id}' and '{b.rule_id}' overlap from {start:%a %Y-%m-%d %H:%M} "
                f"to {end:%a %H:%M}",
            ))
    return problems


def sleep_gap_problems(events: list[ScheduledEvent], sleep_id: str) -> list[JoinProblem]:
    starts = [e.start for e in events if e.rule_id == sleep_id]
    problems = []
    for earlier, later in zip(starts, starts[1:]):
        if not MIN_SLEEP_GAP <= later - earlier <= MAX_SLEEP_GAP:
            problems.append(JoinProblem(
                "sleep_gap", (sleep_id,), later,
                f"sleep starts {hours(later - earlier)} after the one before "
                f"(allowed: {hours(MIN_SLEEP_GAP)} to {hours(MAX_SLEEP_GAP)})",
            ))
    return problems


def exercise_gap_problems(
    first: ScheduleResult, second: ScheduleResult, boundary: datetime, goal_id: str
) -> list[JoinProblem]:
    """Only the gap across the boundary: inside a week, spacing is the
    solver's soft goal. The ideal gap is one week divided by the second
    week's sessions.

    The gap is a problem when it is under half or over twice the ideal, and
    also shorter (or longer) than every gap inside the two weeks: when the
    sessions barely fit, they are packed back to back inside the weeks too,
    and a boundary just as packed is not where the weeks fail to join.
    A goal paused in either week is skipped, since a pause makes a long gap
    on purpose."""
    if any(p.rule_id == goal_id for p in (*first.paused, *second.paused)):
        return []
    before = sorted(e.start for e in first.events if e.rule_id == goal_id)
    after = sorted(e.start for e in second.events if e.rule_id == goal_id and e.start >= boundary)
    if not before or not after:
        return []
    ideal = timedelta(minutes=WEEK_MINUTES / len(after))
    gap = after[0] - before[-1]
    inside = [b - a for week in (before, after) for a, b in zip(week, week[1:])]
    too_short = gap < ideal / 2 and all(gap < g for g in inside)
    too_long = gap > ideal * 2 and all(gap > g for g in inside)
    if not (too_short or too_long):
        return []
    return [JoinProblem(
        "exercise_gap", (goal_id,), min(after),
        f"'{goal_id}' has {hours(gap)} between the weeks' sessions; the ideal is {hours(ideal)}",
    )]


def hours(span: timedelta) -> str:
    return f"{span.total_seconds() / 3600:g} h"
