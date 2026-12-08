"""Planning and changing weeks through the store (planner.py).

The reference scenarios run through the store instead of being solved by
hand: weeks are planned once, changes re-plan every week that has not ended,
and a change that cannot be planned saves nothing. "Today" is Tue 2026-12-08
and the weeks are those of 2026-12-14 (off week) and 2026-12-21 (Saturday
shift). Every test uses a temporary database.
"""

from datetime import date, datetime, time, timedelta

import pytest

from app.core.config import MAX_PLANNED_WEEKS
from app.store.planner import (
    InvalidChange,
    NotPlannable,
    StaleRevision,
    apply_change,
    canonical,
    commit_change,
    plan_week,
    prepare_change,
)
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
from app.store.storage import Store
from conftest import THIS_SATURDAY, shift
from test_scenario4 import leads_to

# Every test here solves weeks (in its fixtures or itself), so the whole
# module is slow. Quick runs skip it: pytest -m "not slow".
pytestmark = pytest.mark.slow

TODAY = datetime(2026, 12, 8, 12)
FIRST = date(2026, 12, 14)
SECOND = date(2026, 12, 21)
COMMUTE = Facts(commute_minutes=30)
SOLVED = {"optimal", "feasible"}


def base_rules():
    return [
        shift("shift-weekly", Recurrence(weekdays={Weekday.WED, Weekday.THU, Weekday.FRI})),
        shift("shift-sat", Recurrence(weekdays={Weekday.SAT}, interval_weeks=2, anchor=THIS_SATURDAY)),
        SleepRule(id="sleep", min_minutes=360, target_minutes=480),
        SleepRhythmRule(id="rhythm"),
        SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4, session_minutes=60),
    ]


def one_off(rule_id, day, start, end, category=EventCategory.APPOINTMENT):
    return FixedEvent(
        id=rule_id, title=rule_id.title(), category=category,
        start_time=start, end_time=end, recurrence=Recurrence.once(day),
    )


DOCTOR = one_off("doctor", date(2026, 12, 15), time(10), time(11))


@pytest.fixture
def store(tmp_path):
    with Store(tmp_path / "test.db") as s:
        yield s


@pytest.fixture
def planned(store):
    """The base rules stored, and both weeks planned as of today."""
    first = apply_change(store, TODAY, "base rules", add=base_rules(), facts=COMMUTE)
    assert first.committed and first.results == ()  # nothing planned yet
    for week in (FIRST, SECOND):
        outcome = plan_week(store, week, TODAY)
        assert outcome.committed and outcome.join_problems == ()
    return store


def current(store, week):
    return store.schedule(week).result


# --- Planning weeks ------------------------------------------------------------

def test_planned_weeks_follow_each_other(planned):
    first, second = current(planned, FIRST), current(planned, SECOND)
    assert first.status in SOLVED and second.status in SOLVED
    # The second week starts from the first, so it keeps the same usual
    # bedtime (milestone 8, finding 1). The fixture already checked the join.
    def bedtimes(result):
        return {e.start.time() for e in result.events if e.rule_id == "sleep"}
    assert bedtimes(first) == bedtimes(second) == {time(9)}


def test_a_week_is_planned_only_once_and_in_order(planned):
    with pytest.raises(ValueError, match="already planned"):
        plan_week(planned, FIRST, TODAY)
    with pytest.raises(ValueError, match="in order"):
        plan_week(planned, date(2026, 12, 7), TODAY)


def test_an_ended_week_cannot_be_planned(store):
    apply_change(store, TODAY, "base rules", add=base_rules(), facts=COMMUTE)
    with pytest.raises(ValueError, match="already ended"):
        plan_week(store, date(2026, 11, 30), TODAY)


def test_weeks_past_the_cap_are_refused(store):
    apply_change(store, TODAY, "base rules", add=base_rules(), facts=COMMUTE)
    this_monday = date(2026, 12, 7)
    too_far = this_monday + timedelta(weeks=MAX_PLANNED_WEEKS + 1)
    with pytest.raises(ValueError, match=f"more than {MAX_PLANNED_WEEKS} weeks ahead"):
        plan_week(store, too_far, TODAY)


def test_planning_needs_rules(store):
    with pytest.raises(ValueError, match="no rules"):
        plan_week(store, FIRST, TODAY)


# --- Scenario 4 through the store ------------------------------------------------

