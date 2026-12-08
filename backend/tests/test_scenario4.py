"""Reference scenario 4: a doctor's appointment next Tuesday at 10 AM.

The week re-balances and the change is explained. The first schedule for
the week is solved, then the appointment is added and the week is solved
again with the first schedule as `previous`. Only what the appointment
forces may change, and every change says why.

Tests check behavior, never the exchange rates in config.MOVE_COST.
"""

from datetime import date, datetime, time, timedelta

import pytest

from app.solver.changes import REBALANCED
from app.core.recurrence import to_minutes
from app.core.schema import (
    EventCategory,
    Facts,
    FixedEvent,
    Recurrence,
    ScheduledEvent,
    ScheduleResult,
    SessionGoal,
    SleepRhythmRule,
    SleepRule,
    Weekday,
)
from app.solver.solver import solve_week, spacing_score
from conftest import ANCHOR_WEEK, THIS_SATURDAY, shift

# Every test here solves weeks (in its fixtures or itself), so the whole
# module is slow. Quick runs skip it: pytest -m "not slow".
pytestmark = pytest.mark.slow

WEEK = date(2026, 12, 14)  # "next week": no Saturday shift
TUESDAY = date(2026, 12, 15)
WEEK_BEGIN = datetime.combine(WEEK, time.min)
COMMUTE = Facts(commute_minutes=30)
SOLVED = {"optimal", "feasible"}


@pytest.fixture
def rules():
    return [
        shift("shift-weekly", Recurrence(weekdays={Weekday.WED, Weekday.THU, Weekday.FRI})),
        shift("shift-sat", Recurrence(weekdays={Weekday.SAT}, interval_weeks=2, anchor=THIS_SATURDAY)),
        SleepRule(id="sleep", min_minutes=360, target_minutes=480),
        SleepRhythmRule(id="rhythm"),
        SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4, session_minutes=60),
    ]


@pytest.fixture
def doctor():
    return FixedEvent(
        id="doctor",
        title="Doctor",
        category=EventCategory.APPOINTMENT,
        start_time=time(10),
        end_time=time(11),
        recurrence=Recurrence.once(TUESDAY),
    )


@pytest.fixture
def before(rules):
    return solve_week(rules, WEEK, COMMUTE)


@pytest.fixture
def after(rules, doctor, before):
    return solve_week([*rules, doctor], WEEK, COMMUTE, previous=before)


def in_week(result, category=None):
    return [
        e for e in result.events
        if e.start >= WEEK_BEGIN and (category is None or e.category == category)
    ]


def overlaps(event, start, end) -> bool:
    return event.start < end and start < event.end


def leads_to(change, rule_id, changes) -> bool:
    """True if following `caused_by` from this change reaches `rule_id`."""
    by_rule = {c.rule_id: c for c in changes}
    seen, todo = set(), list(change.caused_by)
    while todo:
        cause = todo.pop()
        if cause == rule_id:
            return True
        if cause not in seen and cause in by_rule:
            seen.add(cause)
            todo.extend(by_rule[cause].caused_by)
    return False


def assert_causes_are_real(result):
    """Every cause named on a moved or resized event overlaps its old slot."""
    for change in result.changes:
        if change.kind not in ("moved", "resized"):
            continue
        for cause in change.caused_by:
            assert any(
                e.rule_id == cause and overlaps(e, change.before_start, change.before_end)
                for e in result.events
            ), f"{change.rule_id}: {cause} does not overlap the old slot"


# --- The appointment ----------------------------------------------------------

def test_both_schedules_solve_and_know_their_week(before, after):
    assert before.status in SOLVED and after.status in SOLVED
    assert before.week_start == after.week_start == WEEK
    assert before.changes == ()  # nothing to compare the first schedule to


def test_only_what_the_appointment_forces_changes(after):
    assert any(c.kind == "added" and c.rule_id == "doctor" for c in after.changes)
    for change in after.changes:
        if change.rule_id != "doctor":
            assert leads_to(change, "doctor", after.changes), change


def test_only_tuesdays_sleep_moves(before, after):
    [moved] = [c for c in after.changes if c.category == EventCategory.SLEEP]
    assert moved.before_start.date() == TUESDAY
    unchanged_before = [s for s in in_week(before, EventCategory.SLEEP) if s.start != moved.before_start]
    unchanged_after = [s for s in in_week(after, EventCategory.SLEEP) if s.start != moved.after_start]
    assert unchanged_before == unchanged_after


