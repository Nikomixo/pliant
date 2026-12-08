"""Pydantic models for rules (input to the solver) and schedules (its output).

Every rule the LLM proposes must validate against these models before it is
stored, so the models are strict: unknown fields are rejected and instances
are immutable.
"""

from datetime import date, datetime, time, timedelta
from enum import IntEnum, StrEnum
from typing import Annotated, Literal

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


class SessionGoal(StrictModel):
    """A number of sessions per week that the solver places, such as exercise.

    Example: at least four one-hour workouts a week, spaced evenly:
        SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=4,
                    session_minutes=60)

    For now the solver schedules exactly min_sessions_per_week sessions of
    exactly session_minutes; nothing rewards more or longer sessions yet.
    """

    kind: Literal["session_goal"] = "session_goal"
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    category: EventCategory = EventCategory.EXERCISE
    min_sessions_per_week: int = Field(ge=1, le=14)
    session_minutes: int = Field(ge=SLOT_MINUTES, le=12 * 60)

    @model_validator(mode="after")
    def _check_grid(self) -> "SessionGoal":
        if self.session_minutes % SLOT_MINUTES != 0:
            raise ValueError(f"session_minutes must be a multiple of {SLOT_MINUTES}")
        return self


# Any stored rule. The `kind` field tells pydantic which model to validate
# against, so an LLM proposal is checked against exactly one rule type.
Rule = Annotated[FixedEvent | SessionGoal, Field(discriminator="kind")]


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


class Conflict(StrictModel):
    """Two hard rules that cannot both hold, and where they collide."""

    rule_ids: tuple[str, str]
    overlap_start: datetime
    overlap_end: datetime


class ScheduleResult(StrictModel):
    status: Literal["optimal", "feasible", "infeasible"]
    events: tuple[ScheduledEvent, ...] = ()
    # Fixed rules that clash with each other.
    conflicts: tuple[Conflict, ...] = ()
    # Session goals that do not fit around the fixed events.
    unmet_goals: tuple[str, ...] = ()
    # Facts the schedule needed but did not have; a default was assumed.
    missing_facts: tuple[str, ...] = ()
