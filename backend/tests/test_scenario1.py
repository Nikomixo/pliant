"""Reference scenario 1, solved end to end with CP-SAT."""

from datetime import date, datetime, time

from app.core.schema import EventCategory, Facts, FixedEvent, Recurrence, Weekday
from app.solver.solver import solve_week
from conftest import ANCHOR_WEEK


def spans(result):
    return [(e.start, e.end) for e in result.events]


def test_anchor_week_schedules_four_overnight_shifts(scenario1_rules):
    result = solve_week(scenario1_rules, ANCHOR_WEEK, Facts())
    assert result.status == "optimal"
    assert result.conflicts == ()
    assert spans(result) == [
        (datetime(2026, 12, 9, 19, 0), datetime(2026, 12, 10, 7, 30)),   # Wed
        (datetime(2026, 12, 10, 19, 0), datetime(2026, 12, 11, 7, 30)),  # Thu
        (datetime(2026, 12, 11, 19, 0), datetime(2026, 12, 12, 7, 30)),  # Fri
        (datetime(2026, 12, 12, 19, 0), datetime(2026, 12, 13, 7, 30)),  # Sat
    ]
    assert all(e.title == "Work shift" for e in result.events)


def test_off_week_schedules_three_shifts(scenario1_rules):
    result = solve_week(scenario1_rules, date(2026, 12, 14), Facts())
    assert result.status == "optimal"
    assert spans(result) == [
        (datetime(2026, 12, 16, 19, 0), datetime(2026, 12, 17, 7, 30)),
        (datetime(2026, 12, 17, 19, 0), datetime(2026, 12, 18, 7, 30)),
        (datetime(2026, 12, 18, 19, 0), datetime(2026, 12, 19, 7, 30)),
    ]


def test_friday_and_saturday_shifts_do_not_conflict(scenario1_rules):
    # Friday's shift ends Saturday 07:30; Saturday's starts 19:00 that day.
    result = solve_week(scenario1_rules, ANCHOR_WEEK, Facts())
    friday, saturday = result.events[2], result.events[3]
    assert friday.end < saturday.start


def test_overlapping_hard_rules_are_reported_not_broken(scenario1_rules):
    clashing = FixedEvent(
        id="evening-class",
        title="Evening class",
        category=EventCategory.APPOINTMENT,
        start_time=time(18, 0),
        end_time=time(20, 0),
        recurrence=Recurrence(weekdays={Weekday.THU}),
    )
    result = solve_week([*scenario1_rules, clashing], ANCHOR_WEEK, Facts())
    assert result.status == "infeasible"
    assert result.events == ()
    assert len(result.conflicts) == 1
    conflict = result.conflicts[0]
    assert set(conflict.rule_ids) == {"shift-weekly", "evening-class"}
    assert conflict.overlap_start == datetime(2026, 12, 10, 19, 0)
    assert conflict.overlap_end == datetime(2026, 12, 10, 20, 0)


def test_back_to_back_events_are_allowed(scenario1_rules):
    handover = FixedEvent(
        id="handover",
        title="Handover",
        category=EventCategory.WORK,
        start_time=time(7, 30),
        end_time=time(8, 0),
        recurrence=Recurrence(weekdays={Weekday.THU}),
    )
    result = solve_week([*scenario1_rules, handover], ANCHOR_WEEK, Facts())
    assert result.status == "optimal"
    assert len(result.events) == 5