def test_every_sleep_is_still_full_length(after):
    for sleep in in_week(after, EventCategory.SLEEP):
        assert sleep.end - sleep.start == timedelta(hours=8)


def test_tuesdays_sleep_change_names_the_doctor(after):
    [moved] = [c for c in after.changes if c.category == EventCategory.SLEEP]
    assert moved.caused_by == ("doctor",)
    assert "Doctor" in moved.reason


def test_causes_named_overlap_the_old_slot(after):
    assert_causes_are_real(after)


def test_sleep_never_overlaps_the_appointment(after):
    [visit] = [e for e in after.events if e.rule_id == "doctor"]
    assert visit.start == datetime(2026, 12, 15, 10)
    for sleep in after.events:
        if sleep.category == EventCategory.SLEEP:
            assert not overlaps(sleep, visit.start, visit.end)


# --- Cancelling it and solving again --------------------------------------------

def test_cancelled_appointment_brings_tuesday_back_into_rhythm(rules, before, after):
    cancelled = solve_week(rules, WEEK, COMMUTE, previous=after)
    bedtimes = {s.start.time() for s in in_week(cancelled, EventCategory.SLEEP)}
    assert len(bedtimes) == 1
    assert in_week(cancelled) == in_week(before)

    [removed] = [c for c in cancelled.changes if c.rule_id == "doctor"]
    assert removed.kind == "removed"
    assert "deleted" in removed.reason
    assert_causes_are_real(cancelled)


def test_solving_again_without_changes_changes_nothing(rules, before):
    again = solve_week(rules, WEEK, COMMUTE, previous=before)
    assert again.changes == ()
    assert again.events == before.events


def test_a_tiny_improvement_is_not_worth_a_move(rules, before):
    # Push one session 15 minutes off its best spot. Moving it back would
    # barely improve the spacing, so it stays where the user has it.
    first = in_week(before, EventCategory.EXERCISE)[0]
    nudged = first.model_copy(update={
        "start": first.start + timedelta(minutes=15), "end": first.end + timedelta(minutes=15),
    })
    events = tuple(nudged if e == first else e for e in before.events)
    previous = before.model_copy(update={"events": events})

    result = solve_week(rules, WEEK, COMMUTE, previous=previous)
    assert result.changes == ()
    assert nudged in result.events


# --- Re-balancing that is worth it ----------------------------------------------

def clustered_previous(before) -> ScheduleResult:
    """`before`, but with all four sessions back to back on Monday evening."""
    monday_evening = datetime(2026, 12, 14, 18)
    sessions = tuple(
        ScheduledEvent(
            rule_id="exercise", title="Exercise", category=EventCategory.EXERCISE,
            start=monday_evening + timedelta(hours=i),
            end=monday_evening + timedelta(hours=i + 1),
        )
        for i in range(4)
    )
    others = tuple(e for e in before.events if e.category != EventCategory.EXERCISE)
    return before.model_copy(update={"events": others + sessions})


def test_badly_clustered_sessions_are_spread_out(rules, before):
    previous = clustered_previous(before)
    result = solve_week(rules, WEEK, COMMUTE, previous=previous)

    def score(schedule):
        return spacing_score([to_minutes(e.start, WEEK) for e in in_week(schedule, EventCategory.EXERCISE)])

    assert score(result) < score(previous)
    moved = [c for c in result.changes if c.rule_id == "exercise"]
    assert moved
    # Nothing new pushed them: they moved for spacing (or made room for
    # each other), and the change says so.
    assert all(c.caused_by in ((), ("exercise",)) for c in moved)
    assert any(c.reason == REBALANCED for c in moved)
    assert not [c for c in result.changes if c.category == EventCategory.SLEEP]
    assert_causes_are_real(result)


# --- The previous schedule must fit ------------------------------------------------

def test_previous_schedule_for_another_week_is_refused(rules, before):
    with pytest.raises(ValueError, match="week"):
        solve_week(rules, ANCHOR_WEEK, COMMUTE, previous=before)


def test_previous_schedule_without_a_week_is_refused(rules, before):
    with pytest.raises(ValueError, match="week"):
        solve_week(rules, WEEK, COMMUTE, previous=before.model_copy(update={"week_start": None}))


def test_same_input_gives_the_same_result(rules, doctor, before):
    first = solve_week([*rules, doctor], WEEK, COMMUTE, previous=before)
    second = solve_week([*rules, doctor], WEEK, COMMUTE, previous=before)
    assert first == second
