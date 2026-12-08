"""Pausing rules for a date range: which rules may be paused, checking
pauses, and what a pause does to one week.

Plain Python with no solver. The solver, the recurrence expansion and the
change list all ask this module which days are paused, so the date logic
lives in one place (a later general Modify rule can reuse it; see
docs/milestone-6-plan.md).
"""

import math
from collections.abc import Sequence
from datetime import date, timedelta

from app.core.config import DEFAULT_PAUSABILITY
from app.core.recurrence import DAYS_PER_WEEK, occurs_on
from app.core.schema import (
    EventCategory,
    FixedEvent,
    Override,
    Pausability,
    Pause,
    PausedRule,
    Rule,
    SessionGoal,
)


def effective_pausability(rule: Rule) -> Pausability:
    """The rule's own pausability, or its category's default.

    A rule can make itself stricter or looser than its category, except
    that a `never` category stays never. Sleep and rhythm rules are never.
    Pauses and overrides cannot be paused (they are changes themselves).
    """
    if not isinstance(rule, FixedEvent | SessionGoal):
        return Pausability.NEVER
    default = DEFAULT_PAUSABILITY[rule.category]
    if default == Pausability.NEVER:
        return Pausability.NEVER
    return rule.pausable or default


def check_pauses(rules: Sequence[Rule]) -> None:
    """Raise if a pause cannot apply: one of its rules is missing, may never
    be paused, or is protected and the pause is not acknowledged. Also raise
    if an override changes an occurrence on a day its rule is paused.

    The storage and chat layer call this before saving a pause, so the user
    is asked again instead of a rule being paused that should not be.
    """
    by_id = {r.id: r for r in rules}
    pauses = [r for r in rules if isinstance(r, Pause)]
    for pause in pauses:
        for rule_id in sorted(pause.rule_ids):
            _check_pausable(pause, by_id.get(rule_id), rule_id)
    for o in (r for r in rules if isinstance(r, Override)):
        pause = pause_covering(pauses, o.rule_id, o.date)
        if pause is not None:
            raise ValueError(
                f"override '{o.id}': '{o.rule_id}' is paused on {o.date} by '{pause.id}'"
            )


def _check_pausable(pause: Pause, rule: Rule | None, rule_id: str) -> None:
    if rule is None:
        raise ValueError(f"pause '{pause.id}': there is no rule '{rule_id}'")
    pausability = effective_pausability(rule)
    if pausability == Pausability.NEVER:
        raise ValueError(f"pause '{pause.id}': '{rule_id}' can never be paused")
    if pausability == Pausability.PROTECTED and not pause.acknowledged:
        raise ValueError(
            f"pause '{pause.id}': '{rule_id}' is protected; "
            "the user must confirm pausing it (acknowledged)"
        )


def pause_covering(pauses: Sequence[Pause], rule_id: str, day: date) -> Pause | None:
    """The pause (first by id) that pauses `rule_id` on `day`, if any."""
    for pause in sorted(pauses, key=lambda p: p.id):
        if rule_id in pause.rule_ids and pause.covers(day):
            return pause
    return None


def week_days(week_start: date) -> list[date]:
    return [week_start + timedelta(days=i) for i in range(DAYS_PER_WEEK)]


def paused_days(pauses: Sequence[Pause], rule_id: str, week_start: date) -> list[date]:
    """The days of this week on which `rule_id` is paused, in order."""
    return [d for d in week_days(week_start) if pause_covering(pauses, rule_id, d)]


def scaled_count(count: int, days_paused: int) -> int:
    """Sessions needed in a week with some days paused.

    The count scales with the days left, rounded up because the goal is "at
    least" that many: 4 sessions with 3 days paused gives ceil(4 * 4/7) = 3.
    """
    days_left = DAYS_PER_WEEK - days_paused
    return math.ceil(count * days_left / DAYS_PER_WEEK)


def cancels_for_good(event: FixedEvent, pause: Pause) -> bool:
    """True if every date the event can happen on is inside the pause, so
    it never comes back (a one-off appointment, or a rule that ends during
    the pause). An open-ended rule always comes back."""
    recurrence = event.recurrence
    if recurrence.anchor is None or recurrence.until is None:
        return False
    day = recurrence.anchor
    while day <= recurrence.until:
        if occurs_on(recurrence, day) and not pause.covers(day):
            return False
        day += timedelta(days=1)
    return True


def paused_reports(
    rules: Sequence[Rule], week_start: date, session_counts: dict[str, int]
) -> list[PausedRule]:
    """One report for each pause and rule that affects this week.

    `session_counts` is the count each paused session goal gets this week.
    """
    by_id = {r.id: r for r in rules}
    days = week_days(week_start)
    reports = []
    for pause in sorted((r for r in rules if isinstance(r, Pause)), key=lambda p: p.id):
        in_week = [d for d in days if pause.covers(d)]
        if not in_week:
            continue
        for rule_id in sorted(pause.rule_ids):
            reports.append(_report(pause, by_id[rule_id], in_week, session_counts))
    return reports


def _report(
    pause: Pause, rule: FixedEvent | SessionGoal, in_week: list[date], session_counts: dict[str, int]
) -> PausedRule:
    sessions = warning = None
    if isinstance(rule, SessionGoal):
        sessions = session_counts.get(rule.id, rule.min_sessions_per_week)
    elif cancels_for_good(rule, pause):
        what = "appointment" if rule.category == EventCategory.APPOINTMENT else "event"
        warning = (
            f"every date of '{rule.id}' falls in pause '{pause.id}', so this {what} "
            "is cancelled, not postponed: it will not come back afterward"
        )
    return PausedRule(
        pause_id=pause.id, rule_id=rule.id, first_day=in_week[0], last_day=in_week[-1],
        sessions=sessions, warning=warning,
    )
