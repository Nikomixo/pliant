"""Storage (storage.py): round trips, revisions and transactions.

No solver logic is tested here except one solved week, used to check that a
real ScheduleResult reads back unchanged. Every test uses a temporary file.
"""

import sqlite3
from datetime import date, datetime, time

import pytest

from app.core.schema import (
    Buffer,
    EventCategory,
    EventMatch,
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
from app.store.storage import Store, database_path
from conftest import THIS_SATURDAY, shift

NOW = datetime(2026, 12, 8, 12)
WEEK = date(2026, 12, 14)


@pytest.fixture
def store(tmp_path):
    with Store(tmp_path / "test.db") as s:
        yield s


def every_kind():
    """One rule of each kind in the Rule union."""
    return [
        shift("shift-weekly", Recurrence(weekdays={Weekday.WED, Weekday.THU, Weekday.FRI})),
        shift("shift-sat", Recurrence(weekdays={Weekday.SAT}, interval_weeks=2, anchor=THIS_SATURDAY)),
        Override(id="late", rule_id="shift-weekly", date=date(2026, 12, 16), start_time=time(21)),
        Pause(id="trip", rule_ids={"shift-sat"}, first_day=date(2026, 12, 26), last_day=date(2026, 12, 27)),
        SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4, session_minutes=60),
        SleepRule(id="sleep", min_minutes=360, target_minutes=480),
        SleepRhythmRule(id="rhythm"),
        Buffer(id="home-first", minutes=30, first=EventMatch(category=EventCategory.WORK),
               then=EventMatch(rule_id="exercise")),
    ]


def add(store, rules, note="test"):
    with store.transaction():
        revision = store.add_revision(NOW, note)
        for rule in rules:
            store.add_rule(rule, revision)
    return revision


# --- Round trips ---------------------------------------------------------------

def test_every_rule_kind_reads_back_equal(store):
    rules = every_kind()
    add(store, rules)
    assert store.rules() == rules


def test_kind_is_stored_next_to_the_json(store):
    add(store, every_kind())
    kinds = [k for (k,) in store.db.execute("SELECT kind FROM rules ORDER BY rowid")]
    assert kinds == [r.kind for r in every_kind()]


def test_facts_read_back_and_default_to_unknown(store):
    assert store.facts() == Facts()
    with store.transaction():
        revision = store.add_revision(NOW, "commute")
        store.set_facts(Facts(commute_minutes=30), revision)
    assert store.facts() == Facts(commute_minutes=30)


def test_a_solved_week_reads_back_equal(store):
    rules = every_kind()
    result = solve_week(rules, WEEK, Facts(commute_minutes=30))
    revision = add(store, rules)
    with store.transaction():
        version = store.add_schedule(result, revision, NOW)
    stored = store.schedule(WEEK)
    assert version == 1
    assert stored.result == result
    assert (stored.week_start, stored.revision, stored.solved_at) == (WEEK, revision, NOW)


def test_schedule_versions_count_up_per_week(store):
    revision = add(store, every_kind())
    first = solve_week([], WEEK, Facts())
    second = solve_week([], date(2026, 12, 21), Facts())
    with store.transaction():
        store.add_schedule(first, revision, NOW)
        store.add_schedule(first, revision, NOW)
        store.add_schedule(second, revision, NOW)
    assert store.versions(WEEK) == [1, 2]
    assert store.planned_weeks() == [WEEK, date(2026, 12, 21)]
    assert store.schedule(WEEK).version == 2
    assert store.schedule(WEEK, version=1).version == 1
    assert store.schedule(date(2026, 12, 28)) is None


# --- Revisions -----------------------------------------------------------------

