from datetime import date, datetime, time

import pytest

from app.recurrence import expand_week, from_minutes, to_minutes
from app.schema import EventCategory, FixedEvent, Recurrence, Weekday
from conftest import ANCHOR_WEEK, THIS_SATURDAY


def starts(occurrences):
    return [o.start for o in occurrences]


def test_anchor_week_has_four_shifts(scenario1_rules):
    occs = expand_week(scenario1_rules, ANCHOR_WEEK)
    assert starts(occs) == [
        datetime(2026, 12, 9, 19, 0),   # Wed
        datetime(2026, 12, 10, 19, 0),  # Thu
        datetime(2026, 12, 11, 19, 0),  # Fri
        datetime(2026, 12, 12, 19, 0),  # Sat (anchor)
    ]


def test_saturday_shift_is_one_event_ending_sunday_morning(scenario1_rules):
    saturday = expand_week(scenario1_rules, ANCHOR_WEEK)[-1]
    assert saturday.rule_id == "shift-sat"
    assert saturday.start == datetime(2026, 12, 12, 19, 0)
    assert saturday.end == datetime(2026, 12, 13, 7, 30)


def test_off_week_has_no_saturday_shift(scenario1_rules):
    occs = expand_week(scenario1_rules, date(2026, 12, 14))
    assert [o.start.weekday() for o in occs] == [Weekday.WED, Weekday.THU, Weekday.FRI]


def test_saturday_shift_returns_two_weeks_later(scenario1_rules):
    occs = expand_week(scenario1_rules, date(2026, 12, 21))
    assert occs[-1].start == datetime(2026, 12, 26, 19, 0)
    assert len(occs) == 4


def test_no_saturday_shift_before_anchor(scenario1_rules):
    # Two weeks before the anchor would be "on" by parity, but the
    # recurrence has not started yet.
    occs = expand_week(scenario1_rules, date(2026, 11, 23))
    assert all(o.rule_id == "shift-weekly" for o in occs)
    assert len(occs) == 3


def test_sunday_night_event_carries_into_next_week():
    sunday_night = FixedEvent(
        id="sun",
        title="Night shift",
        category=EventCategory.WORK,
        start_time=time(22, 0),
        end_time=time(6, 0),
        recurrence=Recurrence(weekdays={Weekday.SUN}),
    )
    occs = expand_week([sunday_night], ANCHOR_WEEK)
    # One from the previous Sunday spilling into Monday, one this Sunday.
    assert starts(occs) == [datetime(2026, 12, 6, 22, 0), datetime(2026, 12, 13, 22, 0)]


def test_until_ends_the_recurrence(scenario1_rules):
    limited = FixedEvent(
        id="limited",
        title="Work shift",
        category=EventCategory.WORK,
        start_time=time(19, 0),
        end_time=time(7, 30),
        recurrence=Recurrence(weekdays={Weekday.WED, Weekday.FRI}, until=date(2026, 12, 10)),
    )
    occs = expand_week([limited], ANCHOR_WEEK)
    assert starts(occs) == [datetime(2026, 12, 9, 19, 0)]


def test_week_start_must_be_monday(scenario1_rules):
    with pytest.raises(ValueError, match="Monday"):
        expand_week(scenario1_rules, THIS_SATURDAY)


def test_minute_conversion_round_trips():
    moment = datetime(2026, 12, 12, 19, 0)
    minutes = to_minutes(moment, ANCHOR_WEEK)
    assert minutes == 5 * 24 * 60 + 19 * 60
    assert from_minutes(minutes, ANCHOR_WEEK) == moment
    assert to_minutes(datetime(2026, 12, 6, 22, 0), ANCHOR_WEEK) == -120
