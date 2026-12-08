"""Pydantic models for rules (input to the solver) and schedules (its output).

Every rule the LLM proposes must validate against these models before it is
stored, so the models are strict: unknown fields are rejected and instances
are immutable.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import IntEnum, StrEnum
from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Movable events start on this grid, so times stay human (no 2:07 PM workouts)
# and the solver has fewer start times to consider.
SLOT_MINUTES = 15


class StrictModel(BaseModel):
    """Base for all Pliant models: no unknown fields, no mutation."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Weekday(IntEnum):
    """Days of the week, numbered like `date.weekday()` (Monday is 0)."""

    MON = 0
    TUE = 1
    WED = 2
    THU = 3
    FRI = 4
    SAT = 5
    SUN = 6


class EventCategory(StrEnum):
    WORK = "work"
    APPOINTMENT = "appointment"
    EXERCISE = "exercise"
    COMMUTE = "commute"
    SLEEP = "sleep"
    # Essential events such as taking medication: protected from pauses.
    MEDICATION = "medication"


class Pausability(StrEnum):
    """Whether a rule may be paused for a date range (see Pause).

    - pausable: yes
    - protected: only when the user explicitly confirmed it (Pause.acknowledged)
    - never: no, whatever the pause says (sleep and rhythm)

    Each category has a default in config.py; fixed events and session goals
    can override it per rule (see pauses.effective_pausability).
    """

    PAUSABLE = "pausable"
    PROTECTED = "protected"
    NEVER = "never"


class Recurrence(StrictModel):
    """Which dates an event happens on.

    Examples:
        Every Wed, Thu, Fri:
            Recurrence(weekdays={WED, THU, FRI})
        Every other Saturday starting 2026-12-12:
            Recurrence(weekdays={SAT}, interval_weeks=2, anchor=date(2026, 12, 12))
    """

    weekdays: frozenset[Weekday] = Field(min_length=1)
    interval_weeks: int = Field(default=1, ge=1)
    # First date of the recurrence. With interval_weeks > 1 it also fixes
    # which weeks are "on": the anchor's week, then every interval_weeks after.
    anchor: date | None = None
    # Last date (inclusive) the event can happen on.
    until: date | None = None

    @model_validator(mode="after")
    def _check_anchor(self) -> "Recurrence":
        if self.interval_weeks > 1 and self.anchor is None:
            raise ValueError("an anchor date is required when interval_weeks > 1")
        if self.anchor is not None and Weekday(self.anchor.weekday()) not in self.weekdays:
            raise ValueError("the anchor date must fall on one of the listed weekdays")
        if self.anchor is not None and self.until is not None and self.until < self.anchor:
            raise ValueError("until must not be before the anchor date")
        return self

    @classmethod
    def once(cls, day: date) -> "Recurrence":
        """A one-off event on `day`, such as a doctor's appointment."""
        return cls(weekdays={Weekday(day.weekday())}, anchor=day, until=day)


class FixedEvent(StrictModel):
    """A hard event at a fixed wall-clock time, such as a work shift.

    If end_time is at or before start_time, the event ends the next day.
    That is derived here and never stored, so it cannot contradict the times.
    """

    kind: Literal["fixed_event"] = "fixed_event"
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    category: EventCategory
    start_time: time
    end_time: time
    recurrence: Recurrence
    pausable: Pausability | None = None  # None: use the category default

    @model_validator(mode="after")
    def _check_times(self) -> "FixedEvent":
        if self.start_time == self.end_time:
            # Could mean 0 hours or 24 hours: ambiguous, so refuse it.
            raise ValueError("start_time and end_time must differ")
        return self

    @property
    def crosses_midnight(self) -> bool:
        return self.end_time < self.start_time

    @property
    def duration(self) -> timedelta:
        day = date(2000, 1, 1)  # any date; only the difference matters
        start = datetime.combine(day, self.start_time)
        end = datetime.combine(day, self.end_time)
        if self.crosses_midnight:
            end += timedelta(days=1)
        return end - start


