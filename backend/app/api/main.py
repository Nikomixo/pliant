"""Pliant's HTTP API: a thin layer over storage.py and planner.py.

Each endpoint validates its request, calls the store or the planner, and
returns JSON. No scheduling logic lives here. See docs/milestone-11-plan.md.

Run from the backend folder:

    ..\\.venv\\Scripts\\python -m app.api.main

SECURITY: the server binds to 127.0.0.1 only, and there is deliberately no
setting to change that. There is no authentication: anyone who can reach
the port can read and change the calendar. Authentication (and HTTPS) is
needed before the API is exposed beyond this machine.

Nothing here logs request bodies. Uvicorn's access log writes the method,
path, query and status only. Validation errors do not echo submitted values.
"""

import os
from collections.abc import Iterator, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Annotated

import uvicorn
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.api_models import (
    ERROR_STATUS,
    AppliedOut,
    ChangeRequest,
    ErrorCode,
    FactsRequest,
    HealthOut,
    JoinProblemOut,
    PlanWeekRequest,
    PreviewOut,
    RefusalOut,
    RevisionOut,
    RuleRequest,
    StoredWeekOut,
    VersionOut,
)
from app.store.planner import (
    ChangeOutcome,
    InvalidChange,
    NotPlannable,
    PreparedChange,
    Refusal,
    StaleRevision,
    commit_change,
    plan_week,
    prepare_change,
)
from app.core.schema import Facts, JoinProblem, Rule
from app.store.storage import SCHEMA_VERSION, Store, database_path

# Settings come from the environment; .env (repo root) fills in what is unset.
load_dotenv(Path(__file__).resolve().parents[3] / ".env", override=False)

# Fixed until authentication exists (see SECURITY above).
HOST = "127.0.0.1"

app = FastAPI(title="Pliant", summary="Adaptive scheduling assistant (local only, no authentication)")


def port() -> int:
    return int(os.environ.get("PLIANT_PORT") or 8000)


def main() -> None:
    uvicorn.run(app, host=HOST, port=port())


# --- Store per request --------------------------------------------------------

def get_store() -> Iterator[Store]:
    """One connection per request, closed after the response."""
    store = Store(database_path())
    try:
        yield store
    finally:
        store.close()


StoreDep = Annotated[Store, Depends(get_store)]


# --- Errors -------------------------------------------------------------------

class ApiError(Exception):
    def __init__(self, code: ErrorCode, message: str, details: dict | None = None) -> None:
        super().__init__(message)
        self.code, self.message, self.details = code, message, details or {}


def error_response(code: ErrorCode, message: str, details: dict, status: int | None = None) -> JSONResponse:
    body = {"error": {"code": code.value, "message": message, "details": details}}
    return JSONResponse(status_code=status or ERROR_STATUS[code], content=body)


@app.exception_handler(ApiError)
def handle_api_error(request: Request, error: ApiError) -> JSONResponse:
    return error_response(error.code, error.message, error.details)


@app.exception_handler(RequestValidationError)
def handle_validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    # Only where and what, never the submitted value ("input"), so error
    # responses do not repeat what the user wrote.
    errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in error.errors()]
    return error_response(ErrorCode.INVALID_REQUEST, "The request does not match the schema.", {"errors": errors})


@app.exception_handler(StarletteHTTPException)
def handle_http_error(request: Request, error: StarletteHTTPException) -> JSONResponse:
    """Unknown paths and wrong methods, in the same error format."""
    if error.status_code == 404:
        return error_response(ErrorCode.NOT_FOUND, "No such path.", {})
    return error_response(ErrorCode.INVALID_REQUEST, str(error.detail), {}, status=error.status_code)


def stale(current_revision: int | None) -> ApiError:
    return ApiError(
        ErrorCode.STALE_REVISION,
        f"The calendar changed since the revision you worked from; the latest is {current_revision}. Preview again.",
        {"current_revision": current_revision},
    )


