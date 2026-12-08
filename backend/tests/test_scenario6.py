"""Reference scenario 6: "Next week I'm out of town."

Normal rules pause for those dates and return afterward. "Today" is Tue
2026-12-08, so next week is Mon 2026-12-14 to Sun 2026-12-20 (an off week:
no Saturday shift). The pause lists its rules explicitly; sleep and rhythm
are never paused.
"""

from datetime import date, datetime, time, timedelta

import pytest

from app.core.schema import (
    EventCategory,
    Facts,
    FixedEvent,
    Override,
    Pause,
    Recurrence,
    SessionGoal,
    SleepRhythmRule,
    SleepRule,
    Weekday,
)
from app.solver.solver import solve_week
from conftest import THIS_SATURDAY, shift

WEEK = date(2026, 12, 14)
CURRENT_WEEK = date(2026, 12, 7)
NEXT_WEEK = date(2026, 12, 21)  # on week: Saturday shift on 2026-12-26
COMMUTE = Facts(commute_minutes=30)
SOLVED = {"optimal", "feasible"}
AWAY = {"shift-weekly", "shift-sat", "exercise"}
TRIP = Pause(id="trip", rule_ids=AWAY, first_day=WEEK, last_day=date(2026, 12, 20))


@pytest.fixture
def rules():
    return [
        shift("shift-weekly", Recurrence(weekdays={Weekday.WED, Weekday.THU, Weekday.FRI})),
        shift("shift-sat", Recurrence(weekdays={Weekday.SAT}, interval_weeks=2, anchor=THIS_SATURDAY)),
        SleepRule(id="sleep", min_minutes=360, target_minutes=480),
        SleepRhythmRule(id="rhythm"),
        SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4, session_minutes=60),
    ]


def pause(first, last, rule_ids=AWAY, pause_id="trip", acknowledged=False):
    return Pause(id=pause_id, rule_ids=set(rule_ids), first_day=first, last_day=last,
                 acknowledged=acknowledged)


def in_week(result, category=None):
    """Events starting inside the week (not the carried-in end of last week)."""
    begin = datetime.combine(result.week_start, time.min)
    return [
        e for e in result.events
        if e.start >= begin and (category is None or e.category == category)
    ]


def solve(rules, week=WEEK, **kwargs):
    result = solve_week(rules, week, COMMUTE, **kwargs)
    assert result.status in SOLVED
    return result


def starts_on(events, first, last):
    return [e for e in events if first <= e.start.date() <= last]


# --- The whole week away ------------------------------------------------------

@pytest.fixture
def before(rules):
    return solve(rules)


@pytest.fixture
def away(rules, before):
    return solve([*rules, TRIP], previous=before)


@pytest.mark.slow
def test_no_work_commute_or_exercise_while_away(away):
    for category in (EventCategory.WORK, EventCategory.COMMUTE, EventCategory.EXERCISE):
        assert in_week(away, category) == []


@pytest.mark.slow
def test_sleep_keeps_its_length_and_rhythm_while_away(away):
    sleeps = in_week(away, EventCategory.SLEEP)
    assert len(sleeps) == 7
    assert all(e.end - e.start == timedelta(hours=8) for e in sleeps)
    assert len({e.start.time() for e in sleeps}) == 1  # one bedtime, not flipped


@pytest.mark.slow
def test_every_paused_rule_is_reported(away):
    reports = {r.rule_id: r for r in away.paused}
    assert set(reports) == AWAY
    assert reports["exercise"].sessions == 0
    assert all((r.first_day, r.last_day) == (WEEK, date(2026, 12, 20)) for r in reports.values())
    assert all(r.pause_id == "trip" and r.warning is None for r in reports.values())


@pytest.mark.slow
def test_changes_are_exactly_the_paused_events(before, away):
    assert away.changes
    assert all(c.kind == "removed" and c.caused_by == ("trip",) for c in away.changes)
    removed = sorted((c.rule_id, c.before_start) for c in away.changes)
    expected = sorted(
        (e.rule_id, e.start) for e in in_week(before) if e.category != EventCategory.SLEEP
    )
    assert removed == expected


