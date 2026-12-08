"""Decide the order in which the solver optimizes soft goals.

Goals are ranked by importance first (must, high, normal, low), then by the
category order in config.py, then by id so the order never depends on how
the rules happen to be listed.
"""

from app.core.config import CATEGORY_ORDER, DEFAULT_IMPORTANCE
from app.core.schema import Importance, SoftGoal

IMPORTANCE_ORDER: tuple[Importance, ...] = tuple(Importance)  # must first


def effective_importance(goal: SoftGoal) -> Importance:
    """The goal's own importance, or its category's default."""
    return goal.importance or DEFAULT_IMPORTANCE[goal.goal_category]


def is_must(goal: SoftGoal) -> bool:
    return effective_importance(goal) == Importance.MUST


def rank_goals(goals: list[SoftGoal]) -> list[SoftGoal]:
    """Most important first."""
    return sorted(
        goals,
        key=lambda g: (
            IMPORTANCE_ORDER.index(effective_importance(g)),
            CATEGORY_ORDER.index(g.goal_category),
            g.id,
        ),
    )
