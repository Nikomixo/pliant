"""Shared fixtures: reference scenario 1 as stored rules.

Scenario 1: shifts 7:00 PM to 7:30 AM the next morning on Wed, Thu, Fri, and
every other Saturday starting "this Saturday". Dates are fixed so tests never
depend on the real current date: "today" is Tue 2026-12-08, so "this
Saturday" is 2026-12-12.
"""

from datetime import date, time

import pytest

from app.core.schema import EventCategory, FixedEvent, Recurrence, Weekday

THIS_SATURDAY = date(2026, 12, 12)
ANCHOR_WEEK = date(2026, 12, 7)  # Monday of the week containing THIS_SATURDAY


def shift(rule_id: str, recurrence: Recurrence) -> FixedEvent:
    return FixedEvent(
        id=rule_id,
        title="Work shift",
        category=EventCategory.WORK,
        start_time=time(19, 0),
        end_time=time(7, 30),
        recurrence=recurrence,
    )


@pytest.fixture
def scenario1_rules() -> list[FixedEvent]:
    weekly = shift("shift-weekly", Recurrence(weekdays={Weekday.WED, Weekday.THU, Weekday.FRI}))
    biweekly_sat = shift(
        "shift-sat",
        Recurrence(weekdays={Weekday.SAT}, interval_weeks=2, anchor=THIS_SATURDAY),
    )
    return [weekly, biweekly_sat]
