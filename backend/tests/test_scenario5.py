"""Reference scenario 5: "I'm starting work two hours late today."

Only the start moves: the shift becomes 9:00 PM to 7:30 AM, and the end
time and the commute home stay unchanged. Sleep stays at least 6 hours, and
unrelated events do not change. "Today" is Wed 2026-12-16. The week is
solved once, then again with an Override and the first schedule as
`previous`, optionally as of a current time (`frozen_before`).
"""

from datetime import date, datetime, time, timedelta

import pytest

from app.core.schema import (
    EventCategory,
    Facts,
    FixedEvent,
    Override,
    Recurrence,
    SessionGoal,
    SleepRhythmRule,
    SleepRule,
    Weekday,
)
from app.solver.solver import solve_week
from conftest import THIS_SATURDAY, shift
from test_scenario4 import leads_to, overlaps

WEEK = date(2026, 12, 14)  # off week: no Saturday shift
WEDNESDAY = date(2026, 12, 16)
SATURDAY_WEEK = date(2026, 12, 21)  # on week: Saturday shift on 2026-12-26
COMMUTE = Facts(commute_minutes=30)
SOLVED = {"optimal", "feasible"}
SIX_HOURS = timedelta(hours=6)
LATE_SHIFT = (datetime(2026, 12, 16, 21), datetime(2026, 12, 17, 7, 30))


@pytest.fixture
def rules():
    return [
        shift("shift-weekly", Recurrence(weekdays={Weekday.WED, Weekday.THU, Weekday.FRI})),
        shift("shift-sat", Recurrence(weekdays={Weekday.SAT}, interval_weeks=2, anchor=THIS_SATURDAY)),
        SleepRule(id="sleep", min_minutes=360, target_minutes=480),
        SleepRhythmRule(id="rhythm"),
        SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4, session_minutes=60),
    ]


def override(start, end=None, day=WEDNESDAY, rule_id="shift-weekly", override_id="late-start"):
    return Override(id=override_id, rule_id=rule_id, date=day, start_time=start, end_time=end)


LATE = override(time(21))  # start only, as the user said it


@pytest.fixture
def before(rules):
    return solve_week(rules, WEEK, COMMUTE)


@pytest.fixture
def after(rules, before):
    return solve_week([*rules, LATE], WEEK, COMMUTE, previous=before)


def of(result, category, rule_id=None):
    return [
        e for e in result.events
        if e.category == category and (rule_id is None or e.rule_id == rule_id)
    ]


def slots(events):
    return [(e.start, e.end) for e in events]


def assert_causes_are_real(result):
    """Every cause named on a moved sleep or session overlaps its old slot.

    Fixed events (shifts, commutes) name their override instead, which is
    checked separately.
    """
    for change in result.changes:
        if change.category not in (EventCategory.SLEEP, EventCategory.EXERCISE):
            continue
        for cause in change.caused_by:
            assert any(
                e.rule_id.removesuffix(":commute") == cause
                and overlaps(e, change.before_start, change.before_end)
                for e in result.events
            ), f"{change.rule_id}: {cause} does not overlap the old slot"


# --- The late start: start only -------------------------------------------------

@pytest.mark.slow
def test_wednesday_shift_starts_two_hours_late_and_ends_as_usual(after):
    assert after.status in SOLVED
    shifts = of(after, EventCategory.WORK)
    assert slots(shifts) == [
        LATE_SHIFT,
        (datetime(2026, 12, 17, 19), datetime(2026, 12, 18, 7, 30)),
        (datetime(2026, 12, 18, 19), datetime(2026, 12, 19, 7, 30)),
    ]
    assert [e.override_id for e in shifts] == ["late-start", None, None]


@pytest.mark.slow
def test_only_the_commute_before_the_shift_moves(after):
    trips = [e for e in of(after, EventCategory.COMMUTE) if e.start.date() in (WEDNESDAY, date(2026, 12, 17))]
    assert (datetime(2026, 12, 16, 20, 30), datetime(2026, 12, 16, 21)) in slots(trips)
    assert (datetime(2026, 12, 17, 7, 30), datetime(2026, 12, 17, 8)) in slots(trips)  # home: unchanged


@pytest.mark.slow
def test_the_changes_are_the_shift_and_its_commute_before(after):
    changes = [(c.kind, c.rule_id, c.before_start, c.after_start, c.caused_by) for c in after.changes]
    assert changes == [
        ("moved", "shift-weekly:commute", datetime(2026, 12, 16, 18, 30),
         datetime(2026, 12, 16, 20, 30), ("late-start",)),
        ("moved", "shift-weekly", datetime(2026, 12, 16, 19), datetime(2026, 12, 16, 21),
         ("late-start",)),
    ]


