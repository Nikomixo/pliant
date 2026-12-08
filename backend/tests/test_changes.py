"""The change list on its own: comparing two schedules, no solver."""

from datetime import date, datetime

from app.changes import REBALANCED, compare_schedules
from app.schema import EventCategory, ScheduledEvent

WEEK = date(2026, 12, 14)


def event(rule_id, day, start_hour, end_hour, category=EventCategory.SLEEP, title=None):
    return ScheduledEvent(
        rule_id=rule_id,
        title=title or rule_id.capitalize(),
        category=category,
        start=datetime(2026, 12, day, start_hour),
        end=datetime(2026, 12, day, end_hour),
    )


def compare(before, after, rule_ids=("sleep", "exercise", "doctor", "shift")):
    return compare_schedules(before, after, WEEK, set(rule_ids), fixed_ids={"doctor", "shift"})


def test_identical_schedules_have_no_changes():
    schedule = [event("sleep", 14, 9, 17), event("exercise", 14, 18, 19, EventCategory.EXERCISE)]
    assert compare(schedule, list(schedule)) == []


def test_added_event_names_its_rule():
    doctor = event("doctor", 15, 10, 11, EventCategory.APPOINTMENT)
    [change] = compare([], [doctor])
    assert change.kind == "added"
    assert change.caused_by == ("doctor",)
    assert (change.after_start, change.after_end) == (doctor.start, doctor.end)


def test_removed_event_says_whether_its_rule_was_deleted():
    doctor = event("doctor", 15, 10, 11, EventCategory.APPOINTMENT)
    [deleted] = compare([doctor], [], rule_ids=("sleep",))
    [still_there] = compare([doctor], [], rule_ids=("doctor",))
    assert deleted.kind == still_there.kind == "removed"
    assert "deleted" in deleted.reason
    assert "deleted" not in still_there.reason


def test_moved_event_names_what_now_occupies_its_old_slot():
    doctor = event("doctor", 15, 10, 11, EventCategory.APPOINTMENT)
    changes = compare([event("sleep", 15, 9, 17)], [doctor, event("sleep", 15, 11, 19)])
    [moved] = [c for c in changes if c.kind == "moved"]
    assert moved.caused_by == ("doctor",)
    assert moved.before_start == datetime(2026, 12, 15, 9)
    assert moved.after_start == datetime(2026, 12, 15, 11)


def test_move_without_anything_in_the_old_slot_is_rebalancing():
    [moved] = compare([event("sleep", 15, 11, 19)], [event("sleep", 15, 9, 17)])
    assert moved.kind == "moved"
    assert moved.caused_by == ()
    assert moved.reason == REBALANCED


def test_a_moved_event_does_not_cause_its_own_move():
    # The new slot overlaps the old one, but that is the same event.
    [moved] = compare([event("sleep", 15, 9, 17)], [event("sleep", 15, 10, 18)])
    assert moved.caused_by == ()


def test_unchanged_events_in_the_old_slot_are_not_causes():
    # Exercise was already next to the sleep; it did not push it anywhere.
    exercise = event("exercise", 15, 17, 18, EventCategory.EXERCISE)
    [moved] = compare(
        [event("sleep", 15, 9, 17), exercise],
        [event("sleep", 15, 8, 16), exercise],
    )
    assert moved.caused_by == ()


def test_causes_chain_through_moved_events():
    doctor = event("doctor", 15, 10, 11, EventCategory.APPOINTMENT)
    before = [event("sleep", 15, 9, 17), event("exercise", 15, 18, 19, EventCategory.EXERCISE)]
    after = [doctor, event("sleep", 15, 11, 19), event("exercise", 15, 20, 21, EventCategory.EXERCISE)]
    changes = {c.rule_id: c for c in compare(before, after)}
    assert changes["sleep"].caused_by == ("doctor",)
    assert changes["exercise"].caused_by == ("sleep",)


def test_same_start_different_length_is_resized():
    [change] = compare([event("sleep", 15, 9, 17)], [event("sleep", 15, 9, 16)])
    assert change.kind == "resized"


def test_events_are_matched_to_unchanged_slots_first():
    # Monday's session stays; only Tuesday's moves to Friday.
    def session(day):
        return event("exercise", day, 18, 19, EventCategory.EXERCISE)

    [moved] = compare([session(14), session(15)], [session(14), session(18)])
    assert moved.before_start.day == 15
    assert moved.after_start.day == 18


def test_commute_of_a_deleted_shift_names_the_shift():
    commute = event("shift:commute", 16, 18, 19, EventCategory.COMMUTE, title="Commute")
    [removed] = compare([commute], [], rule_ids=())
    assert removed.caused_by == ("shift",)
    assert "deleted" in removed.reason


def test_events_starting_before_the_week_are_not_compared():
    carried_in = event("sleep", 13, 20, 23)  # Sunday before the week
    assert compare([carried_in], []) == []


def shift_event(day, start_hour, end_hour, override_id=None, rule_id="shift"):
    return event(rule_id, day, start_hour, end_hour, EventCategory.WORK).model_copy(
        update={"override_id": override_id}
    )


def test_overridden_shift_and_its_commute_name_the_override():
    before = [shift_event(16, 19, 23), shift_event(16, 18, 19, rule_id="shift:commute")]
    after = [shift_event(16, 21, 23, "late"), shift_event(16, 20, 21, "late", rule_id="shift:commute")]
    changes = compare(before, after)
    assert [c.caused_by for c in changes] == [("late",), ("late",)]


def test_a_fixed_event_never_blames_what_overlaps_its_old_slot():
    # The doctor moved; the sleep that took its old slot is not the cause.
    before = [event("doctor", 15, 10, 11, EventCategory.APPOINTMENT), event("sleep", 15, 12, 20)]
    after = [event("doctor", 15, 13, 14, EventCategory.APPOINTMENT), event("sleep", 15, 9, 13)]
    doctor = next(c for c in compare(before, after) if c.rule_id == "doctor")
    assert doctor.caused_by == ("doctor",)


def test_removed_override_is_named_when_a_shift_returns_to_normal():
    [change] = compare([shift_event(16, 21, 23, "late")], [shift_event(16, 19, 23)])
    assert change.caused_by == ("late",)
    assert "no longer applies" in change.reason
