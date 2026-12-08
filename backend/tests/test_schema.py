from datetime import date, time, timedelta

import pytest
from pydantic import ValidationError

from app.schema import EventCategory, FixedEvent, Recurrence, Weekday


def make_event(**overrides) -> FixedEvent:
    fields = dict(
        id="e1",
        title="Work shift",
        category=EventCategory.WORK,
        start_time=time(19, 0),
        end_time=time(7, 30),
        recurrence=Recurrence(weekdays={Weekday.WED}),
    )
    fields.update(overrides)
    return FixedEvent(**fields)


def test_overnight_shift_is_one_event_of_twelve_and_a_half_hours():
    event = make_event()
    assert event.crosses_midnight
    assert event.duration == timedelta(hours=12, minutes=30)


def test_same_day_event_does_not_cross_midnight():
    event = make_event(start_time=time(10, 0), end_time=time(11, 0))
    assert not event.crosses_midnight
    assert event.duration == timedelta(hours=1)


def test_parses_from_json_like_llm_output():
    event = FixedEvent.model_validate(
        {
            "id": "e1",
            "title": "Work shift",
            "category": "work",
            "start_time": "19:00",
            "end_time": "07:30",
            "recurrence": {"weekdays": [2, 3, 4]},
        }
    )
    assert event.recurrence.weekdays == {Weekday.WED, Weekday.THU, Weekday.FRI}


def test_rejects_equal_start_and_end():
    with pytest.raises(ValidationError, match="must differ"):
        make_event(start_time=time(9, 0), end_time=time(9, 0))


def test_rejects_empty_weekdays():
    with pytest.raises(ValidationError):
        Recurrence(weekdays=set())


def test_rejects_interval_without_anchor():
    with pytest.raises(ValidationError, match="anchor date is required"):
        Recurrence(weekdays={Weekday.SAT}, interval_weeks=2)


def test_rejects_anchor_on_unlisted_weekday():
    tuesday = date(2026, 12, 8)
    with pytest.raises(ValidationError, match="must fall on one of the listed weekdays"):
        Recurrence(weekdays={Weekday.SAT}, interval_weeks=2, anchor=tuesday)


def test_rejects_until_before_anchor():
    with pytest.raises(ValidationError, match="until"):
        Recurrence(weekdays={Weekday.SAT}, anchor=date(2026, 12, 12), until=date(2026, 12, 5))


def test_rejects_zero_interval():
    with pytest.raises(ValidationError):
        Recurrence(weekdays={Weekday.SAT}, interval_weeks=0, anchor=date(2026, 12, 12))


def test_rejects_unknown_field():
    # An LLM proposal with an invented field must fail, not be silently dropped.
    with pytest.raises(ValidationError, match="extra"):
        make_event(priority="high")


def test_events_are_immutable():
    event = make_event()
    with pytest.raises(ValidationError):
        event.title = "Something else"