@pytest.mark.slow
def test_everything_after_the_shift_is_identical(before, after):
    shift_end = LATE_SHIFT[1]
    later_before = [e for e in before.events if e.start >= shift_end]
    later_after = [e for e in after.events if e.start >= shift_end]
    assert later_before == later_after
    thursday_sleep = [s for s in of(after, EventCategory.SLEEP) if s.start.date() == date(2026, 12, 17)]
    assert thursday_sleep == [s for s in of(before, EventCategory.SLEEP) if s.start.date() == date(2026, 12, 17)]


@pytest.mark.slow
def test_sleep_stays_at_least_six_hours(after):
    for sleep in of(after, EventCategory.SLEEP):
        assert sleep.end - sleep.start >= SIX_HOURS


def test_the_change_is_only_for_that_day(rules):
    next_week = solve_week([*rules, LATE], WEEK + timedelta(weeks=1), COMMUTE)
    wednesday_shift = of(next_week, EventCategory.WORK)[0]
    assert wednesday_shift.start == datetime(2026, 12, 23, 19)
    assert all(e.override_id is None for e in next_week.events)


# --- An override that moves start and end -----------------------------------------

@pytest.mark.slow
def test_moving_start_and_end_pushes_thursdays_sleep(rules, before):
    both = override(time(21), time(9, 30))
    result = solve_week([*rules, both], WEEK, COMMUTE, previous=before)
    assert result.status in SOLVED

    [late] = [e for e in of(result, EventCategory.WORK) if e.override_id]
    assert (late.start, late.end) == (datetime(2026, 12, 16, 21), datetime(2026, 12, 17, 9, 30))
    assert (datetime(2026, 12, 17, 9, 30), datetime(2026, 12, 17, 10)) in slots(of(result, EventCategory.COMMUTE))

    [sleep_change] = [c for c in result.changes if c.category == EventCategory.SLEEP]
    assert sleep_change.before_start.date() == date(2026, 12, 17)
    assert sleep_change.caused_by == ("shift-weekly",)
    for change in result.changes:
        assert leads_to(change, "late-start", result.changes), change
    for sleep in of(result, EventCategory.SLEEP):
        assert sleep.end - sleep.start >= SIX_HOURS
    assert_causes_are_real(result)


# --- As of a current time ---------------------------------------------------------

WEDNESDAY_6PM = datetime(2026, 12, 16, 18)


@pytest.mark.slow
def test_late_start_at_six_pm_changes_nothing_before_six_pm(rules, before):
    result = solve_week([*rules, LATE], WEEK, COMMUTE, previous=before, frozen_before=WEDNESDAY_6PM)
    assert result.status in SOLVED
    started = [e for e in before.events if e.start < WEDNESDAY_6PM]
    assert started == [e for e in result.events if e.start < WEDNESDAY_6PM]
    for change in result.changes:
        assert change.before_start is None or change.before_start >= WEDNESDAY_6PM
        assert change.after_start is None or change.after_start >= WEDNESDAY_6PM
    assert_causes_are_real(result)


@pytest.mark.slow
def test_frozen_past_also_holds_when_later_events_must_move(rules, before):
    # Start and end both move, so Thursday's sleep must move; the past still holds.
    both = override(time(21), time(9, 30))
    result = solve_week([*rules, both], WEEK, COMMUTE, previous=before, frozen_before=WEDNESDAY_6PM)
    assert result.status in SOLVED
    assert [e for e in before.events if e.start < WEDNESDAY_6PM] == [
        e for e in result.events if e.start < WEDNESDAY_6PM
    ]
    assert any(c.category == EventCategory.SLEEP for c in result.changes)
    assert_causes_are_real(result)


@pytest.mark.slow
def test_an_event_in_progress_is_neither_moved_nor_cut(rules, before):
    # Wednesday's sleep is under way at noon in the first schedule.
    noon = datetime(2026, 12, 16, 12)
    [in_progress] = [s for s in of(before, EventCategory.SLEEP) if s.start < noon < s.end]
    both = override(time(21), time(9, 30))
    result = solve_week([*rules, both], WEEK, COMMUTE, previous=before, frozen_before=noon)
    assert in_progress in result.events


def test_override_of_a_shift_already_under_way_is_refused(rules, before):
    with pytest.raises(ValueError, match="already started"):
        solve_week([*rules, LATE], WEEK, COMMUTE, previous=before,
                   frozen_before=datetime(2026, 12, 16, 20))


def test_override_moving_a_start_into_the_past_is_refused(rules, before):
    early = override(time(17))
    with pytest.raises(ValueError, match="already started"):
        solve_week([*rules, early], WEEK, COMMUTE, previous=before, frozen_before=WEDNESDAY_6PM)


