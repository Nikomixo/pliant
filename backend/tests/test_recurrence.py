from datetime import date, datetime, time, timedelta

import pytest

from app.core.recurrence import expand_week, from_minutes, to_minutes
from app.core.schema import EventCategory, FixedEvent, Override, Pause, Recurrence, Weekday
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


# --- Commute blocks (milestone 2) ---

def test_commute_blocks_surround_each_shift(scenario1_rules):
    occs = expand_week(scenario1_rules, ANCHOR_WEEK, commute_minutes=30)
    shifts = [o for o in occs if o.category == EventCategory.WORK]
    commutes = [o for o in occs if o.category == EventCategory.COMMUTE]
    assert len(commutes) == 2 * len(shifts) == 8
    commute_spans = {(c.start, c.end) for c in commutes}
    for s in shifts:
        assert (s.start - timedelta(minutes=30), s.start) in commute_spans
        assert (s.end, s.end + timedelta(minutes=30)) in commute_spans


def test_no_commute_blocks_when_commute_is_zero(scenario1_rules):
    occs = expand_week(scenario1_rules, ANCHOR_WEEK, commute_minutes=0)
    assert all(o.category == EventCategory.WORK for o in occs)


def test_commute_only_added_for_work():
    dentist = FixedEvent(
        id="dentist",
        title="Dentist",
        category=EventCategory.APPOINTMENT,
        start_time=time(10, 0),
        end_time=time(11, 0),
        recurrence=Recurrence(weekdays={Weekday.TUE}),
    )
    occs = expand_week([dentist], ANCHOR_WEEK, commute_minutes=30)
    assert [o.rule_id for o in occs] == ["dentist"]


def test_commute_for_next_monday_shift_lands_this_sunday():
    early_monday = FixedEvent(
        id="early",
        title="Early shift",
        category=EventCategory.WORK,
        start_time=time(0, 15),
        end_time=time(8, 0),
        recurrence=Recurrence(weekdays={Weekday.MON}, anchor=date(2026, 12, 14)),
    )
    occs = expand_week([early_monday], ANCHOR_WEEK, commute_minutes=30)
    # The shift itself is next week; only its trip to work is in this week.
    assert [(o.category, o.start, o.end) for o in occs] == [
        (EventCategory.COMMUTE, datetime(2026, 12, 13, 23, 45), datetime(2026, 12, 14, 0, 15)),
    ]


def override(rule_id: str, day: date, start: time, end: time | None = None) -> Override:
    return Override(id="late", rule_id=rule_id, date=day, start_time=start, end_time=end)


def test_late_start_moves_the_start_only(scenario1_rules):
    wednesday = date(2026, 12, 16)
    occs = expand_week(scenario1_rules, date(2026, 12, 14), overrides=[override("shift-weekly", wednesday, time(21))])
    shifted = [o for o in occs if o.override_id == "late"]
    assert [(o.start, o.end) for o in shifted] == [
        (datetime(2026, 12, 16, 21), datetime(2026, 12, 17, 7, 30)),
    ]
    others = [o.start for o in occs if o.override_id is None]
    assert others == [datetime(2026, 12, 17, 19), datetime(2026, 12, 18, 19)]


def test_late_start_moves_only_the_commute_before_the_shift(scenario1_rules):
    late = override("shift-weekly", date(2026, 12, 16), time(21))
    occs = expand_week(scenario1_rules, date(2026, 12, 14), commute_minutes=30, overrides=[late])
    wednesday = [o for o in occs if o.category == EventCategory.COMMUTE and o.start.day in (16, 17)]
    assert [(o.start, o.end, o.override_id) for o in wednesday][:2] == [
        (datetime(2026, 12, 16, 20, 30), datetime(2026, 12, 16, 21), "late"),
        (datetime(2026, 12, 17, 7, 30), datetime(2026, 12, 17, 8), None),  # home: unchanged
    ]


def test_override_can_move_start_and_end(scenario1_rules):
    both = override("shift-weekly", date(2026, 12, 16), time(21), time(9, 30))
    occs = expand_week(scenario1_rules, date(2026, 12, 14), commute_minutes=30, overrides=[both])
    moved = [(o.start, o.end) for o in occs if o.override_id]
    assert moved == [
        (datetime(2026, 12, 16, 20, 30), datetime(2026, 12, 16, 21)),
        (datetime(2026, 12, 16, 21), datetime(2026, 12, 17, 9, 30)),
        (datetime(2026, 12, 17, 9, 30), datetime(2026, 12, 17, 10)),
    ]


def test_override_on_sunday_before_the_week_applies_to_monday_spill():
    sunday_night = FixedEvent(
        id="sun", title="Night shift", category=EventCategory.WORK,
        start_time=time(22, 0), end_time=time(6, 0),
        recurrence=Recurrence(weekdays={Weekday.SUN}),
    )
    # The Sunday before ANCHOR_WEEK, made to end two hours later.
    late_end = override("sun", ANCHOR_WEEK - timedelta(days=1), time(22, 0), time(8, 0))
    first = expand_week([sunday_night], ANCHOR_WEEK, overrides=[late_end])[0]
    assert first.override_id == "late"
    assert first.end == datetime.combine(ANCHOR_WEEK, time(8, 0))


def trip(first, last, rule_ids=("shift-weekly",)):
    return Pause(id="trip", rule_ids=set(rule_ids), first_day=first, last_day=last)


def test_paused_occurrences_and_their_commutes_are_dropped(scenario1_rules):
    week = date(2026, 12, 14)
    pause = trip(date(2026, 12, 17), date(2026, 12, 18))  # Thu and Fri
    occs = expand_week(scenario1_rules, week, commute_minutes=30, pauses=[pause])
    shifts = [o.start for o in occs if o.category == EventCategory.WORK]
    assert shifts == [datetime(2026, 12, 16, 19)]
    commutes = [(o.start, o.end) for o in occs if o.category == EventCategory.COMMUTE]
    assert commutes == [
        (datetime(2026, 12, 16, 18, 30), datetime(2026, 12, 16, 19)),
        (datetime(2026, 12, 17, 7, 30), datetime(2026, 12, 17, 8)),
    ]


def test_overnight_shift_starting_the_day_before_a_pause_still_happens(scenario1_rules):
    # Wednesday's shift ends Thursday morning, the first paused day.
    occs = expand_week(scenario1_rules, date(2026, 12, 14),
                       pauses=[trip(date(2026, 12, 17), date(2026, 12, 20))])
    [wednesday] = occs
    assert wednesday.end == datetime(2026, 12, 17, 7, 30)


def test_the_day_after_a_pause_is_back_to_normal(scenario1_rules):
    pause = trip(date(2026, 12, 16), date(2026, 12, 17))  # Wed and Thu
    occs = expand_week(scenario1_rules, date(2026, 12, 14), pauses=[pause])
    assert [o.start for o in occs] == [datetime(2026, 12, 18, 19)]


def test_a_pause_only_touches_its_own_rules(scenario1_rules):
    # On week: the Saturday shift is not in the pause.
    pause = trip(date(2026, 12, 21), date(2026, 12, 27))
    occs = expand_week(scenario1_rules, date(2026, 12, 21), pauses=[pause])
    assert [o.rule_id for o in occs] == ["shift-sat"]