def test_rules_as_of_each_revision(store):
    """Add in 1, replace in 2, remove in 3: each revision still shows its own rules."""
    four = SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4, session_minutes=60)
    five = four.model_copy(update={"min_sessions_per_week": 5})
    sleep = SleepRule(id="sleep", min_minutes=360, target_minutes=480)
    r1 = add(store, [four, sleep])
    with store.transaction():
        r2 = store.add_revision(NOW, "five sessions")
        store.remove_rule("exercise", r2)
        store.add_rule(five, r2)
    with store.transaction():
        r3 = store.add_revision(NOW, "no exercise")
        store.remove_rule("exercise", r3)
    assert store.rules(as_of=r1) == [four, sleep]
    assert store.rules(as_of=r2) == [sleep, five]
    assert store.rules(as_of=r3) == [sleep]
    assert store.rules() == [sleep]
    assert store.latest_revision() == r3


def test_facts_as_of_a_revision(store):
    with store.transaction():
        r1 = store.add_revision(NOW, "commute")
        store.set_facts(Facts(commute_minutes=30), r1)
    with store.transaction():
        r2 = store.add_revision(NOW, "longer commute")
        store.set_facts(Facts(commute_minutes=45), r2)
    assert store.facts(as_of=r1) == Facts(commute_minutes=30)
    assert store.facts() == Facts(commute_minutes=45)


def test_adding_an_existing_id_is_refused(store):
    add(store, [SleepRhythmRule(id="rhythm")])
    with pytest.raises(ValueError, match="already exists"):
        add(store, [SleepRhythmRule(id="rhythm")])


def test_removing_a_missing_rule_is_refused(store):
    with pytest.raises(ValueError, match="no rule"):
        with store.transaction():
            store.remove_rule("nothing", store.add_revision(NOW, "x"))


# --- Transactions --------------------------------------------------------------

def test_a_failed_transaction_saves_nothing(store):
    before = store.dump()
    with pytest.raises(ValueError):
        with store.transaction():
            revision = store.add_revision(NOW, "half done")
            store.add_rule(SleepRhythmRule(id="rhythm"), revision)
            store.add_rule(SleepRhythmRule(id="rhythm"), revision)  # duplicate: fails
    assert store.dump() == before


def test_writes_outside_a_transaction_are_refused(store):
    with pytest.raises(RuntimeError, match="inside store.transaction"):
        store.add_revision(NOW, "x")


def test_the_file_keeps_everything_after_reopening(tmp_path):
    path = tmp_path / "test.db"
    with Store(path) as store:
        add(store, every_kind())
    with Store(path) as store:
        assert store.rules() == every_kind()


def test_a_different_schema_version_is_refused(tmp_path):
    path = tmp_path / "test.db"
    Store(path).close()
    with sqlite3.connect(path) as db:
        db.execute("UPDATE schema_version SET version = 99")
    db.close()
    with pytest.raises(RuntimeError, match="schema version"):
        Store(path)


def test_database_path_comes_from_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("PLIANT_DB", str(tmp_path / "x.db"))
    assert database_path() == tmp_path / "x.db"
    monkeypatch.delenv("PLIANT_DB")
    assert database_path().parts[-3:] == ("backend", "data", "pliant.db")


# --- Listing revisions and versions ----------------------------------------------

def test_revisions_are_listed_oldest_first(store):
    add(store, [SleepRhythmRule(id="rhythm")], note="first")
    add(store, [SleepRule(id="sleep", min_minutes=360, target_minutes=480)], note="second")
    assert [(r.id, r.made_at, r.note) for r in store.revisions()] == [(1, NOW, "first"), (2, NOW, "second")]


def test_version_history_names_each_revision(store):
    r1 = add(store, [SleepRhythmRule(id="rhythm")], note="first")
    r2 = add(store, [SleepRule(id="sleep", min_minutes=360, target_minutes=480)], note="second")
    result = solve_week([], WEEK, Facts())
    later = datetime(2026, 12, 9, 8)
    with store.transaction():
        store.add_schedule(result, r1, NOW)
        store.add_schedule(result, r2, later)
    history = store.version_history(WEEK)
    assert [(h.version, h.revision, h.note, h.solved_at, h.status) for h in history] == [
        (1, r1, "first", NOW, result.status),
        (2, r2, "second", later, result.status),
    ]
    assert store.version_history(date(2026, 12, 21)) == []