@pytest.mark.slow
def test_an_override_already_in_the_schedule_is_fine_once_under_way(rules, after):
    # Re-solving Thursday morning, with the late start already planned.
    thursday_8am = datetime(2026, 12, 17, 8)
    again = solve_week([*rules, LATE], WEEK, COMMUTE, previous=after, frozen_before=thursday_8am)
    assert again.changes == ()


def test_frozen_before_needs_a_previous_schedule(rules):
    with pytest.raises(ValueError, match="previous"):
        solve_week(rules, WEEK, COMMUTE, frozen_before=WEDNESDAY_6PM)


# --- The biweekly Saturday shift ----------------------------------------------------

SAT_LATE = override(time(21), day=date(2026, 12, 26), rule_id="shift-sat", override_id="sat-late")


def test_override_on_an_on_week_saturday(rules):
    before = solve_week(rules, SATURDAY_WEEK, COMMUTE)
    result = solve_week([*rules, SAT_LATE], SATURDAY_WEEK, COMMUTE, previous=before)
    assert result.status in SOLVED

    [saturday] = of(result, EventCategory.WORK, "shift-sat")
    # Still ends Sunday morning, the last day of the week.
    assert (saturday.start, saturday.end) == (datetime(2026, 12, 26, 21), datetime(2026, 12, 27, 7, 30))
    assert saturday.override_id == "sat-late"
    trips = of(result, EventCategory.COMMUTE, "shift-sat:commute")
    assert slots(trips) == [
        (datetime(2026, 12, 26, 20, 30), datetime(2026, 12, 26, 21)),
        (datetime(2026, 12, 27, 7, 30), datetime(2026, 12, 27, 8)),
    ]

    # Only the shift and its trip to work change. Sunday's sleep, which wraps
    # into the week loop, is untouched and stays clear of the shift.
    assert {c.rule_id for c in result.changes} == {"shift-sat", "shift-sat:commute"}
    assert len(result.changes) == 2
    for sleep in of(result, EventCategory.SLEEP):
        assert sleep.end - sleep.start >= SIX_HOURS
        for busy in [saturday, *trips]:
            assert not overlaps(sleep, busy.start, busy.end)


def test_saturday_override_does_not_leak_into_the_next_week(rules):
    result = solve_week([*rules, SAT_LATE], SATURDAY_WEEK + timedelta(weeks=1), COMMUTE)
    assert all(e.override_id is None for e in result.events)


def test_override_on_an_off_week_saturday_is_refused(rules):
    off_saturday = override(time(21), day=date(2026, 12, 19), rule_id="shift-sat")
    with pytest.raises(ValueError, match="does not happen"):
        solve_week([*rules, off_saturday], WEEK, COMMUTE)


# --- Other bad overrides ------------------------------------------------------------

def test_override_of_an_unknown_rule_is_refused(rules):
    with pytest.raises(ValueError, match="no rule"):
        solve_week([*rules, override(time(21), rule_id="gym")], WEEK, COMMUTE)


def test_override_of_a_goal_is_refused(rules):
    with pytest.raises(ValueError, match="not a fixed event"):
        solve_week([*rules, override(time(21), rule_id="sleep")], WEEK, COMMUTE)


def test_two_overrides_for_one_shift_are_refused(rules):
    second = override(time(22), override_id="later-still")
    with pytest.raises(ValueError, match="already has an override"):
        solve_week([*rules, LATE, second], WEEK, COMMUTE)


def test_start_only_override_on_the_end_time_is_refused(rules):
    # 07:30 to the usual 07:30 end: 0 or 24 hours, so it is refused.
    with pytest.raises(ValueError, match="equals the end"):
        solve_week([*rules, override(time(7, 30))], WEEK, COMMUTE)


def test_override_that_clashes_is_reported_as_a_conflict(rules):
    doctor = FixedEvent(
        id="doctor", title="Doctor", category=EventCategory.APPOINTMENT,
        start_time=time(16), end_time=time(17), recurrence=Recurrence.once(WEDNESDAY),
    )
    early = override(time(15))
    result = solve_week([*rules, doctor, early], WEEK, COMMUTE)
    assert result.status == "infeasible"
    assert any(set(c.rule_ids) == {"late-start", "doctor"} for c in result.conflicts)


@pytest.mark.slow
def test_same_input_gives_the_same_result(rules, before):
    first = solve_week([*rules, LATE], WEEK, COMMUTE, previous=before, frozen_before=WEDNESDAY_6PM)
    second = solve_week([*rules, LATE], WEEK, COMMUTE, previous=before, frozen_before=WEDNESDAY_6PM)
    assert first == second