def test_doctor_moves_only_tuesdays_sleep_and_flows_into_next_week(planned):
    outcome = apply_change(planned, TODAY, "doctor on Tuesday", add=[DOCTOR])
    assert outcome.committed and outcome.join_problems == ()
    first, second = outcome.results
    assert (first.week_start, second.week_start) == (FIRST, SECOND)
    moved = [c for c in first.changes if c.kind in ("moved", "resized", "removed")]
    assert len(moved) == 1
    assert moved[0].rule_id == "sleep" and moved[0].before_start.date() == date(2026, 12, 15)
    assert leads_to(moved[0], "doctor", first.changes)
    # Version 1 of both weeks is still there, version 2 is current.
    assert planned.versions(FIRST) == [1, 2] and planned.versions(SECOND) == [1, 2]
    assert planned.schedule(FIRST, version=1).result.changes == ()
    assert planned.schedule(FIRST).revision == outcome.revision


# --- Scenario 5 through the store ------------------------------------------------

def test_late_start_keeps_the_past_as_stored(planned):
    now = datetime(2026, 12, 16, 12)  # Wednesday noon
    late = Override(id="late-start", rule_id="shift-weekly", date=date(2026, 12, 16), start_time=time(21))
    outcome = apply_change(planned, now, "starting two hours late", add=[late])
    assert outcome.committed
    old, new = planned.schedule(FIRST, version=1).result, current(planned, FIRST)
    assert [e for e in new.events if e.start < now] == [e for e in old.events if e.start < now]
    shift_today = [e for e in new.events if e.rule_id == "shift-weekly" and e.start.date() == date(2026, 12, 16)]
    assert [(e.start, e.end) for e in shift_today] == [(datetime(2026, 12, 16, 21), datetime(2026, 12, 17, 7, 30))]


# --- The past stays put ----------------------------------------------------------

def test_an_ended_week_is_not_replanned(planned):
    now = datetime(2026, 12, 22, 12)  # the first week has ended
    outcome = apply_change(planned, now, "quit the weekday job", remove=["shift-weekly"])
    assert outcome.committed and [r.week_start for r in outcome.results] == [SECOND]
    assert planned.versions(FIRST) == [1]
    assert any(e.rule_id == "shift-weekly" for e in current(planned, FIRST).events)
    later = [e for e in current(planned, SECOND).events if e.rule_id == "shift-weekly" and e.start >= now]
    assert later == []


# --- Refusals save nothing -------------------------------------------------------

def test_a_clash_is_refused_with_its_rules_and_dates(planned):
    before = planned.dump()
    clash = one_off("dentist", date(2026, 12, 16), time(20), time(21))  # during Wednesday's shift
    outcome = apply_change(planned, TODAY, "dentist", add=[clash])
    assert not outcome.committed and outcome.revision is None
    refusal = outcome.refusal
    assert refusal.week_start == FIRST and str(FIRST) in refusal.reason
    assert any(
        set(c.rule_ids) == {"dentist", "shift-weekly"}
        and c.overlap_start == datetime(2026, 12, 16, 20)
        and c.overlap_end == datetime(2026, 12, 16, 21)
        for c in refusal.conflicts
    )
    assert planned.dump() == before


def test_a_clash_in_a_later_week_refuses_the_whole_change(planned):
    before = planned.dump()
    clash = one_off("dentist", date(2026, 12, 23), time(20), time(21))  # second week
    outcome = apply_change(planned, TODAY, "dentist", add=[clash])
    assert not outcome.committed
    assert outcome.refusal.week_start == SECOND
    assert [r.week_start for r in outcome.results] == [FIRST]  # solved, but not saved
    assert planned.dump() == before


def test_a_week_the_solver_refuses_saves_nothing(planned):
    now = datetime(2026, 12, 16, 20)  # Wednesday's shift has started
    before = planned.dump()
    late = Override(id="late-start", rule_id="shift-weekly", date=date(2026, 12, 16), start_time=time(21))
    outcome = apply_change(planned, now, "too late to say", add=[late])
    assert not outcome.committed
    assert outcome.refusal.week_start == FIRST and "already started" in outcome.refusal.reason
    assert planned.dump() == before


def test_an_invalid_rule_set_raises_and_saves_nothing(planned):
    before = planned.dump()
    orphan = Override(id="x", rule_id="no-such-rule", date=date(2026, 12, 16), start_time=time(21))
    with pytest.raises(ValueError, match="no-such-rule"):
        apply_change(planned, TODAY, "bad", add=[orphan])
    with pytest.raises(ValueError, match="no such rule"):
        apply_change(planned, TODAY, "bad", remove=["no-such-rule"])
    assert planned.dump() == before


# --- Rules and facts -------------------------------------------------------------

