"""Request and response models of the HTTP API (main.py), and its error codes.

Rules and schedules use the models in schema.py unchanged. The planner's
outcomes are dataclasses; the models here mirror them for JSON. See
docs/milestone-11-plan.md.
"""

from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime

from app.core.schema import Conflict, Facts, Rule, ScheduleResult, UnmetGoal


# --- Error codes --------------------------------------------------------------
# Every error the API returns has one of these codes. Nothing else.

class ErrorCode(StrEnum):
    INVALID_REQUEST = "invalid_request"  # fails the schema (also used for a wrong HTTP method)
    INVALID_CHANGE = "invalid_change"  # valid shape, but not a valid rule set
    HARD_CLASH = "hard_clash"  # a week is infeasible: hard rules clash
    WEEK_REFUSED = "week_refused"  # the solver refuses a week outright
    STALE_REVISION = "stale_revision"  # base_revision is not the latest
    PREVIEW_CHANGED = "preview_changed"  # the re-solve differs from the preview
    NOT_PLANNABLE = "not_plannable"  # a week that may not be planned now
    NOT_FOUND = "not_found"  # unknown week, version, revision, rule or path


ERROR_STATUS: dict[ErrorCode, int] = {
    ErrorCode.INVALID_REQUEST: 422,
    ErrorCode.INVALID_CHANGE: 422,
    ErrorCode.HARD_CLASH: 409,
    ErrorCode.WEEK_REFUSED: 409,
    ErrorCode.STALE_REVISION: 409,
    ErrorCode.PREVIEW_CHANGED: 409,
    ErrorCode.NOT_PLANNABLE: 409,
    ErrorCode.NOT_FOUND: 404,
}


class ErrorBody(BaseModel):
    code: ErrorCode
    message: str
    details: dict[str, Any] = {}


class ErrorOut(BaseModel):
    error: ErrorBody


# --- Requests -----------------------------------------------------------------
# `now` is the user's local wall-clock time with no offset, on the same clock
# as the rules (time zones are not handled yet; see time-model.md). A time
# with an offset or "Z" is refused rather than converted.

class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChangeRequest(Request):
    now: NaiveDatetime
    note: str = Field(min_length=1, max_length=200)
    # Required, and null only while nothing is stored.
    base_revision: int | None
    add: list[Rule] = []
    remove: list[str] = []
    facts: Facts | None = None
    # Only read by POST /changes: the fingerprint of the preview the user saw.
    preview_fingerprint: str | None = None


class RuleRequest(Request):
    now: NaiveDatetime
    base_revision: int | None
    rule: Rule
    note: str | None = Field(default=None, min_length=1, max_length=200)


class FactsRequest(Request):
    now: NaiveDatetime
    base_revision: int | None
    facts: Facts
    note: str | None = Field(default=None, min_length=1, max_length=200)


class PlanWeekRequest(Request):
    now: NaiveDatetime
    base_revision: int | None


# --- Responses ----------------------------------------------------------------

class HealthOut(BaseModel):
    status: Literal["ok"] = "ok"
    schema_version: int
    revision: int | None


class RevisionOut(BaseModel):
    id: int
    made_at: datetime
    note: str


class JoinProblemOut(BaseModel):
    kind: str
    rule_ids: tuple[str, ...]
    at: datetime
    detail: str


class RefusalOut(BaseModel):
    week_start: date
    kind: Literal["hard_clash", "week_refused"]
    reason: str
    conflicts: tuple[Conflict, ...]
    unmet: tuple[UnmetGoal, ...]


class PreviewOut(BaseModel):
    """What a change would do. `accepted`: whether applying it would save it
    (a preview itself never saves)."""

    accepted: bool
    base_revision: int | None
    fingerprint: str | None  # None if not accepted
    results: list[ScheduleResult]
    join_problems: list[JoinProblemOut]
    refusal: RefusalOut | None


class AppliedOut(BaseModel):
    """A saved change or a newly planned week."""

    revision: int
    results: list[ScheduleResult]
    join_problems: list[JoinProblemOut]


class StoredWeekOut(BaseModel):
    week_start: date
    version: int
    revision: int
    solved_at: datetime
    schedule: ScheduleResult


class VersionOut(BaseModel):
    version: int
    revision: int
    note: str
    solved_at: datetime
    status: str
