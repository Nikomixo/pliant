from datetime import date, datetime, time, timedelta

import pytest
from pydantic import TypeAdapter, ValidationError

from app.core.schema import (
    Buffer,
    Change,
    EventCategory,
    EventMatch,
    Facts,
    FixedEvent,
    GoalCategory,
    Importance,
    Override,
    Pausability,
    Pause,
    Recurrence,
    Rule,
    ScheduleResult,
    SessionGoal,
    SleepRhythmRule,
    SleepRule,
    UnmetGoal,
    Weekday,
)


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


# --- SessionGoal, Rule, Facts (milestone 2) ---

def make_goal(**overrides) -> SessionGoal:
    fields = dict(id="exercise", title="Exercise", min_sessions_per_week=4, session_minutes=60)
    fields.update(overrides)
    return SessionGoal(**fields)


def test_session_goal_defaults_to_exercise():
    goal = make_goal()
    assert goal.category == EventCategory.EXERCISE
    assert goal.kind == "session_goal"


def test_session_goal_rejects_off_grid_duration():
    with pytest.raises(ValidationError, match="multiple of 15"):
        make_goal(session_minutes=50)


def test_session_goal_rejects_zero_sessions():
    with pytest.raises(ValidationError):
        make_goal(min_sessions_per_week=0)


def test_rule_union_picks_model_by_kind():
    adapter = TypeAdapter(Rule)
    goal = adapter.validate_python(
        {"kind": "session_goal", "id": "x", "title": "Exercise",
         "min_sessions_per_week": 4, "session_minutes": 60}
    )
    event = adapter.validate_python(
        {"kind": "fixed_event", "id": "s", "title": "Work shift", "category": "work",
         "start_time": "19:00", "end_time": "07:30", "recurrence": {"weekdays": [2]}}
    )
    assert isinstance(goal, SessionGoal)
    assert isinstance(event, FixedEvent)


def test_rule_union_rejects_unknown_kind():
    with pytest.raises(ValidationError):
        TypeAdapter(Rule).validate_python({"kind": "wish", "id": "x", "title": "Nap"})


def test_facts_start_unknown_and_reject_negative_commute():
    assert Facts().commute_minutes is None
    with pytest.raises(ValidationError):
        Facts(commute_minutes=-5)


# --- Sleep goals and importance (milestone 3) ---

def test_sleep_rule_has_hard_minimum_and_soft_target():
    rule = SleepRule(id="sleep", min_minutes=360, target_minutes=480)
    assert rule.kind == "sleep"
    assert rule.importance is None  # category default from config.py
    assert rule.goal_category == GoalCategory.SLEEP_LENGTH


def test_sleep_rule_rejects_minimum_above_target():
    with pytest.raises(ValidationError, match="must not be more than"):
        SleepRule(id="sleep", min_minutes=480, target_minutes=360)


def test_sleep_rule_rejects_off_grid_lengths():
    with pytest.raises(ValidationError, match="multiple of 15"):
        SleepRule(id="sleep", min_minutes=370, target_minutes=480)


def test_sleep_rhythm_rule_defaults():
    rule = SleepRhythmRule(id="rhythm")
    assert rule.goal_category == GoalCategory.SLEEP_RHYTHM
    assert rule.importance is None


def test_rhythm_rule_has_no_flip_option_yet():
    # Flipping to night sleep on days off is deferred; it must not be storable.
    with pytest.raises(ValidationError, match="extra"):
        SleepRhythmRule(id="rhythm", days_off="flip")


def test_importance_accepts_the_four_levels():
    for level in ("must", "high", "normal", "low"):
        assert make_goal(importance=level).importance == Importance(level)


def test_importance_rejects_unknown_level():
    with pytest.raises(ValidationError):
        make_goal(importance="critical")


def test_rule_union_accepts_sleep_kinds():
    adapter = TypeAdapter(Rule)
    sleep = adapter.validate_python(
        {"kind": "sleep", "id": "s", "min_minutes": 360, "target_minutes": 480, "importance": "high"}
    )
    rhythm = adapter.validate_python({"kind": "sleep_rhythm", "id": "r"})
    assert isinstance(sleep, SleepRule)
    assert isinstance(rhythm, SleepRhythmRule)


def test_unmet_goal_ids_come_from_the_detailed_list():
    result = ScheduleResult(
        status="infeasible",
        unmet=(UnmetGoal(rule_id="exercise", reason="does not fit"),),
    )
    assert result.unmet_goals == ("exercise",)


def test_once_is_a_single_date():
    tuesday = date(2026, 12, 15)
    once = Recurrence.once(tuesday)
    assert once.weekdays == {Weekday.TUE}
    assert once.anchor == once.until == tuesday


