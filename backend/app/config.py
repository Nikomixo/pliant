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

# How much a goal's penalty must improve to be worth moving one event that
# was already in the previous schedule. Each ranked pass minimizes
#     goal penalty + MOVE_COST * number of moved events
# so a move only happens when it buys more improvement than this. At exactly
# this much, staying and moving are equally good. None: the goal never
# trades for stability (it is optimized as if nothing had been planned).
# See docs/milestone-4-plan.md, "How the move cost fits with goal priorities".
MOVE_COST: dict[GoalCategory, int | None] = {
    # Sleep is never cut to keep the old schedule.
    GoalCategory.SLEEP_LENGTH: None,
    # The rhythm penalty is the total distance of all bedtimes from the usual
    # bedtime, in 15-minute slots. 4 slots: a move must bring bedtimes about
    # an hour closer in total.
    GoalCategory.SLEEP_RHYTHM: 4,
    # The spacing penalty is sum((count * gap - week)^2) with gaps in slots
    # (see goals.spacing_penalty). With 4 sessions, one session 3 hours from
    # its ideal spot costs 2 * (4 * 12)^2 = 4608. A move must fix at least
    # that much unevenness.
    GoalCategory.EXERCISE_SPACING: 4608,
}