def refused(refusal: Refusal) -> ApiError:
    code = ErrorCode.HARD_CLASH if refusal.kind == "hard_clash" else ErrorCode.WEEK_REFUSED
    return ApiError(code, refusal.reason, refusal_out(refusal).model_dump(mode="json"))


def check_base(store: Store, base_revision: int | None) -> None:
    latest = store.latest_revision()
    if base_revision != latest:
        raise stale(latest)


# --- Conversions ----------------------------------------------------------------

def join_out(problems: Sequence[JoinProblem]) -> list[JoinProblemOut]:
    return [JoinProblemOut(kind=p.kind, rule_ids=p.rule_ids, at=p.at, detail=p.detail) for p in problems]


def refusal_out(refusal: Refusal) -> RefusalOut:
    return RefusalOut(
        week_start=refusal.week_start,
        kind=refusal.kind,
        reason=refusal.reason,
        conflicts=refusal.conflicts,
        unmet=refusal.unmet,
    )


def applied_out(outcome: ChangeOutcome) -> AppliedOut:
    return AppliedOut(
        revision=outcome.revision,
        results=list(outcome.results),
        join_problems=join_out(outcome.join_problems),
    )


# --- Changes ------------------------------------------------------------------

def prepare(
    store: Store, now: datetime, base_revision: int | None,
    add: Sequence[Rule] = (), remove: Sequence[str] = (), facts: Facts | None = None,
) -> PreparedChange:
    check_base(store, base_revision)  # before solving: a stale request is not worth solving
    try:
        prepared = prepare_change(store, now, add, remove, facts)
    except InvalidChange as error:
        raise ApiError(ErrorCode.INVALID_CHANGE, str(error)) from error
    if prepared.base_revision != base_revision:  # a change was saved during the check
        raise stale(prepared.base_revision)
    return prepared


def apply(
    store: Store, now: datetime, note: str, base_revision: int | None,
    add: Sequence[Rule] = (), remove: Sequence[str] = (), facts: Facts | None = None,
    preview_fingerprint: str | None = None,
) -> AppliedOut:
    prepared = prepare(store, now, base_revision, add, remove, facts)
    if prepared.refusal is not None:
        raise refused(prepared.refusal)
    if preview_fingerprint is not None and preview_fingerprint != prepared.fingerprint:
        raise ApiError(
            ErrorCode.PREVIEW_CHANGED,
            "Applying the change gives a different result than the preview. Nothing was saved; preview again.",
            {"fingerprint": prepared.fingerprint},
        )
    try:
        outcome = commit_change(store, prepared, now, note)
    except StaleRevision as error:
        raise stale(error.current_revision) from error
    return applied_out(outcome)


@app.post("/changes/preview", response_model=PreviewOut)
def preview_change(body: ChangeRequest, store: StoreDep) -> PreviewOut:
    """What the change would do. Saves nothing."""
    prepared = prepare(store, body.now, body.base_revision, body.add, body.remove, body.facts)
    return PreviewOut(
        accepted=prepared.accepted,
        base_revision=prepared.base_revision,
        fingerprint=prepared.fingerprint,
        results=list(prepared.results),
        join_problems=join_out(prepared.join_problems),
        refusal=None if prepared.refusal is None else refusal_out(prepared.refusal),
    )


@app.post("/changes", response_model=AppliedOut, status_code=201)
def apply_change(body: ChangeRequest, store: StoreDep) -> AppliedOut:
    """Make the change and save it as one revision, re-planning every week
    that has not ended."""
    return apply(
        store, body.now, body.note, body.base_revision, body.add, body.remove, body.facts,
        body.preview_fingerprint,
    )


@app.post("/rules", response_model=AppliedOut, status_code=201)
def add_rule(body: RuleRequest, store: StoreDep) -> AppliedOut:
    """Shortcut: a change that adds (or replaces) one rule."""
    note = body.note or f"add {body.rule.id}"
    return apply(store, body.now, note, body.base_revision, add=[body.rule])