class Override(StrictModel):
    """New times for one occurrence of a fixed event; every other date keeps
    the rule's normal times.

    Example: starting work two hours late on Wed 2026-12-16 (the shift still
    ends at its usual time):
        Override(id="late-start", rule_id="shift-weekly", date=date(2026, 12, 16),
                 start_time=time(21))

    `date` is the day the occurrence starts (an overnight shift belongs to
    the day it begins). `end_time` is optional: left out, the rule's end is
    kept, so a late or early start moves the start only. Set it only when
    the user says the end moves too. As for FixedEvent, an end at or before
    the start means the next day. Whether the target exists, occurs on
    `date`, and does not end up 0 hours long is checked against the other
    rules (solver.check_overrides).
    """

    kind: Literal["override"] = "override"
    id: str = Field(min_length=1)
    rule_id: str = Field(min_length=1)
    date: date
    start_time: time
    end_time: time | None = None  # None: keep the rule's end time

    @model_validator(mode="after")
    def _check_times(self) -> "Override":
        if self.start_time == self.end_time:
            raise ValueError("start_time and end_time must differ")
        return self


class Pause(StrictModel):
    """The listed rules do not apply from first_day to last_day (inclusive).

    Example: out of town next week, with work and exercise paused:
        Pause(id="trip", rule_ids={"shift-weekly", "exercise"},
              first_day=date(2026, 12, 14), last_day=date(2026, 12, 20))

    The rules themselves are untouched, so they return after last_day. A
    fixed event is paused on the days its occurrences start; a session goal
    places no session on a paused day and needs fewer sessions that week.
    Whether each rule may be paused is checked against the other rules
    (pauses.check_pauses). `acknowledged` says the user confirmed pausing a
    protected rule; only the chat layer sets it, after asking.
    """

    kind: Literal["pause"] = "pause"
    id: str = Field(min_length=1)
    rule_ids: frozenset[str] = Field(min_length=1)
    first_day: date
    last_day: date
    acknowledged: bool = False

    @model_validator(mode="after")
    def _check_days(self) -> "Pause":
        if self.last_day < self.first_day:
            raise ValueError("last_day must not be before first_day")
        return self

    def covers(self, day: date) -> bool:
        return self.first_day <= day <= self.last_day


class Importance(StrEnum):
    """How much a goal matters. `must` makes it a hard rule; the rest are soft.

    Listed from most to least important; the solver ranks goals in this order
    (see priority.py).
    """

    MUST = "must"
    HIGH = "high"
    NORMAL = "normal"
    LOW = "low"


class GoalCategory(StrEnum):
    """Kinds of soft goal. Each has a default importance and a place in the
    tie-break order, both in config.py."""

    SLEEP_LENGTH = "sleep_length"
    SLEEP_RHYTHM = "sleep_rhythm"
    EXERCISE_SPACING = "exercise_spacing"
    BUFFER = "buffer"


def _check_on_grid(minutes: int, field: str) -> None:
    if minutes % SLOT_MINUTES != 0:
        raise ValueError(f"{field} must be a multiple of {SLOT_MINUTES}")


class SessionGoal(StrictModel):
    """A number of sessions per week that the solver places, such as exercise.

    Example: at least four one-hour workouts a week, spaced evenly:
        SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4,
                    session_minutes=60)

    For now the solver schedules exactly min_sessions_per_week sessions of
    exactly session_minutes; nothing rewards more or longer sessions yet.
    The count is hard at every importance until scenario 7; importance only
    ranks the even-spacing objective.
    """

    kind: Literal["session_goal"] = "session_goal"
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    category: EventCategory = EventCategory.EXERCISE
    min_sessions_per_week: int = Field(ge=1, le=14)
    session_minutes: int = Field(ge=SLOT_MINUTES, le=12 * 60)
    importance: Importance | None = None  # None: use the category default
    pausable: Pausability | None = None  # None: use the category default

    goal_category: ClassVar[GoalCategory] = GoalCategory.EXERCISE_SPACING

    @model_validator(mode="after")
    def _check_grid(self) -> "SessionGoal":
        _check_on_grid(self.session_minutes, "session_minutes")
        return self


