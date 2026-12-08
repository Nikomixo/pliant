"""Turn recurring rules into concrete occurrences for one planning week.

This module is pure date logic with no solver. It is also the only place that
converts between datetimes and solver minutes, so the daylight-saving fix
described in docs/time-model.md only has to touch this file.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.core.schema import EventCategory, FixedEvent, Override, Pause, Recurrence, Weekday

MINUTES_PER_DAY = 24 * 60
DAYS_PER_WEEK = 7

# Commute blocks get the work rule's id plus this suffix, so they can be
# traced back to the shift they surround.
COMMUTE_SUFFIX = ":commute"


@dataclass(frozen=True)
class Occurrence:
    """One concrete instance of a fixed event (or a sleep or session
    carried in from last week, which is just as fixed this week)."""

    rule_id: str
    title: str
    category: EventCategory
    start: datetime
    end: datetime
    override_id: str | None = None  # the override that set these times


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def occurs_on(recurrence: Recurrence, day: date) -> bool:
    """True if the recurrence has an occurrence starting on `day`."""
    if Weekday(day.weekday()) not in recurrence.weekdays:
        return False
    if recurrence.anchor is not None and day < recurrence.anchor:
        return False
    if recurrence.until is not None and day > recurrence.until:
        return False
    if recurrence.interval_weeks > 1:
        # Count whole weeks between the anchor's week and this day's week.
        # The event is "on" in the anchor's week and every interval_weeks after.
        weeks_apart = (monday_of(day) - monday_of(recurrence.anchor)).days // DAYS_PER_WEEK
        return weeks_apart % recurrence.interval_weeks == 0
    return True


def occurrence_on(event: FixedEvent, day: date, override: Override | None = None) -> Occurrence:
    """The event's occurrence starting on `day`, with the override's times
    instead of the rule's if one is given. An override without an end time
    keeps the rule's end (a late start moves the start only)."""
    timing = event
    if override is not None:
        # Same rules as the event itself: an end at or before the start is
        # the next day. model_copy skips validation; check_overrides has
        # already refused a start equal to the end.
        timing = event.model_copy(update={
            "start_time": override.start_time,
            "end_time": override.end_time or event.end_time,
        })
    start = datetime.combine(day, timing.start_time)
    return Occurrence(
        event.id, event.title, event.category, start, start + timing.duration,
        override.id if override else None,
    )


def commute_blocks(
    work: Occurrence, commute_minutes: int, normal: Occurrence | None = None
) -> list[Occurrence]:
    """The trip to work right before a shift and the trip home right after.

    `normal` is the shift as its rule sets it, when an override changed it.
    A trip carries the override only if the override moved its end of the
    shift: a late start moves the trip to work, not the trip home.
    """
    trip = timedelta(minutes=commute_minutes)
    rule_id = work.rule_id + COMMUTE_SUFFIX
    to_work = work.override_id if normal is None or work.start != normal.start else None
    home = work.override_id if normal is None or work.end != normal.end else None
    return [
        Occurrence(rule_id, "Commute", EventCategory.COMMUTE, work.start - trip, work.start, to_work),
        Occurrence(rule_id, "Commute", EventCategory.COMMUTE, work.end, work.end + trip, home),
    ]


def owner_rule_id(rule_id: str) -> str:
    """The stored rule an event comes from (a commute belongs to its shift)."""
    return rule_id.removesuffix(COMMUTE_SUFFIX)


def expand_week(
    events: list[FixedEvent],
    week_start: date,
    commute_minutes: int = 0,
    overrides: Sequence[Override] = (),
    pauses: Sequence[Pause] = (),
) -> list[Occurrence]:
    """All occurrences that overlap the week starting Monday `week_start`,
    plus a commute block before and after every work occurrence.

    An override replaces the times of the one occurrence it targets. Commute
    blocks are added afterwards, so they follow an overridden shift. The
    overrides are assumed valid (see solver.check_overrides).

    An occurrence that starts on a day its rule is paused is skipped, and so
    are its commute blocks. An overnight shift that starts the day before a
    pause still happens.

    Days from the Sunday before to the Monday after are checked, then
    anything outside the week is dropped:
    - an overnight event that starts Sunday night still occupies Monday morning
    - a shift early next Monday can have its trip to work late this Sunday
    One day each side is enough: a fixed event lasts less than 24 hours and a
    commute is at most a few hours.
    """
    window_start, window_end = _window(week_start)
    candidates = _candidates(events, week_start, commute_minutes, overrides, pauses)
    in_week = [o for o in candidates if o.end > window_start and o.start < window_end]
    return sorted(in_week, key=lambda o: (o.start, o.rule_id))


def expand_next_monday(
    events: list[FixedEvent],
    week_start: date,
    commute_minutes: int = 0,
    overrides: Sequence[Override] = (),
    pauses: Sequence[Pause] = (),
) -> list[Occurrence]:
    """The fixed occurrences of the Monday after the week (with their
    commutes): next week's events, kept as context so this week's
    late-Sunday sleep cannot run into them. They are not this week's events.

    One day is enough: the latest a movable event of this week can end is a
    12-hour sleep that starts Sunday 23:45 (sessions end inside the week).
    """
    _, window_end = _window(week_start)
    candidates = _candidates(events, week_start, commute_minutes, overrides, pauses)
    return sorted((o for o in candidates if o.start >= window_end), key=lambda o: (o.start, o.rule_id))


def _window(week_start: date) -> tuple[datetime, datetime]:
    if week_start.weekday() != Weekday.MON:
        raise ValueError(f"week_start must be a Monday, got {week_start:%A %Y-%m-%d}")
    window_start = datetime.combine(week_start, time.min)
    return window_start, window_start + timedelta(days=DAYS_PER_WEEK)


def _candidates(
    events: list[FixedEvent],
    week_start: date,
    commute_minutes: int,
    overrides: Sequence[Override],
    pauses: Sequence[Pause],
) -> list[Occurrence]:
    """Every occurrence starting from the Sunday before to the Monday after
    the week, with commutes, overrides and pauses applied."""
    by_occurrence = {(o.rule_id, o.date): o for o in overrides}
    candidates = []
    normal_times = {}  # overridden occurrence -> its normal occurrence
    for offset in range(-1, DAYS_PER_WEEK + 1):
        day = week_start + timedelta(days=offset)
        for event in events:
            if not occurs_on(event.recurrence, day) or _paused(pauses, event.id, day):
                continue
            occ = occurrence_on(event, day, by_occurrence.get((event.id, day)))
            if occ.override_id:
                normal_times[occ] = occurrence_on(event, day)
            candidates.append(occ)

    if commute_minutes > 0:
        work = [o for o in candidates if o.category == EventCategory.WORK]
        for occ in work:
            candidates.extend(commute_blocks(occ, commute_minutes, normal_times.get(occ)))
    return candidates


def _paused(pauses: Sequence[Pause], rule_id: str, day: date) -> bool:
    return any(rule_id in p.rule_ids and p.covers(day) for p in pauses)


def to_minutes(moment: datetime, week_start: date) -> int:
    """Minutes from Monday 00:00 of the planning week (negative before it)."""
    delta = moment - datetime.combine(week_start, time.min)
    return int(delta.total_seconds()) // 60


def from_minutes(minutes: int, week_start: date) -> datetime:
    return datetime.combine(week_start, time.min) + timedelta(minutes=minutes)
