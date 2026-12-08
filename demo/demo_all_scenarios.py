"""Demo: solve every reference scenario and print the next two weeks.

Not a pytest test (no asserts, not collected). Run from the repo root:

    .venv\\Scripts\\python demo\\demo_all_scenarios.py

"Today" is Tue 2026-12-08, as in the tests. The two weeks shown are
Mon 2026-12-14 (off week: no Saturday shift) and Mon 2026-12-21 (on week).
Scenarios 1-3 are the base rules; 4-7 are each layered on top of the base.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from datetime import date, datetime, time, timedelta

from app.core.schema import (
    EventCategory,
    Facts,
    FixedEvent,
    Importance,
    Override,
    Pause,
    Recurrence,
    ScheduleResult,
    SessionGoal,
    SleepRhythmRule,
    SleepRule,
    Weekday,
)
from app.solver.boundary import check_consecutive_weeks
from app.solver.solver import solve_week

THIS_SATURDAY = date(2026, 12, 12)
WEEKS = [date(2026, 12, 14), date(2026, 12, 21)]
COMMUTE = Facts(commute_minutes=30)


# --- Rules -------------------------------------------------------------------

def shift(rule_id: str, recurrence: Recurrence) -> FixedEvent:
    return FixedEvent(id=rule_id, title="Work shift", category=EventCategory.WORK,
                      start_time=time(19), end_time=time(7, 30), recurrence=recurrence)


def base_rules() -> list:
    """Scenarios 1-3: shifts, exercise, sleep."""
    return [
        shift("shift-weekly", Recurrence(weekdays={Weekday.WED, Weekday.THU, Weekday.FRI})),
        shift("shift-sat", Recurrence(weekdays={Weekday.SAT}, interval_weeks=2,
                                      anchor=THIS_SATURDAY)),
        SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4, session_minutes=60),
        SleepRule(id="sleep", min_minutes=360, target_minutes=480),
        SleepRhythmRule(id="rhythm"),
    ]


DOCTOR = FixedEvent(id="doctor", title="Doctor", category=EventCategory.APPOINTMENT,
                    start_time=time(10), end_time=time(11),
                    recurrence=Recurrence.once(date(2026, 12, 15)))
LATE_START = Override(id="late-start", rule_id="shift-weekly", date=date(2026, 12, 16),
                      start_time=time(21))
TRIP = Pause(id="trip", rule_ids={"shift-weekly", "shift-sat", "exercise"},
             first_day=date(2026, 12, 14), last_day=date(2026, 12, 20))
TOO_MUCH_EXERCISE = SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=7,
                                session_minutes=720, importance=Importance.NORMAL)


def with_rule(rules: list, rule) -> list:
    """`rules` plus `rule`, replacing any rule with the same id."""
    return [r for r in rules if r.id != rule.id] + [rule]


# --- Printing ----------------------------------------------------------------

def clock(moment: datetime, day: date) -> str:
    text = moment.strftime("%I:%M %p").lstrip("0")
    if moment.date() != day:
        text = f"{moment.strftime('%a')} {text}"
    return text


def length(start: datetime, end: datetime) -> str:
    minutes = int((end - start).total_seconds() // 60)
    return f"{minutes // 60}h{minutes % 60:02d}" if minutes % 60 else f"{minutes // 60}h"


def print_week(result: ScheduleResult) -> None:
    week = result.week_start
    print(f"\n  Week of {week:%a %b %d}  [{result.status}]")
    for offset in range(7):
        day = week + timedelta(days=offset)
        events = sorted((e for e in result.events if e.start.date() == day), key=lambda e: e.start)
        if offset == 0:
            # Events carried in from the previous week (e.g. a Sunday-night sleep).
            events = sorted((e for e in result.events if e.start.date() < week),
                            key=lambda e: e.start) + events
        print(f"    {day:%a %b %d}")
        if not events:
            print("      (nothing)")
        for e in events:
            span = f"{clock(e.start, day):>14} - {clock(e.end, day):<14}"
            note = f"  (override: {e.override_id})" if e.override_id else ""
            print(f"      {span} {length(e.start, e.end):>6}  {e.title} [{e.rule_id}]{note}")
    print_notes(result)


def print_notes(result: ScheduleResult) -> None:
    for c in result.conflicts:
        print(f"    ! conflict: {' vs '.join(c.rule_ids)} "
              f"({c.overlap_start:%a %I:%M %p} - {c.overlap_end:%a %I:%M %p})")
    for u in result.unmet:
        placed = f" ({u.sessions_placed} placed)" if u.sessions_placed is not None else ""
        blame = f" -- taken by: {', '.join(u.conflicts_with)}" if u.conflicts_with else ""
        print(f"    ! unmet {u.rule_id}{placed}: {u.reason}{blame}")
    for p in result.paused:
        sessions = f", {p.sessions} sessions this week" if p.sessions is not None else ""
        print(f"    ~ paused {p.rule_id} by {p.pause_id}: {p.first_day:%a %b %d} - "
              f"{p.last_day:%a %b %d}{sessions}")
        if p.warning:
            print(f"      warning: {p.warning}")
    for fact in result.missing_facts:
        print(f"    ? missing fact: {fact}")
    for ch in result.changes:
        before = f"{ch.before_start:%a %I:%M %p}" if ch.before_start else "-"
        after = f"{ch.after_start:%a %I:%M %p}" if ch.after_start else "-"
        cause = f" (caused by {', '.join(ch.caused_by)})" if ch.caused_by else ""
        print(f"    * {ch.kind} {ch.title} [{ch.rule_id}]: {before} -> {after}{cause}: {ch.reason}")


def show(title: str, rules: list, changed_from: list | None = None) -> None:
    """Solve and print both weeks. With `changed_from`, each week is first
    solved with those rules and then re-solved as a change, so the change
    list is shown too."""
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)
    last = None  # each week starts from the one before (milestone 8)
    results = []
    for week in WEEKS:
        previous = None
        if changed_from:
            previous = solve_week(changed_from, week, COMMUTE, last_week=last)
        last = solve_week(rules, week, COMMUTE, previous=previous, last_week=last)
        print_week(last)
        results.append(last)
    problems = check_consecutive_weeks(*results, rules)
    print("\n  Join check: " + ("OK" if not problems else ""))
    for problem in problems:
        print(f"    ! {problem.kind}: {problem.detail}")


def main() -> None:
    base = base_rules()
    show("Scenarios 1-3: shifts, exercise 4x1h, sleep 6-8h with steady rhythm", base)
    show("Scenario 4: doctor Tue Dec 15 at 10 AM (changes vs. base)",
         base + [DOCTOR], changed_from=base)
    show("Scenario 5: starting work 2h late Wed Dec 16 (changes vs. base)",
         base + [LATE_START], changed_from=base)
    show("Scenario 6: out of town Dec 14-20 (rules return the week after)",
         base + [TRIP], changed_from=base)
    show("Scenario 7: 7 exercise sessions of 12h each (more than fits)",
         with_rule(base, TOO_MUCH_EXERCISE))


if __name__ == "__main__":
    main()