def test_an_added_rule_with_an_existing_id_replaces_it(planned):
    five = SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=5, session_minutes=60)
    outcome = apply_change(planned, TODAY, "five sessions", add=[five])
    assert outcome.committed
    assert [r for r in planned.rules() if r.id == "exercise"] == [five]
    sessions = [e for e in current(planned, FIRST).events if e.rule_id == "exercise"]
    assert len(sessions) == 5


def test_a_fact_is_asked_once_then_stored(store):
    apply_change(store, TODAY, "base rules", add=base_rules())
    missing = plan_week(store, FIRST, TODAY)
    assert missing.results[0].missing_facts == ("commute_minutes",)
    outcome = apply_change(store, TODAY, "commute is 30 minutes", facts=COMMUTE)
    assert outcome.committed and outcome.results[0].missing_facts == ()
    assert store.facts() == COMMUTE


def test_a_change_that_changes_nothing_is_refused(planned):
    with pytest.raises(ValueError, match="changes nothing"):
        apply_change(planned, TODAY, "nothing", facts=COMMUTE)


def test_weeks_with_a_gap_are_replanned_on_their_own(store):
    """After a week nobody planned, the next week starts without last_week
    and is not compared with the week before the gap."""
    apply_change(store, TODAY, "base rules", add=base_rules(), facts=COMMUTE)
    plan_week(store, FIRST, TODAY)
    later = date(2026, 12, 28)  # the week of 2026-12-21 is skipped
    assert plan_week(store, later, TODAY).committed
    outcome = apply_change(store, TODAY, "doctor on Tuesday", add=[DOCTOR])
    assert outcome.committed and outcome.join_problems == ()
    assert [r.week_start for r in outcome.results] == [FIRST, later]


# --- Preview (prepare) and commit ------------------------------------------------

def test_prepare_saves_nothing_and_commit_saves_what_was_prepared(planned):
    before = planned.dump()
    prepared = prepare_change(planned, TODAY, add=[DOCTOR])
    assert prepared.accepted and prepared.fingerprint
    assert planned.dump() == before
    outcome = commit_change(planned, prepared, TODAY, "doctor on Tuesday")
    assert outcome.committed and outcome.results == prepared.results
    assert current(planned, FIRST) == prepared.results[0]


def test_the_same_change_prepared_twice_has_the_same_fingerprint(planned):
    first = prepare_change(planned, TODAY, add=[DOCTOR])
    again = prepare_change(planned, TODAY + timedelta(minutes=5), add=[DOCTOR])  # now is left out
    other = prepare_change(planned, TODAY, add=[DOCTOR.model_copy(update={"start_time": time(14), "end_time": time(15)})])
    assert first.fingerprint == again.fingerprint != other.fingerprint


def test_the_fingerprint_ignores_list_order():
    assert canonical({"a": [3, 1, 2], "b": [{"x": [2, 1]}]}) == canonical({"a": [1, 2, 3], "b": [{"x": [1, 2]}]})


def test_a_refused_change_has_no_fingerprint_and_cannot_be_committed(planned):
    clash = one_off("dentist", date(2026, 12, 16), time(20), time(21))
    prepared = prepare_change(planned, TODAY, add=[clash])
    assert not prepared.accepted and prepared.fingerprint is None
    assert prepared.refusal.kind == "hard_clash"
    with pytest.raises(ValueError, match="refused"):
        commit_change(planned, prepared, TODAY, "dentist")


def test_a_change_prepared_before_another_was_saved_is_stale(planned):
    doctor = prepare_change(planned, TODAY, add=[DOCTOR])
    five = SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=5, session_minutes=60)
    more = prepare_change(planned, TODAY, add=[five])
    saved = commit_change(planned, doctor, TODAY, "doctor")
    before = planned.dump()
    with pytest.raises(StaleRevision) as stale:
        commit_change(planned, more, TODAY, "five sessions")
    assert stale.value.current_revision == saved.revision
    assert planned.dump() == before


def test_planning_a_week_from_an_old_revision_is_stale(store):
    apply_change(store, TODAY, "base rules", add=base_rules(), facts=COMMUTE)
    with pytest.raises(StaleRevision):
        plan_week(store, FIRST, TODAY, base_revision=99)


def test_a_week_the_solver_refuses_is_a_different_kind_of_refusal(planned):
    late = Override(id="late-start", rule_id="shift-weekly", date=date(2026, 12, 16), start_time=time(21))
    prepared = prepare_change(planned, datetime(2026, 12, 16, 20), add=[late])
    assert prepared.refusal.kind == "week_refused"


def test_errors_say_which_kind_they_are(planned):
    with pytest.raises(InvalidChange):
        apply_change(planned, TODAY, "bad", remove=["no-such-rule"])
    with pytest.raises(NotPlannable):
        plan_week(planned, FIRST, TODAY)
