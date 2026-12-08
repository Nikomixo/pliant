"""Pydantic models for rules (input to the solver) and schedules (its output).

Every rule the LLM proposes must validate against these models before it is
stored, so the models are strict: unknown fields are rejected and instances
are immutable.
"""

from datetime import date, datetime, time, timedelta
from enum import IntEnum, StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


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


class ScheduledEvent(StrictModel):
    """One concrete event in the solved schedule."""

    rule_id: str
    title: str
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
    conflicts: tuple[Conflict, ...] = ()
