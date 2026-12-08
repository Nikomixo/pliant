"""Fixed solver settings. These are the same every time and are never chosen
by the LLM. See "Goal priority" in CLAUDE.md.
"""

from app.schema import GoalCategory, Importance

# Tie-break order between soft goals of equal importance, most important
# first. With no importances given, goals are optimized in this order.
CATEGORY_ORDER: tuple[GoalCategory, ...] = (
    GoalCategory.SLEEP_LENGTH,
    GoalCategory.SLEEP_RHYTHM,
    GoalCategory.EXERCISE_SPACING,
)

# Importance used when a goal does not say. A goal's own importance, if
# given, always wins.
DEFAULT_IMPORTANCE: dict[GoalCategory, Importance] = {
    GoalCategory.SLEEP_LENGTH: Importance.HIGH,
    GoalCategory.SLEEP_RHYTHM: Importance.NORMAL,
    GoalCategory.EXERCISE_SPACING: Importance.NORMAL,
}

# Total time for one solve, shared by all ranked passes. If it runs out
# after a schedule was found, the result is "feasible" instead of "optimal".
TIME_LIMIT_SECONDS = 10.0