@pytest.mark.slow
def test_sleep_is_unchanged_by_the_trip(before, away):
    assert in_week(away, EventCategory.SLEEP) == in_week(before, EventCategory.SLEEP)


@pytest.mark.parametrize("week", [CURRENT_WEEK, NEXT_WEEK])
def test_rules_return_outside_the_pause(rules, week):
    with_trip = solve([*rules, TRIP], week)
    assert with_trip.events == solve(rules, week).events
    assert with_trip.paused == ()


def test_the_saturday_shift_is_back_the_week_after(rules):
    result = solve([*rules, TRIP], NEXT_WEEK)
    assert [e.start for e in result.events if e.rule_id == "shift-sat"] == [datetime(2026, 12, 26, 19)]


# --- Part of a week -------------------------------------------------------------

def test_partial_week_keeps_the_shift_before_the_pause(rules):
    result = solve([*rules, pause(date(2026, 12, 17), date(2026, 12, 19))])
    shifts = [(e.start, e.end) for e in in_week(result, EventCategory.WORK)]
    # Wednesday's overnight shift ends on Thursday, the first paused day.
    assert shifts == [(datetime(2026, 12, 16, 19), datetime(2026, 12, 17, 7, 30))]


def test_partial_week_scales_the_sessions_and_keeps_them_off_paused_days(rules):
    result = solve([*rules, pause(date(2026, 12, 17), date(2026, 12, 19))])
    sessions = in_week(result, EventCategory.EXERCISE)
    assert len(sessions) == 3
    assert starts_on(sessions, date(2026, 12, 17), date(2026, 12, 19)) == []
    [report] = [r for r in result.paused if r.rule_id == "exercise"]
    assert report.sessions == 3


@pytest.mark.slow
def test_a_pause_across_two_weeks_is_split_between_them(rules):
    spanning = pause(date(2026, 12, 18), date(2026, 12, 22))
    this_week = solve([*rules, spanning])
    next_week = solve([*rules, spanning], NEXT_WEEK)

    assert [e.start.day for e in in_week(this_week, EventCategory.WORK)] == [16, 17]
    assert [e.start.day for e in in_week(next_week, EventCategory.WORK)] == [23, 24, 25, 26]
    assert starts_on(in_week(next_week, EventCategory.EXERCISE), date(2026, 12, 21),
                     date(2026, 12, 22)) == []
    days = {r.rule_id: (r.first_day, r.last_day) for r in next_week.paused}
    assert days["shift-weekly"] == (date(2026, 12, 21), date(2026, 12, 22))


# --- "I'm not working today" ------------------------------------------------------

OFF_TODAY = pause(date(2026, 12, 16), date(2026, 12, 16), {"shift-weekly"}, "off-today")


@pytest.mark.slow
def test_not_working_today_removes_only_that_shift_and_its_commutes(rules, before):
    result = solve([*rules, OFF_TODAY], previous=before, frozen_before=datetime(2026, 12, 16, 12))
    assert sorted((c.rule_id, c.before_start) for c in result.changes) == [
        ("shift-weekly", datetime(2026, 12, 16, 19)),
        ("shift-weekly:commute", datetime(2026, 12, 16, 18, 30)),
        ("shift-weekly:commute", datetime(2026, 12, 17, 7, 30)),
    ]
    assert all(c.kind == "removed" and c.caused_by == ("off-today",) for c in result.changes)


def test_a_shift_that_already_started_cannot_be_paused(rules, before):
    with pytest.raises(ValueError, match="already started"):
        solve_week([*rules, OFF_TODAY], WEEK, COMMUTE, previous=before,
                   frozen_before=datetime(2026, 12, 16, 20))


@pytest.mark.slow
def test_a_pause_already_in_the_schedule_passes_later(rules, before):
    noon = solve([*rules, OFF_TODAY], previous=before, frozen_before=datetime(2026, 12, 16, 12))
    evening = solve([*rules, OFF_TODAY], previous=noon, frozen_before=datetime(2026, 12, 16, 20))
    assert evening.changes == ()


