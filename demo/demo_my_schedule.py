"""Demo: solve a sample personal schedule and print three weeks.

Not a pytest test (no asserts, not collected). Run from the repo root:

    .venv\\Scripts\\python demo\\demo_my_schedule.py

"Today" is Tue 2026-12-08. The weeks shown are Mon 2026-12-07 (this week),
Mon 2026-12-14 (doctor on Tuesday) and Mon 2026-12-21, each solved from the
week before, and every pair is checked for a clean join.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from datetime import date, datetime, time, timedelta

from app.solver.boundary import check_consecutive_weeks
from app.core.schema import (
    Buffer,
    EventCategory,
    EventMatch,
    Facts,
    FixedEvent,
    Override,
    Pause,
    Recurrence,
    ScheduleResult,
    SessionGoal,
    SleepRhythmRule,
    SleepRule,
    Weekday,
)
from app.solver.solver import solve_week

WEEKS = [date(2026, 12, 7), date(2026, 12, 14), date(2026, 12, 21)]
FACTS = Facts(commute_minutes=15)  # to and from work only

RULES = [
    # Work 7:00 PM to 7:30 AM the next morning, Wed-Fri...
    FixedEvent(id="shift-weekly", title="Work shift", category=EventCategory.WORK,
               start_time=time(19), end_time=time(7, 30),
               recurrence=Recurrence(weekdays={Weekday.WED, Weekday.THU, Weekday.FRI})),
    # ...and every other Saturday, starting this Saturday (12/12).
    FixedEvent(id="shift-sat", title="Work shift", category=EventCategory.WORK,
               start_time=time(19), end_time=time(7, 30),
               recurrence=Recurrence(weekdays={Weekday.SAT}, interval_weeks=2,
                                     anchor=date(2026, 12, 12))),
    # Board games every Tuesday, 5 PM to about 9 PM. There is no "social"
    # category, so it is a fixed appointment (no commute is added).
    FixedEvent(id="boardgames", title="Board game meetup", category=EventCategory.APPOINTMENT,
               start_time=time(17), end_time=time(21),
               recurrence=Recurrence(weekdays={Weekday.TUE})),
    # Doctor next Tuesday, 4:00 to 5:30 PM.
    FixedEvent(id="doctor", title="Doctor", category=EventCategory.APPOINTMENT,
               start_time=time(16), end_time=time(17, 30),
               recurrence=Recurrence.once(date(2026, 12, 15))),
    SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4, session_minutes=60),
    SleepRule(id="sleep", min_minutes=6 * 60, target_minutes=8 * 60),
    # Not stated: keep one steady bedtime (reference scenario 3). Remove this
    # line to let the bedtime move from day to day.
    SleepRhythmRule(id="rhythm"),
    # 30 minutes between getting home from work and exercise (milestone 9).
    Buffer(id="home-before-exercise", minutes=30,
           first=EventMatch(category=EventCategory.WORK),
           then=EventMatch(category=EventCategory.EXERCISE)),
]

# That Tuesday the meetup starts at 6 PM instead; it still ends at 9 PM.
OVERRIDES = [
    Override(id="boardgames-late", rule_id="boardgames", date=date(2026, 12, 15),
             start_time=time(18)),
    # Christmas Day off (for testing): no shift starting Fri Dec 25. The
    # Christmas Eve shift still runs until 7:30 AM on the 25th.
    Pause(id="christmas", rule_ids={"shift-weekly"},
          first_day=date(2026, 12, 25), last_day=date(2026, 12, 25)),
]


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
            # Events carried in from the week before (a Sunday-night sleep).
            events = sorted((e for e in result.events if e.start.date() < week),
                            key=lambda e: e.start) + events
        print(f"    {day:%a %b %d}")
        if not events:
            print("      (nothing)")
        for e in events:
            span = f"{clock(e.start, day):>14} - {clock(e.end, day):<14}"
            note = f"  (override: {e.override_id})" if e.override_id else ""
            print(f"      {span} {length(e.start, e.end):>6}  {e.title} [{e.rule_id}]{note}")
    for c in result.conflicts:
        print(f"    ! conflict: {' vs '.join(c.rule_ids)} "
              f"({c.overlap_start:%a %I:%M %p} - {c.overlap_end:%a %I:%M %p})")
    for u in result.unmet:
        placed = f" ({u.sessions_placed} placed)" if u.sessions_placed is not None else ""
        blame = f" -- taken by: {', '.join(u.conflicts_with)}" if u.conflicts_with else ""
        print(f"    ! unmet {u.rule_id}{placed}: {u.reason}{blame}")
    for fact in result.missing_facts:
        print(f"    ? missing fact: {fact}")


def main() -> None:
    last = None
    results = []
    for week in WEEKS:
        last = solve_week((*RULES, *OVERRIDES), week, FACTS, last_week=last)
        print_week(last)
        results.append(last)
    for first, second in zip(results, results[1:]):
        problems = check_consecutive_weeks(first, second, RULES)
        print(f"\n  Join {first.week_start:%b %d} -> {second.week_start:%b %d}: "
              + ("OK" if not problems else ""))
        for problem in problems:
            print(f"    ! {problem.kind}: {problem.detail}")


if __name__ == "__main__":
    main()
