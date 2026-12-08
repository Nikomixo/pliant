"""User-supplied buffers between events (milestone 9).

A Buffer says: after an event matching `first` ends, no event matching
`then` starts within `minutes`. This module

- turns events into spans, the events as a buffer sees them: a work shift
  and its commute blocks are one span, from the start of the trip to work to
  the end of the trip home
- adds a buffer's pair constraints and penalty to the CP-SAT model
- finds, in plain Python, where a finished schedule falls short of a
  buffer, for the unmet report

See docs/milestone-9-plan.md.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from ortools.sat.python import cp_model

from app.solver.goals import GoalParts, Placement
from app.core.recurrence import from_minutes, owner_rule_id
from app.core.schema import (
    Buffer,
    EventCategory,
    EventMatch,
    SessionGoal,
    SleepRule,
    UnmetGoal,
)

# (rule id, category, start minutes, end minutes) of a fixed event
FixedItem = tuple[str, EventCategory, int, int]


@dataclass(frozen=True, eq=False)  # compared by identity: start and end may be model expressions
class Span:
    """One event as a buffer sees it.

    `rule_ids` are the stored rules it belongs to (a commute counts under
    its shift) and `categories` the categories of its parts. `start` and
    `end` are minutes from the week start: numbers for fixed events, model
    expressions for movable ones while the model is built.
    """

    rule_ids: frozenset[str]
    categories: frozenset[EventCategory]
    start: cp_model.LinearExprT
    end: cp_model.LinearExprT
    fixed: bool


def matches(match: EventMatch | None, span: Span) -> bool:
    """Whether one side of a buffer covers `span` (None: any event)."""
    if match is None:
        return True
    if match.category is not None:
        return match.category in span.categories
    return match.rule_id in span.rule_ids


def fixed_spans(items: Sequence[FixedItem]) -> list[Span]:
    """Fixed events as spans. A commute block joins the event of its own
    shift that it touches, so a shift with both trips is one span. Nothing
    else is joined: two events back to back stay two events."""
    spans: list[Span] = []
    for rule_id, category, start, end in sorted(items, key=lambda i: (i[2], i[3], i[0])):
        owner = owner_rule_id(rule_id)
        if spans and _joins(spans[-1], owner, category, start):
            last = spans[-1]
            spans[-1] = Span(last.rule_ids, last.categories | {category}, last.start,
                             max(last.end, end), fixed=True)
        else:
            spans.append(Span(frozenset({owner}), frozenset({category}), start, end, fixed=True))
    return spans


def _joins(last: Span, owner: str, category: EventCategory, start: int) -> bool:
    """A trip joins its shift: same rule, touching, and one side a commute."""
    commute = EventCategory.COMMUTE
    return (
        start == last.end and owner in last.rule_ids
        and (category == commute or commute in last.categories)
    )


def movable_spans(placements: Sequence[Placement]) -> list[Span]:
    """Each sleep and session as its own span (including the wrapped copy
    of the last sleep, which moves with the original)."""
    return [
        Span(frozenset({p.rule_id}), frozenset({p.category}), p.start_minutes,
             p.start_minutes + p.duration_minutes, fixed=False)
        for p in placements
    ]


def covers_goal(rule: Buffer, goal: SleepRule | SessionGoal) -> bool:
    """Whether either side of the buffer covers the goal's events."""
    category = EventCategory.SLEEP if isinstance(goal, SleepRule) else goal.category
    probe = Span(frozenset({goal.id}), frozenset({category}), 0, 0, fixed=False)
    return matches(rule.first, probe) or matches(rule.then, probe)


def pairs(rule: Buffer, spans: Sequence[Span]) -> list[tuple[Span, Span]]:
    """Every (first, then) pair the buffer covers, never a span with itself."""
    firsts = [s for s in spans if matches(rule.first, s)]
    thens = [s for s in spans if matches(rule.then, s)]
    return [(a, b) for a in firsts for b in thens if a is not b]


# --- In the model ------------------------------------------------------------