def test_change_times_must_match_its_kind():
    at = datetime(2026, 12, 15, 10)
    common = dict(rule_id="doctor", title="Doctor", category=EventCategory.APPOINTMENT, reason="r")
    Change(kind="added", after_start=at, after_end=at + timedelta(hours=1), **common)
    Change(kind="removed", before_start=at, before_end=at + timedelta(hours=1), **common)
    with pytest.raises(ValidationError):
        Change(kind="added", before_start=at, before_end=at + timedelta(hours=1), **common)
    with pytest.raises(ValidationError):
        Change(kind="moved", after_start=at, after_end=at + timedelta(hours=1), **common)


def make_override(**overrides) -> Override:
    fields = dict(id="late", rule_id="e1", date=date(2026, 12, 16), start_time=time(21))
    fields.update(overrides)
    return Override(**fields)


def test_override_moves_the_start_only_by_default():
    assert make_override().end_time is None


def test_override_may_also_set_an_end_time():
    assert make_override(end_time=time(9, 30)).end_time == time(9, 30)


def test_override_start_and_end_must_differ():
    with pytest.raises(ValidationError):
        make_override(end_time=time(21))


def test_rule_union_accepts_overrides():
    rule = TypeAdapter(Rule).validate_python({
        "kind": "override", "id": "late", "rule_id": "shift", "date": "2026-12-16",
        "start_time": "21:00",
    })
    assert isinstance(rule, Override)


def make_pause(**overrides) -> Pause:
    fields = dict(
        id="trip", rule_ids={"shift"}, first_day=date(2026, 12, 14), last_day=date(2026, 12, 20),
    )
    fields.update(overrides)
    return Pause(**fields)


def test_pause_is_not_acknowledged_by_default():
    assert make_pause().acknowledged is False


def test_pause_must_list_at_least_one_rule():
    with pytest.raises(ValidationError):
        make_pause(rule_ids=set())


def test_pause_cannot_end_before_it_starts():
    with pytest.raises(ValidationError):
        make_pause(last_day=date(2026, 12, 13))


def test_one_day_pause_covers_only_that_day():
    pause = make_pause(first_day=date(2026, 12, 16), last_day=date(2026, 12, 16))
    assert pause.covers(date(2026, 12, 16))
    assert not pause.covers(date(2026, 12, 15))
    assert not pause.covers(date(2026, 12, 17))


def test_rule_union_accepts_pauses():
    rule = TypeAdapter(Rule).validate_python({
        "kind": "pause", "id": "trip", "rule_ids": ["shift"],
        "first_day": "2026-12-14", "last_day": "2026-12-20",
    })
    assert isinstance(rule, Pause)


def test_pausability_is_optional_on_fixed_events_and_session_goals():
    assert make_event().pausable is None
    assert make_event(pausable=Pausability.PROTECTED).pausable == Pausability.PROTECTED
    goal = SessionGoal(id="x", title="X", min_sessions_per_week=1, session_minutes=60,
                       pausable=Pausability.NEVER)
    assert goal.pausable == Pausability.NEVER


def test_sleep_rules_have_no_pausability_field():
    with pytest.raises(ValidationError):
        SleepRule(id="sleep", min_minutes=360, target_minutes=480, pausable=Pausability.PAUSABLE)
    with pytest.raises(ValidationError):
        SleepRhythmRule(id="rhythm", pausable=Pausability.PAUSABLE)


def test_unmet_goal_conflicts_and_placed_sessions_are_optional():
    unmet = UnmetGoal(rule_id="exercise", reason="does not fit")
    assert unmet.conflicts_with == ()
    assert unmet.sessions_placed is None
    partial = UnmetGoal(rule_id="exercise", reason="only 3 of 7 fit",
                        conflicts_with=("sleep", "shift"), sessions_placed=3)
    assert partial.sessions_placed == 3


def test_event_match_names_exactly_one_of_category_or_rule():
    assert EventMatch(category=EventCategory.WORK).rule_id is None
    assert EventMatch(rule_id="boardgames").category is None
    with pytest.raises(ValidationError):
        EventMatch()
    with pytest.raises(ValidationError):
        EventMatch(category=EventCategory.WORK, rule_id="shift")


def test_either_side_of_a_buffer_may_be_left_out_but_not_both():
    work = EventMatch(category=EventCategory.WORK)
    assert Buffer(id="b", minutes=30, first=work).then is None  # after work, before anything
    assert Buffer(id="b", minutes=30, then=work).first is None  # anything, then work
    with pytest.raises(ValidationError):
        Buffer(id="b", minutes=30)


@pytest.mark.parametrize("minutes", [0, 10, 245])
def test_buffer_minutes_are_on_the_grid_and_in_range(minutes):
    with pytest.raises(ValidationError):
        Buffer(id="b", minutes=minutes, then=EventMatch(category=EventCategory.SLEEP))


def test_rule_union_accepts_buffers():
    rule = TypeAdapter(Rule).validate_python({
        "kind": "buffer", "id": "home-before-exercise", "minutes": 30,
        "first": {"category": "work"}, "then": {"category": "exercise"},
    })
    assert isinstance(rule, Buffer)
    assert rule.goal_category == GoalCategory.BUFFER
    assert rule.importance is None
