"""Ranking of soft goals: importance first, then category order from config."""

from app.core.config import CATEGORY_ORDER
from app.solver.priority import effective_importance, is_must, rank_goals
from app.core.schema import (
    Buffer,
    EventMatch,
    GoalCategory,
    Importance,
    SessionGoal,
    SleepRhythmRule,
    SleepRule,
)


def sleep(**kw):
    return SleepRule(id="sleep", min_minutes=360, target_minutes=480, **kw)


def rhythm(**kw):
    return SleepRhythmRule(id="rhythm", **kw)


def exercise(**kw):
    return SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4,
                       session_minutes=60, **kw)


def buffer(**kw):
    return Buffer(id="buffer", minutes=30, then=EventMatch(category="sleep"), **kw)


def ids(goals):
    return [g.id for g in goals]


def before(ranked, a, b):
    """Goal `a` ranks ahead of goal `b` (positions themselves do not matter)."""
    order = ids(ranked)
    return order.index(a) < order.index(b)


def test_default_order_is_sleep_length_rhythm_exercise():
    order = CATEGORY_ORDER.index
    assert order(GoalCategory.SLEEP_LENGTH) < order(GoalCategory.SLEEP_RHYTHM)
    assert order(GoalCategory.SLEEP_RHYTHM) < order(GoalCategory.EXERCISE_SPACING)
    # Listed in the "wrong" order on purpose: the input order must not matter.
    assert ids(rank_goals([exercise(), rhythm(), sleep()])) == ["sleep", "rhythm", "exercise"]


def test_a_buffer_ranks_after_sleep_length_and_before_rhythm_and_spacing_by_default():
    ranked = rank_goals([exercise(), rhythm(), buffer(), sleep()])
    assert before(ranked, "sleep", "buffer")
    assert before(ranked, "buffer", "rhythm")
    assert before(ranked, "buffer", "exercise")


def test_a_buffers_own_importance_overrides_its_default_tier():
    low = rank_goals([exercise(), rhythm(), buffer(importance="low"), sleep()])
    assert before(low, "rhythm", "buffer") and before(low, "exercise", "buffer")
    must = rank_goals([exercise(), rhythm(), buffer(importance="must"), sleep()])
    assert before(must, "buffer", "sleep")
    high = rank_goals([exercise(importance="high"), buffer(importance="high"), sleep()])
    assert before(high, "buffer", "exercise")  # same tier: category order breaks the tie


def test_missing_importance_uses_category_default():
    assert effective_importance(sleep()) == Importance.HIGH
    assert effective_importance(buffer()) == Importance.NORMAL
    assert effective_importance(rhythm()) == Importance.NORMAL
    assert effective_importance(exercise()) == Importance.NORMAL


def test_raising_exercise_to_high_puts_it_ahead_of_rhythm():
    # Exercise and sleep length are both high: category order breaks the tie.
    ranked = rank_goals([sleep(), rhythm(), exercise(importance="high")])
    assert ids(ranked) == ["sleep", "exercise", "rhythm"]


def test_importance_beats_category_order():
    ranked = rank_goals([sleep(importance="low"), rhythm(), exercise()])
    assert ids(ranked) == ["rhythm", "exercise", "sleep"]


def test_must_ranks_first():
    ranked = rank_goals([sleep(), rhythm(), exercise(importance="must")])
    assert ids(ranked) == ["exercise", "sleep", "rhythm"]
    assert is_must(ranked[0])
    assert not is_must(ranked[1])


def test_ties_within_a_category_are_broken_by_id():
    a = SessionGoal(id="a-yoga", title="Yoga", min_sessions_per_week=2, session_minutes=60)
    b = SessionGoal(id="b-run", title="Run", min_sessions_per_week=2, session_minutes=60)
    assert ids(rank_goals([b, a])) == ["a-yoga", "b-run"]
