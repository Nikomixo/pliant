"""Buffers without the solver: spans, matching, the model on its own, and
the report on hand-built schedules."""

from datetime import date

from ortools.sat.python import cp_model

from app.solver.buffers import add_buffer, buffer_report, fixed_spans, movable_spans, schedule_spans
from app.solver.goals import WEEK_MINUTES, WEEK_SLOTS, add_session_goal
from app.core.schema import SLOT_MINUTES, Buffer, EventCategory, EventMatch, SessionGoal

WEEK = date(2026, 12, 14)
HOUR = 60
WORK, COMMUTE = EventCategory.WORK, EventCategory.COMMUTE
EXERCISE, SLEEP = EventCategory.EXERCISE, EventCategory.SLEEP

# Monday's 7:00 PM to 7:30 AM shift with a 15-minute commute each way.
SHIFT = [
    ("shift:commute", COMMUTE, 18 * HOUR + 45, 19 * HOUR),
    ("shift", WORK, 19 * HOUR, 31 * HOUR + 30),
    ("shift:commute", COMMUTE, 31 * HOUR + 30, 31 * HOUR + 45),
]
ONE_SESSION = SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=1,
                          session_minutes=60)


def buffer(first=None, then=None, minutes=30, **kw) -> Buffer:
    def side(value):
        if value is None:
            return None
        if isinstance(value, EventCategory):
            return EventMatch(category=value)
        return EventMatch(rule_id=value)
    return Buffer(id="buffer", minutes=minutes, first=side(first), then=side(then), **kw)


# --- Spans ------------------------------------------------------------------

def test_a_shift_and_its_commutes_are_one_span():
    [span] = fixed_spans(SHIFT)
    assert (span.start, span.end) == (18 * HOUR + 45, 31 * HOUR + 45)
    assert span.rule_ids == {"shift"}
    assert span.categories == {WORK, COMMUTE}


def test_events_back_to_back_stay_separate_spans():
    items = [("doctor", EventCategory.APPOINTMENT, 16 * HOUR, 17 * HOUR),
             ("games", EventCategory.APPOINTMENT, 17 * HOUR, 21 * HOUR)]
    assert len(fixed_spans(items)) == 2
    sessions = [("exercise", EXERCISE, 0, HOUR), ("exercise", EXERCISE, HOUR, 2 * HOUR)]
    assert len(schedule_spans(sessions, fixed_ids=set())) == 2


# --- On a bare model ----------------------------------------------------------

def solve_one_session(rule: Buffer, first_slot: int, last_slot: int, direction: str) -> int:
    """The earliest or latest start (minutes) of one session that may only
    start in slots first_slot..last_slot, with `rule` as a hard rule."""
    model = cp_model.CpModel()
    blocked = [(0, first_slot), (last_slot + 1, WEEK_SLOTS)]
    parts = add_session_goal(model, ONE_SESSION, blocked)
    fixed = [model.new_fixed_size_interval_var(start, end - start, f"fixed_{i}")
             for i, (_, _, start, end) in enumerate(SHIFT)]
    model.add_no_overlap([*fixed, *parts.intervals])
    penalty = add_buffer(model, rule, fixed_spans(SHIFT) + movable_spans(parts.placements)).penalty
    model.add(penalty == 0)
    start = parts.placements[0].start_minutes
    model.minimize(start) if direction == "earliest" else model.maximize(start)
    solver = cp_model.CpSolver()
    assert solver.solve(model) == cp_model.OPTIMAL
    return solver.value(start)


def slot(minutes: int) -> int:
    return minutes // SLOT_MINUTES


def test_after_work_counts_from_getting_home():
    # Home at 7:45 AM (shift ends 7:30, 15-minute commute), so 8:15 AM at the
    # earliest, not 8:00 AM.
    start = solve_one_session(buffer(first=WORK, then=EXERCISE),
                              slot(31 * HOUR + 45), slot(36 * HOUR), "earliest")
    assert start == 32 * HOUR + 15


def test_before_work_counts_to_the_start_of_the_commute():
    # The commute to work starts at 6:45 PM, so the session must end by
    # 6:15 PM and start by 5:15 PM, not 5:30 PM.
    start = solve_one_session(buffer(first=EXERCISE, then=WORK),
                              slot(17 * HOUR), slot(17 * HOUR + 45), "latest")
    assert start == 17 * HOUR + 15


def test_the_penalty_is_the_minutes_short():
    model = cp_model.CpModel()
    parts = add_session_goal(model, ONE_SESSION)
    spans = fixed_spans(SHIFT) + movable_spans(parts.placements)
    penalty = add_buffer(model, buffer(first=WORK, then=EXERCISE), spans).penalty
    model.add(parts.placements[0].start_minutes == 31 * HOUR + 45)  # right after getting home
    model.minimize(penalty)
    solver = cp_model.CpSolver()
    assert solver.solve(model) == cp_model.OPTIMAL
    assert solver.value(penalty) == 30


def test_a_buffer_never_applies_between_a_shift_and_its_own_commute():
    model = cp_model.CpModel()
    penalty = add_buffer(model, buffer(first=WORK), fixed_spans(SHIFT)).penalty
    assert penalty == 0  # nothing to keep apart: the shift is one span


# --- The report ----------------------------------------------------------------

def test_a_kept_buffer_has_no_report():
    items = [*SHIFT, ("exercise", EXERCISE, 32 * HOUR + 15, 33 * HOUR + 15)]
    spans = schedule_spans(items, fixed_ids={"shift"})
    assert buffer_report(buffer(first=WORK, then=EXERCISE), spans, WEEK, WEEK_MINUTES) is None


def test_a_short_buffer_is_reported_with_both_sides():
    items = [*SHIFT, ("exercise", EXERCISE, 31 * HOUR + 45, 32 * HOUR + 45)]
    spans = schedule_spans(items, fixed_ids={"shift"})
    report = buffer_report(buffer(first=WORK, then=EXERCISE), spans, WEEK, WEEK_MINUTES)
    assert report.conflicts_with == ("shift", "exercise")
    assert "only 0 of 30 minutes between shift (ends Tue 07:45) and exercise" in report.reason
    assert "both fixed" not in report.reason


def test_two_fixed_events_too_close_say_so():
    items = [*SHIFT, ("dentist", EventCategory.APPOINTMENT, 32 * HOUR, 33 * HOUR)]
    spans = schedule_spans(items, fixed_ids={"shift", "dentist"})
    report = buffer_report(buffer(first=WORK, minutes=60), spans, WEEK, WEEK_MINUTES)
    assert report.conflicts_with == ("shift", "dentist")
    assert "only 15 of 60 minutes" in report.reason
    assert "both fixed" in report.reason


def test_a_wind_down_before_sleep_covers_any_event():
    items = [("games", EventCategory.APPOINTMENT, 17 * HOUR, 21 * HOUR),
             ("sleep", SLEEP, 21 * HOUR, 29 * HOUR)]
    spans = schedule_spans(items, fixed_ids={"games"})
    report = buffer_report(buffer(then=SLEEP), spans, WEEK, WEEK_MINUTES)
    assert report.conflicts_with == ("games", "sleep")