@app.delete("/rules/{rule_id}", response_model=AppliedOut)
def remove_rule(rule_id: str, now: datetime, base_revision: int, store: StoreDep) -> AppliedOut:
    """Shortcut: a change that removes one rule."""
    if now.tzinfo is not None:
        raise ApiError(ErrorCode.INVALID_REQUEST, "now must be local time without an offset.")
    if rule_id not in {r.id for r in store.rules()}:
        raise ApiError(ErrorCode.NOT_FOUND, f"There is no rule {rule_id!r}.")
    return apply(store, now, f"remove {rule_id}", base_revision, remove=[rule_id])


@app.put("/facts", response_model=AppliedOut)
def set_facts(body: FactsRequest, store: StoreDep) -> AppliedOut:
    """Shortcut: a change that replaces the facts."""
    return apply(store, body.now, body.note or "update facts", body.base_revision, facts=body.facts)


# --- Reading rules, facts and revisions ---------------------------------------

def check_revision(store: Store, as_of: int | None) -> None:
    if as_of is not None and as_of not in {r.id for r in store.revisions()}:
        raise ApiError(ErrorCode.NOT_FOUND, f"There is no revision {as_of}.")


@app.get("/health", response_model=HealthOut)
def health(store: StoreDep) -> HealthOut:
    return HealthOut(schema_version=SCHEMA_VERSION, revision=store.latest_revision())


@app.get("/rules", response_model=list[Rule])
def list_rules(store: StoreDep, as_of: int | None = None) -> list[Rule]:
    check_revision(store, as_of)
    return store.rules(as_of=as_of)


@app.get("/facts", response_model=Facts)
def get_facts(store: StoreDep, as_of: int | None = None) -> Facts:
    check_revision(store, as_of)
    return store.facts(as_of=as_of)


@app.get("/revisions", response_model=list[RevisionOut])
def list_revisions(store: StoreDep) -> list[RevisionOut]:
    return [RevisionOut(id=r.id, made_at=r.made_at, note=r.note) for r in store.revisions()]


# --- Weeks --------------------------------------------------------------------

@app.get("/weeks", response_model=list[date])
def list_weeks(store: StoreDep) -> list[date]:
    return store.planned_weeks()


@app.post("/weeks/{week_start}", response_model=AppliedOut, status_code=201)
def plan_new_week(week_start: date, body: PlanWeekRequest, store: StoreDep) -> AppliedOut:
    """Plan a week that has not been planned yet."""
    check_base(store, body.base_revision)
    try:
        outcome = plan_week(store, week_start, body.now, base_revision=body.base_revision)
    except NotPlannable as error:
        raise ApiError(ErrorCode.NOT_PLANNABLE, str(error)) from error
    except StaleRevision as error:
        raise stale(error.current_revision) from error
    if outcome.refusal is not None:
        raise refused(outcome.refusal)
    return applied_out(outcome)


@app.get("/weeks/{week_start}", response_model=StoredWeekOut)
def get_week(week_start: date, store: StoreDep, version: int | None = None) -> StoredWeekOut:
    stored = store.schedule(week_start, version)
    if stored is None:
        if version is not None and store.versions(week_start):
            message = f"The week of {week_start} has no version {version}."
        else:
            message = f"The week of {week_start} was never planned."
        raise ApiError(ErrorCode.NOT_FOUND, message)
    return StoredWeekOut(
        week_start=stored.week_start,
        version=stored.version,
        revision=stored.revision,
        solved_at=stored.solved_at,
        schedule=stored.result,
    )


@app.get("/weeks/{week_start}/versions", response_model=list[VersionOut])
def week_versions(week_start: date, store: StoreDep) -> list[VersionOut]:
    history = store.version_history(week_start)
    if not history:
        raise ApiError(ErrorCode.NOT_FOUND, f"The week of {week_start} was never planned.")
    return [
        VersionOut(version=h.version, revision=h.revision, note=h.note, solved_at=h.solved_at, status=h.status)
        for h in history
    ]


if __name__ == "__main__":
    main()
