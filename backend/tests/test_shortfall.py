"""Time accounting and reason text for a goal that only partly fits: no solver."""

from datetime import date, datetime

from app.solver.goals import DAY_SLOTS
from app.core.recurrence import Occurrence
from app.core.schema import EventCategory, Importance, SessionGoal, SleepRule
from app.solver.shortfall import count_reason, largest_first, time_taken

WEEK = date(2026, 12, 21)
SLEEP = SleepRule(id="sleep", min_minutes=360, target_minutes=480)
GOAL = SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=7, session_minutes=720)


def occurrence(rule_id, start, end, category=EventCategory.WORK):
    return Occurrence(rule_id, rule_id, category, start, end)


SHIFT = occurrence("shift", datetime(2026, 12, 23, 19), datetime(2026, 12, 24, 7, 30))
COMMUTE = occurrence("shift:commute", datetime(2026, 12, 23, 18, 30), datetime(2026, 12, 23, 19),
                     EventCategory.COMMUTE)


def test_commutes_count_under_their_shift_and_sleep_counts_its_minimum():
    taken = time_taken([SHIFT, COMMUTE], WEEK, [SLEEP])
    assert taken == {"shift": 13 * 60, "sleep": 7 * 6 * 60}
    assert largest_first(taken) == ("sleep", "shift")


def test_a_must_sleep_counts_its_target():
    must = SLEEP.model_copy(update={"importance": Importance.MUST})
    assert time_taken([], WEEK, [must]) == {"sleep": 7 * 8 * 60}


def test_paused_days_are_left_out():
    # Wednesday blocked: the evening commute and shift start disappear,
    # the part of the shift on Thursday stays; sleep counts six days.
    wednesday = [(2 * DAY_SLOTS, 3 * DAY_SLOTS)]
    taken = time_taken([SHIFT, COMMUTE], WEEK, [SLEEP], wednesday)
    assert taken == {"shift": 7 * 60 + 30, "sleep": 6 * 6 * 60}


def test_reason_tells_too_little_time_from_short_gaps():
    plenty = {"shift": 10 * 60}
    assert "they need 84 h" in count_reason(GOAL, 7, 4, {"sleep": 100 * 60}, ())
    assert "in gaps shorter than a 720-minute session" in count_reason(GOAL, 7, 4, plenty, ())
    assert count_reason(GOAL, 7, 4, plenty, ()).startswith("only 4 of 7 sessions fit")
