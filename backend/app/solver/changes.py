"""Compare two schedules for the same week and explain what changed.

Plain Python with no solver and no LLM: the facts behind an explanation come
from the schedules themselves. The chat layer only phrases them.

Cause rules for a moved or resized event:
- A fixed event (work, appointment, and the commute around work) moves
  because a rule told it to. It names the override that set its new times
  (or the override that was removed), otherwise its own rule.
- A solver-placed event (sleep, exercise) names a cause only when its old
  slot now overlaps an event that is new or moved in the new schedule. That
  event's rule is the cause. This chains naturally: a session pushed out by
  a moved sleep names the sleep, whose own change names what pushed it. If
  nothing new overlaps the old slot, it moved to re-balance the week.

A paused rule names its pause: a fixed event or commute removed because its
day is paused, a session removed because a pause lowered the week's count,
and a session moved off a paused day.

A session dropped because its goal no longer fits in full (scenario 7) names
what now occupies its old slot, or else the rules its goal's report names.
"""

from collections import defaultdict
from collections.abc import Collection, Sequence
from datetime import date, datetime, time, timedelta

from app.solver.pauses import pause_covering, week_days
from app.core.recurrence import COMMUTE_SUFFIX, owner_rule_id
from app.core.schema import Change, Pause, ScheduledEvent, UnmetGoal

REBALANCED = "moved to re-balance the week"


def compare_schedules(
    before: Sequence[ScheduledEvent],
    after: Sequence[ScheduledEvent],
    week_start: date,
    rule_ids: Collection[str],
    fixed_ids: Collection[str] = (),
    pauses: Sequence[Pause] = (),
    shortfalls: Sequence[UnmetGoal] = (),
) -> list[Change]:
    """Every difference between `before` and `after`, with its cause.

    `rule_ids` are the rules that exist now, so a removed event can say
    whether its rule was deleted. `fixed_ids` are the fixed-event rules
    among them (commutes belong to their shift's rule). `pauses` are the
    pauses in force, so a change they caused can name them. `shortfalls`
    are the reports of session goals that lost sessions. Only events that start inside the week are
    compared: anything starting earlier is last week's (or a copy of this
    week's last sleep) and would be reported twice.
    """
    begin = datetime.combine(week_start, time.min)
    before = [e for e in before if e.start >= begin]
    after = [e for e in after if e.start >= begin]
    pairs, added, removed = match_events(before, after)

    # Events now sitting somewhere they were not before. Only these can push
    # another event out of its old slot.
    arrivals = added + [new for _, new in pairs]

    def paused_by(event: ScheduledEvent, removed: bool) -> Pause | None:
        return _pause_for(event, pauses, fixed_ids, week_start, removed)

    changes = [_added(e) for e in added]
    short = {u.rule_id: u for u in shortfalls}
    changes += [
        _dropped(e, short[e.rule_id], arrivals) if e.rule_id in short and not paused_by(e, True)
        else _removed(e, rule_ids, paused_by(e, True))
        for e in removed
    ]
    changes += [
        _changed(old, new, arrivals, fixed_ids, paused_by(old, False)) for old, new in pairs
    ]
    return sorted(changes, key=_sort_key)


def match_events(
    before: list[ScheduledEvent], after: list[ScheduledEvent]
) -> tuple[list[tuple[ScheduledEvent, ScheduledEvent]], list[ScheduledEvent], list[ScheduledEvent]]:
    """Pair old and new events of the same rule.

    Unchanged events are paired first and dropped. The rest of each rule's
    events are paired in time order; any left over were added or removed.
    Returns (changed pairs, added, removed).
    """
    old_by_rule, new_by_rule = defaultdict(list), defaultdict(list)
    for e in before:
        old_by_rule[e.rule_id].append(e)
    for e in after:
        new_by_rule[e.rule_id].append(e)

    pairs, added, removed = [], [], []
    for rule_id in sorted(old_by_rule.keys() | new_by_rule.keys()):
        unchanged = {_slot(e) for e in old_by_rule[rule_id]} & {_slot(e) for e in new_by_rule[rule_id]}
        old = sorted((e for e in old_by_rule[rule_id] if _slot(e) not in unchanged), key=_slot)
        new = sorted((e for e in new_by_rule[rule_id] if _slot(e) not in unchanged), key=_slot)
        pairs += zip(old, new)
        removed += old[len(new):]
        added += new[len(old):]
    return pairs, added, removed


def _added(event: ScheduledEvent) -> Change:
    owner = owner_rule_id(event.rule_id)
    return Change(
        kind="added", **_identity(event),
        after_start=event.start, after_end=event.end,
        caused_by=(owner,), reason=f"new event from rule '{owner}'",
    )