def add_buffer(model: cp_model.CpModel, rule: Buffer, spans: Sequence[Span]) -> GoalParts:
    """The buffer's penalty: total minutes it falls short over every pair
    it covers. A buffer adds no events.

    Pairs of two fixed events are left out: the solver cannot change them,
    so a `must` buffer would make the week infeasible for something only a
    rule change can fix. buffer_report names them instead.
    """
    shorts = [
        _pair_shortfall(model, rule, a, b, f"{rule.id}_{i}")
        for i, (a, b) in enumerate(pairs(rule, spans))
        if not (a.fixed and b.fixed)
    ]
    return GoalParts([], [], sum(shorts))


def _pair_shortfall(
    model: cp_model.CpModel, rule: Buffer, a: Span, b: Span, name: str
) -> cp_model.IntVar:
    """Minutes short of the buffer between `a` ending and `b` starting.

    The two never overlap (the solver's no-overlap), so `b` is either after
    `a` or before it; `after` says which. Only when `b` comes after `a` does
    the gap between them count. The shortfall is at least
    minutes - gap and never negative; minimizing the penalty makes it
    exactly that (or 0 when `b` comes first or the gap is long enough).
    """
    after = model.new_bool_var(f"after_{name}")
    model.add(b.start >= a.end).only_enforce_if(after)
    model.add(b.end <= a.start).only_enforce_if(~after)
    short = model.new_int_var(0, rule.minutes, f"short_{name}")
    model.add(short >= rule.minutes - (b.start - a.end)).only_enforce_if(after)
    return short


# --- In a finished schedule --------------------------------------------------

@dataclass(frozen=True)
class Shortfall:
    first: Span
    then: Span
    gap: int  # minutes between first ending and then starting


def find_shortfalls(rule: Buffer, spans: Sequence[Span], week_minutes: int) -> list[Shortfall]:
    """Each pair in a solved week (spans with numbers) closer than the
    buffer, in time order. Pairs that both start after the week (next
    Monday's context) are next week's to report."""
    found = []
    for a, b in pairs(rule, spans):
        gap = b.start - a.end
        if 0 <= gap < rule.minutes and min(a.start, b.start) < week_minutes:
            found.append(Shortfall(a, b, gap))
    return sorted(found, key=lambda s: (s.then.start, s.first.start))


def schedule_spans(
    items: Sequence[FixedItem], fixed_ids: set[str]
) -> list[Span]:
    """Spans of a solved schedule: events of fixed rules (with commutes) are
    joined as in the model; sleeps and sessions stay one span each."""
    fixed = [i for i in items if owner_rule_id(i[0]) in fixed_ids]
    movable = [
        Span(frozenset({rule_id}), frozenset({category}), start, end, fixed=False)
        for rule_id, category, start, end in items if owner_rule_id(rule_id) not in fixed_ids
    ]
    return fixed_spans(fixed) + movable


def buffer_report(
    rule: Buffer, spans: Sequence[Span], week_start: date, week_minutes: int
) -> UnmetGoal | None:
    """The unmet report for a buffer the schedule does not keep, or None."""
    shortfalls = find_shortfalls(rule, spans, week_minutes)
    if not shortfalls:
        return None
    parts = [_describe(s, rule, week_start) for s in shortfalls]
    involved = []
    for s in shortfalls:
        for rule_id in (*sorted(s.first.rule_ids), *sorted(s.then.rule_ids)):
            if rule_id not in involved:
                involved.append(rule_id)
    return UnmetGoal(
        rule_id=rule.id,
        reason=f"the {rule.minutes}-minute buffer is not kept {len(shortfalls)} "
               f"time{'s' if len(shortfalls) > 1 else ''}: " + "; ".join(parts),
        conflicts_with=tuple(involved),
    )


def _describe(s: Shortfall, rule: Buffer, week_start: date) -> str:
    ends = from_minutes(s.first.end, week_start)
    starts = from_minutes(s.then.start, week_start)
    text = (
        f"only {s.gap} of {rule.minutes} minutes between {_name(s.first)} "
        f"(ends {ends:%a %H:%M}) and {_name(s.then)} (starts {starts:%a %H:%M})"
    )
    if s.first.fixed and s.then.fixed:
        text += ", both fixed, so only changing one of them helps"
    return text


def _name(span: Span) -> str:
    return "/".join(sorted(span.rule_ids))
