"""Pausability and pause checks on their own: no solver."""

from datetime import date, time

import pytest

from app.solver.pauses import (
    cancels_for_good,
    check_pauses,
    effective_pausability,
    paused_days,
    paused_reports,
    scaled_count,
)
from app.core.schema import (
    EventCategory,
    FixedEvent,
    Override,
    Pausability,
    Pause,
    Recurrence,
    SessionGoal,
    SleepRhythmRule,
    SleepRule,
    Weekday,
)
from conftest import shift

WEEK = date(2026, 12, 14)
SHIFT = shift("shift", Recurrence(weekdays={Weekday.WED, Weekday.THU, Weekday.FRI}))
EXERCISE = SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4, session_minutes=60)
SLEEP = SleepRule(id="sleep", min_minutes=360, target_minutes=480)
RHYTHM = SleepRhythmRule(id="rhythm")


def fixed(rule_id, category, pausable=None, recurrence=None):
    return FixedEvent(
        id=rule_id, title=rule_id.capitalize(), category=category,
        start_time=time(8), end_time=time(8, 15),
        recurrence=recurrence or Recurrence(weekdays=set(Weekday)), pausable=pausable,
    )


MEDS = fixed("meds", EventCategory.MEDICATION)
DOCTOR = fixed("doctor", EventCategory.APPOINTMENT, recurrence=Recurrence.once(date(2026, 12, 15)))


def pause(*rule_ids, first=date(2026, 12, 14), last=date(2026, 12, 20), acknowledged=False):
    return Pause(id="trip", rule_ids=set(rule_ids), first_day=first, last_day=last,
                 acknowledged=acknowledged)


# --- Pausability ------------------------------------------------------------

def test_category_defaults():
    assert effective_pausability(SHIFT) == Pausability.PAUSABLE
    assert effective_pausability(EXERCISE) == Pausability.PAUSABLE
    assert effective_pausability(DOCTOR) == Pausability.PAUSABLE
    assert effective_pausability(MEDS) == Pausability.PROTECTED


def test_sleep_and_rhythm_are_never_pausable():
    assert effective_pausability(SLEEP) == Pausability.NEVER
    assert effective_pausability(RHYTHM) == Pausability.NEVER


def test_a_rule_can_override_its_category_default():
    on_call = shift("on-call", Recurrence(weekdays={Weekday.MON})).model_copy(
        update={"pausable": Pausability.PROTECTED}
    )
    assert effective_pausability(on_call) == Pausability.PROTECTED
    assert effective_pausability(fixed("vitamins", EventCategory.MEDICATION, Pausability.PAUSABLE)) \
        == Pausability.PAUSABLE


def test_a_rule_cannot_loosen_a_never_category():
    nap = fixed("nap", EventCategory.SLEEP, Pausability.PAUSABLE)
    assert effective_pausability(nap) == Pausability.NEVER


def test_pauses_and_overrides_cannot_be_paused():
    assert effective_pausability(pause("shift")) == Pausability.NEVER


# --- check_pauses ------------------------------------------------------------

def test_pausable_rules_can_be_paused():
    check_pauses([SHIFT, EXERCISE, pause("shift", "exercise")])


def test_protected_rule_needs_acknowledgment():
    with pytest.raises(ValueError, match="protected"):
        check_pauses([MEDS, pause("meds")])
    check_pauses([MEDS, pause("meds", acknowledged=True)])


@pytest.mark.parametrize("target", [SLEEP, RHYTHM])
def test_sleep_and_rhythm_are_refused(target):
    with pytest.raises(ValueError, match="never be paused"):
        check_pauses([target, pause(target.id)])


def test_acknowledgment_does_not_unlock_never():
    with pytest.raises(ValueError, match="never be paused"):
        check_pauses([SLEEP, pause("sleep", acknowledged=True)])


def test_unknown_rule_is_refused():
    with pytest.raises(ValueError, match="no rule 'gym'"):
        check_pauses([pause("gym")])


def test_overrides_and_pauses_are_refused_as_targets():
    late = Override(id="late", rule_id="shift", date=date(2026, 12, 9), start_time=time(21))
    with pytest.raises(ValueError, match="never be paused"):
        check_pauses([SHIFT, late, pause("late")])
    other = Pause(id="other", rule_ids={"shift"}, first_day=WEEK, last_day=WEEK)
    with pytest.raises(ValueError, match="never be paused"):
        check_pauses([SHIFT, other, pause("other")])


def test_override_on_a_paused_day_is_refused():
    late = Override(id="late", rule_id="shift", date=date(2026, 12, 16), start_time=time(21))
    with pytest.raises(ValueError, match="paused on 2026-12-16"):
        check_pauses([SHIFT, late, pause("shift")])
    # The day after the pause is fine.
    later = late.model_copy(update={"date": date(2026, 12, 23)})
    check_pauses([SHIFT, later, pause("shift")])


# --- One week -----------------------------------------------------------------

def test_paused_days_are_clipped_to_the_week():
    spanning = pause("shift", first=date(2026, 12, 18), last=date(2026, 12, 22))
    assert paused_days([spanning], "shift", WEEK) == [date(2026, 12, 18), date(2026, 12, 19),
                                                       date(2026, 12, 20)]
    assert paused_days([spanning], "exercise", WEEK) == []


@pytest.mark.parametrize("days_paused, expected", [(0, 4), (1, 4), (3, 3), (6, 1), (7, 0)])
def test_session_count_scales_with_days_left_rounding_up(days_paused, expected):
    assert scaled_count(4, days_paused) == expected


def test_a_one_off_event_inside_the_pause_is_cancelled_for_good():
    assert cancels_for_good(DOCTOR, pause("doctor"))
    assert not cancels_for_good(SHIFT, pause("shift"))  # no end date: it comes back


def test_reports_warn_about_one_offs_and_give_session_counts():
    rules = [SHIFT, EXERCISE, DOCTOR, pause("shift", "exercise", "doctor")]
    reports = {r.rule_id: r for r in paused_reports(rules, WEEK, {"exercise": 0})}
    assert reports["exercise"].sessions == 0
    assert reports["shift"].sessions is None and reports["shift"].warning is None
    assert "cancelled, not postponed" in reports["doctor"].warning
    assert (reports["shift"].first_day, reports["shift"].last_day) == (WEEK, date(2026, 12, 20))


def test_no_reports_for_a_week_the_pause_does_not_touch():
    assert paused_reports([SHIFT, pause("shift")], date(2026, 12, 21), {}) == []