def _removed(event: ScheduledEvent, rule_ids: Collection[str], pause: Pause | None) -> Change:
    owner = owner_rule_id(event.rule_id)
    if pause is not None:
        return Change(
            kind="removed", **_identity(event),
            before_start=event.start, before_end=event.end,
            caused_by=(pause.id,), reason=_paused_reason(pause),
        )
    if owner in rule_ids:
        reason = f"rule '{owner}' no longer places it here"
    else:
        reason = f"rule '{owner}' was deleted"
    return Change(
        kind="removed", **_identity(event),
        before_start=event.start, before_end=event.end,
        caused_by=(owner,), reason=reason,
    )


def _dropped(event: ScheduledEvent, report: UnmetGoal, arrivals: list[ScheduledEvent]) -> Change:
    """A session left out because its goal no longer fits in full."""
    caused_by = tuple(sorted({
        owner_rule_id(e.rule_id) for e in arrivals
        if e.start < event.end and event.start < e.end
    })) or report.conflicts_with
    return Change(
        kind="removed", **_identity(event),
        before_start=event.start, before_end=event.end,
        caused_by=caused_by, reason=report.reason,
    )


def _changed(
    old: ScheduledEvent,
    new: ScheduledEvent,
    arrivals: list[ScheduledEvent],
    fixed_ids: Collection[str],
    pause: Pause | None = None,
) -> Change:
    if pause is not None and owner_rule_id(new.rule_id) not in fixed_ids:
        # A session that sat on a now-paused day had to leave it.
        caused_by, reason = (pause.id,), _paused_reason(pause)
    elif new.override_id or old.override_id or owner_rule_id(new.rule_id) in fixed_ids:
        caused_by, reason = _fixed_cause(old, new)
    else:
        caused_by, reason = _overlap_cause(old, new, arrivals)
    return Change(
        kind="moved" if new.start != old.start else "resized",
        **_identity(new),
        before_start=old.start, before_end=old.end,
        after_start=new.start, after_end=new.end,
        caused_by=caused_by,
        reason=reason,
    )


def _fixed_cause(old: ScheduledEvent, new: ScheduledEvent) -> tuple[tuple[str, ...], str]:
    """Why a fixed event changed: the rule (or override) that sets its times."""
    if new.override_id:
        return (new.override_id,), f"override '{new.override_id}' sets new times"
    if old.override_id:
        return (old.override_id,), f"override '{old.override_id}' no longer applies"
    owner = owner_rule_id(new.rule_id)
    return (owner,), f"rule '{owner}' now has different times"


def _overlap_cause(
    old: ScheduledEvent, new: ScheduledEvent, arrivals: list[ScheduledEvent]
) -> tuple[tuple[str, ...], str]:
    """Why a solver-placed event moved: what now sits in its old slot."""
    blockers = [
        e for e in arrivals
        if e is not new and e.start < old.end and old.start < e.end
    ]
    if not blockers:
        return (), REBALANCED
    names = " and ".join(f"{e.title} ({e.start:%a %H:%M}-{e.end:%H:%M})" for e in blockers)
    caused_by = tuple(sorted({owner_rule_id(e.rule_id) for e in blockers}))
    return caused_by, f"{names} now occupies its old time"


def _pause_for(
    event: ScheduledEvent,
    pauses: Sequence[Pause],
    fixed_ids: Collection[str],
    week_start: date,
    removed: bool,
) -> Pause | None:
    """The pause that took `event` (from the old schedule) out of its slot.

    - A fixed event: a pause of its rule on the day it starts.
    - A commute: a pause of its shift on its own day or the day before (the
      trip home after an overnight shift starts the next morning).
    - A session: a pause of its goal on the day it starts. A removed session
      also names a pause on any day of this week, since a pause lowers the
      week's count.
    """
    owner = owner_rule_id(event.rule_id)
    day = event.start.date()
    if event.rule_id.endswith(COMMUTE_SUFFIX):
        days = [day, day - timedelta(days=1)]
    elif owner in fixed_ids:
        days = [day]
    elif removed:
        days = [day, *week_days(week_start)]
    else:
        days = [day]
    for d in days:
        pause = pause_covering(pauses, owner, d)
        if pause is not None:
            return pause
    return None


def _paused_reason(pause: Pause) -> str:
    return f"paused by '{pause.id}' from {pause.first_day} to {pause.last_day}"


def _slot(event: ScheduledEvent) -> tuple[datetime, datetime]:
    return event.start, event.end


def _identity(event: ScheduledEvent) -> dict:
    return dict(rule_id=event.rule_id, title=event.title, category=event.category)


def _sort_key(change: Change) -> tuple:
    return (change.after_start or change.before_start, change.rule_id, change.kind)