class SleepRule(StrictModel):
    """One main sleep a day, with a hard minimum and a soft target length.

    Example: at least 6 hours, ideally 8:
        SleepRule(id="sleep", min_minutes=360, target_minutes=480)

    Importance applies only to the target. The minimum is always hard.
    """

    kind: Literal["sleep"] = "sleep"
    id: str = Field(min_length=1)
    title: str = Field(default="Sleep", min_length=1)
    min_minutes: int = Field(ge=60, le=12 * 60)
    target_minutes: int = Field(ge=60, le=12 * 60)
    importance: Importance | None = None  # None: use the category default

    goal_category: ClassVar[GoalCategory] = GoalCategory.SLEEP_LENGTH

    @model_validator(mode="after")
    def _check_lengths(self) -> "SleepRule":
        _check_on_grid(self.min_minutes, "min_minutes")
        _check_on_grid(self.target_minutes, "target_minutes")
        if self.min_minutes > self.target_minutes:
            raise ValueError("min_minutes must not be more than target_minutes")
        return self


class SleepRhythmRule(StrictModel):
    """Keep sleep starting at the same time of day, days off included,
    unless something forces a change. Needs a SleepRule to act on.

    A user may want to flip to night sleep on days off instead; that option
    is not built yet (see docs/milestone-3-plan.md).
    """

    kind: Literal["sleep_rhythm"] = "sleep_rhythm"
    id: str = Field(min_length=1)
    title: str = Field(default="Steady sleep rhythm", min_length=1)
    importance: Importance | None = None  # None: use the category default

    goal_category: ClassVar[GoalCategory] = GoalCategory.SLEEP_RHYTHM


class EventMatch(StrictModel):
    """Which events one side of a buffer is about: every event of one
    category, or every event of one rule. Exactly one of the two is set.

    A work shift and its commute count as one event (see buffers.py), so
    `category="work"`, `category="commute"` and the shift's rule id all
    match the shift together with its trips.
    """

    category: EventCategory | None = None
    rule_id: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _check_one(self) -> "EventMatch":
        if (self.category is None) == (self.rule_id is None):
            raise ValueError("give exactly one of category or rule_id")
        return self


class Buffer(StrictModel):
    """Free time the user wants between two kinds of event.

    After an event matching `first` ends, no event matching `then` starts
    within `minutes`. Either side left out means any event, but not both.

    Example: 30 minutes between getting home from work and exercise:
        Buffer(id="home-before-exercise", minutes=30,
               first=EventMatch(category="work"),
               then=EventMatch(category="exercise"))

    Soft by default (the penalty is the minutes it falls short); `must`
    makes it hard. A buffer produces no event of its own.
    """

    kind: Literal["buffer"] = "buffer"
    id: str = Field(min_length=1)
    title: str = Field(default="Buffer", min_length=1)
    minutes: int = Field(ge=SLOT_MINUTES, le=4 * 60)
    first: EventMatch | None = None  # None: any event
    then: EventMatch | None = None  # None: any event
    importance: Importance | None = None  # None: use the category default

    goal_category: ClassVar[GoalCategory] = GoalCategory.BUFFER

    @model_validator(mode="after")
    def _check_buffer(self) -> "Buffer":
        _check_on_grid(self.minutes, "minutes")
        if self.first is None and self.then is None:
            raise ValueError("a buffer needs first or then (or both); it cannot be between all events")
        return self


# Soft goals: rules the solver optimizes rather than just places.
SoftGoal = SessionGoal | SleepRule | SleepRhythmRule | Buffer

# Any stored rule. The `kind` field tells pydantic which model to validate
# against, so an LLM proposal is checked against exactly one rule type.
Rule = Annotated[
    FixedEvent | Override | Pause | SessionGoal | SleepRule | SleepRhythmRule | Buffer,
    Field(discriminator="kind"),
]


class Facts(StrictModel):
    """Things about the user that rules depend on. None means not known yet."""

    commute_minutes: int | None = Field(default=None, ge=0, le=4 * 60)


