"""Fixed solver settings. These are the same every time and are never chosen
by the LLM. See "Goal priority" in CLAUDE.md.
"""

from app.core.schema import EventCategory, GoalCategory, Importance, Pausability

# Tie-break order between soft goals of equal importance, most important
# first. With no importances given, goals are optimized in this order.
CATEGORY_ORDER: tuple[GoalCategory, ...] = (
    GoalCategory.SLEEP_LENGTH,
    # User-supplied buffers are mostly about rest, so they come right after
    # sleep length (docs/milestone-9-plan.md).
    GoalCategory.BUFFER,
    GoalCategory.SLEEP_RHYTHM,
    GoalCategory.EXERCISE_SPACING,
)

# Importance used when a goal does not say. A goal's own importance, if
# given, always wins.
DEFAULT_IMPORTANCE: dict[GoalCategory, Importance] = {
    GoalCategory.SLEEP_LENGTH: Importance.HIGH,
    GoalCategory.SLEEP_RHYTHM: Importance.NORMAL,
    GoalCategory.EXERCISE_SPACING: Importance.NORMAL,
    GoalCategory.BUFFER: Importance.NORMAL,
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
    # (see goals.spacing_penalty). With 4 sessions, one session a full day
    # (96 slots) from its ideal spot costs 2 * (4 * 96)^2 = 294912. A move
    # must fix at least that much unevenness. Milestone 5 showed that a much
    # lower rate (3 or 8 hours) lets one forced move set off several
    # "re-balancing" moves of unrelated sessions.
    GoalCategory.EXERCISE_SPACING: 294912,
    # The buffer penalty is the total minutes short. A move must win back
    # more than 10 minutes: one 15-minute slot of buffer is worth a move.
    GoalCategory.BUFFER: 10,
}

# Whether rules of each category may be paused for a date range (for example
# while out of town). A fixed event or session goal may override this for
# itself, except that a `never` category stays never. Sleep and rhythm rules
# are always never. See docs/milestone-6-plan.md.
DEFAULT_PAUSABILITY: dict[EventCategory, Pausability] = {
    EventCategory.WORK: Pausability.PAUSABLE,
    EventCategory.APPOINTMENT: Pausability.PAUSABLE,
    EventCategory.EXERCISE: Pausability.PAUSABLE,
    EventCategory.COMMUTE: Pausability.PAUSABLE,
    # Essential: paused only after the user explicitly confirms.
    EventCategory.MEDICATION: Pausability.PROTECTED,
    # You still sleep while away.
    EventCategory.SLEEP: Pausability.NEVER,
}

# How far ahead weeks may be planned: a week may start at most this many
# weeks after the week containing "now". Since a change re-plans every
# stored week that has not ended, this also caps a change at the current
# week plus this many. See docs/milestone-10-plan.md.
MAX_PLANNED_WEEKS = 8