@pytest.mark.slow
def test_sessions_already_done_are_kept_when_the_rest_of_the_week_is_paused(rules, before):
    now = datetime(2026, 12, 18, 12)
    result = solve([*rules, pause(date(2026, 12, 18), date(2026, 12, 20))],
                   previous=before, frozen_before=now)
    done = [e for e in in_week(before, EventCategory.EXERCISE) if e.start < now]
    assert [e for e in in_week(result, EventCategory.EXERCISE) if e.start < now] == done
    assert starts_on(in_week(result, EventCategory.EXERCISE), now.date(), date(2026, 12, 20)) == []


# --- Protected rules and one-off events -----------------------------------------

MEDS = FixedEvent(
    id="meds", title="Medication", category=EventCategory.MEDICATION,
    start_time=time(8), end_time=time(8, 15), recurrence=Recurrence(weekdays=set(Weekday)),
)


def test_a_protected_rule_needs_the_users_confirmation(rules):
    unconfirmed = pause(WEEK, date(2026, 12, 20), AWAY | {"meds"})
    with pytest.raises(ValueError, match="protected"):
        solve_week([*rules, MEDS, unconfirmed], WEEK, COMMUTE)

    confirmed = pause(WEEK, date(2026, 12, 20), AWAY | {"meds"}, acknowledged=True)
    result = solve([*rules, MEDS, confirmed])
    assert in_week(result, EventCategory.MEDICATION) == []


def test_protected_rules_keep_going_when_not_listed(rules):
    result = solve([*rules, MEDS, TRIP])
    assert len(in_week(result, EventCategory.MEDICATION)) == 7


def test_pausing_a_one_off_appointment_warns_that_it_is_cancelled(rules):
    doctor = FixedEvent(
        id="doctor", title="Doctor", category=EventCategory.APPOINTMENT,
        start_time=time(10), end_time=time(11), recurrence=Recurrence.once(date(2026, 12, 15)),
    )
    result = solve([*rules, doctor, pause(WEEK, date(2026, 12, 20), AWAY | {"doctor"})])
    assert in_week(result, EventCategory.APPOINTMENT) == []
    [report] = [r for r in result.paused if r.rule_id == "doctor"]
    assert "cancelled, not postponed" in report.warning


# --- Bad pauses ------------------------------------------------------------------

@pytest.mark.parametrize("rule_id", ["sleep", "rhythm"])
def test_sleep_and_rhythm_cannot_be_paused(rules, rule_id):
    with pytest.raises(ValueError, match="never be paused"):
        solve_week([*rules, pause(WEEK, WEEK, {rule_id})], WEEK, COMMUTE)


def test_an_unknown_rule_cannot_be_paused(rules):
    with pytest.raises(ValueError, match="no rule 'gym'"):
        solve_week([*rules, pause(WEEK, WEEK, {"gym"})], WEEK, COMMUTE)


def test_an_override_on_a_paused_day_is_refused(rules):
    late = Override(id="late", rule_id="shift-weekly", date=date(2026, 12, 16), start_time=time(21))
    with pytest.raises(ValueError, match="paused"):
        solve_week([*rules, TRIP, late], WEEK, COMMUTE)


# --- Returning and repeating ---------------------------------------------------------

@pytest.mark.slow
def test_cancelling_the_trip_brings_everything_back(rules, away):
    back = solve(rules, previous=away)
    fresh = solve(rules)
    fixed = (EventCategory.WORK, EventCategory.COMMUTE)
    assert [e for e in back.events if e.category in fixed] == \
        [e for e in fresh.events if e.category in fixed]
    assert len(in_week(back, EventCategory.EXERCISE)) == 4
    assert {c.kind for c in back.changes} == {"added"}


@pytest.mark.slow
def test_same_input_gives_same_result(rules, before):
    first = solve([*rules, TRIP], previous=before)
    second = solve([*rules, TRIP], previous=before)
    assert first == second