class ScheduledEvent(StrictModel):
    """One concrete event in the solved schedule."""

    rule_id: str
    title: str
    category: EventCategory
    start: datetime
    end: datetime
    # The override that set this event's times, if any.
    override_id: str | None = None


class Conflict(StrictModel):
    """Two hard rules that cannot both hold, and where they collide."""

    rule_ids: tuple[str, str]
    overlap_start: datetime
    overlap_end: datetime


class UnmetGoal(StrictModel):
    """A goal the schedule does not meet, and why. Goals are never dropped
    silently.

    `conflicts_with` names the rules taking the time the goal needed,
    largest first (empty when not worked out). `sessions_placed` is how many
    sessions of a session goal did fit, when some were left out.
    """

    rule_id: str
    reason: str
    conflicts_with: tuple[str, ...] = ()
    sessions_placed: int | None = None


class Change(StrictModel):
    """One difference between the previous schedule and the new one.

    Built by plain code comparing the two schedules (see changes.py), never
    by the LLM. The chat layer only turns it into a sentence.

    - added: only `after_*` is set; removed: only `before_*`.
    - moved: the start changed; resized: same start, different length.
    - caused_by: the rules responsible. For a moved or resized event these
      are the rules of new or moved events that now overlap its old slot;
      empty when nothing does (the week was re-balanced).
    """

    kind: Literal["added", "removed", "moved", "resized"]
    rule_id: str
    title: str
    category: EventCategory
    before_start: datetime | None = None
    before_end: datetime | None = None
    after_start: datetime | None = None
    after_end: datetime | None = None
    caused_by: tuple[str, ...] = ()
    reason: str

    @model_validator(mode="after")
    def _check_times(self) -> "Change":
        has_before = self.before_start is not None and self.before_end is not None
        has_after = self.after_start is not None and self.after_end is not None
        needs_before = self.kind != "added"
        needs_after = self.kind != "removed"
        if has_before != needs_before or has_after != needs_after:
            raise ValueError(f"a {self.kind} change has the wrong before/after times")
        return self


class PausedRule(StrictModel):
    """One rule a pause affects this week, so the pause is never silent.

    `first_day`/`last_day` are the paused days within this week. `sessions`
    is the session count this week for a session goal (None otherwise).
    `warning` is set when the pause cancels a fixed event for good: every
    date it can happen on is paused, so it will not come back afterward.
    """

    pause_id: str
    rule_id: str
    first_day: date
    last_day: date
    sessions: int | None = None
    warning: str | None = None


class ScheduleResult(StrictModel):
    status: Literal["optimal", "feasible", "infeasible"]
    # Monday of the week this schedule covers.
    week_start: date | None = None
    events: tuple[ScheduledEvent, ...] = ()
    # Fixed rules that clash with each other.
    conflicts: tuple[Conflict, ...] = ()
    # Goals that cannot be met around the fixed events, with reasons.
    unmet: tuple[UnmetGoal, ...] = ()
    # Facts the schedule needed but did not have; a default was assumed.
    missing_facts: tuple[str, ...] = ()
    # What changed since the previous schedule, and why (empty without one).
    changes: tuple[Change, ...] = ()
    # Rules paused on some days of this week, and what that does.
    paused: tuple[PausedRule, ...] = ()

    @property
    def unmet_goals(self) -> tuple[str, ...]:
        """Just the ids of the unmet goals."""
        return tuple(u.rule_id for u in self.unmet)


@dataclass(frozen=True)
class JoinProblem:
    """One way two consecutive weeks do not fit together.

    - overlap: two events overlap
    - carry_over: an event running across Sunday midnight is not the same
      in both weeks
    - sleep_gap: two consecutive sleeps start less than 12 or more than 36
      hours apart (the solver's own limits)
    - exercise_gap: the gap from the first week's last session to the
      second week's first is under half or over twice the ideal gap
    """

    kind: Literal["overlap", "carry_over", "sleep_gap", "exercise_gap"]
    rule_ids: tuple[str, ...]
    at: datetime
    detail: str
