# Milestone 11: HTTP API over storage and planner

Status: done and closed (code: commits `7a81fcb`, `32a5ca9` and `fdbe499`; closing checklist: 384 tests pass, docs updated). See "Findings" at the end.

**Problem:** the store and planner (milestone 10) can only be used from Python. The chat layer and the frontend need an HTTP interface, and a change must be checkable before it is saved: the chat layer shows the user what would happen ("your Tuesday sleep moves to 11:00 because of the doctor") and only saves after they agree.

**Now:** a thin FastAPI app in `backend/app/main.py`. Every endpoint is a few lines that validate the request, call `storage.py` or `planner.py`, and turn the result into JSON. No scheduling logic lives in the API.

## Design

### 1. Endpoints

All request and response bodies are pydantic models, so FastAPI validates them and documents them at `/docs`.

| Method and path | What it does |
|---|---|
| `GET /health` | `{"status": "ok", "schema_version": 1, "revision": <latest or null>}`. Opens the database, so a broken file shows here. |
| `GET /rules?as_of=<revision>` | The rules in force now, or at a past revision. |
| `GET /facts?as_of=<revision>` | The facts now, or at a past revision. |
| `GET /revisions` | Every revision: id, time, note. |
| `POST /changes/preview` | A proposed change (see 2). Solves every affected week and returns what would happen, with a fingerprint. **Saves nothing.** |
| `POST /changes` | The same body, plus an optional `preview_fingerprint`. Solves, saves, and returns the new revision and weeks. |
| `POST /rules` | Shortcut for a change that adds or replaces one rule (D1). |
| `DELETE /rules/{rule_id}?now=...&base_revision=...` | Shortcut for a change that removes one rule (D1). |
| `PUT /facts` | Shortcut for a change that replaces the facts (D1). |
| `GET /weeks` | Mondays of all planned weeks. |
| `POST /weeks/{week_start}` | Plan a new week (`plan_week`). Not in the request list, but without it nothing can be planned through the API. Body: `{"now": ..., "base_revision": ...}`. |
| `GET /weeks/{week_start}?version=<n>` | One week's schedule: the current version, or an older one. Includes the version's `changes` (with causes), `conflicts`, `unmet`, `paused` and `missing_facts`, all already in `ScheduleResult`. |
| `GET /weeks/{week_start}/versions` | The week's history: for each version its number, revision, revision note, time solved and status. Not the full schedules. |

### 2. A change request

```json
{
  "now": "2026-12-08T12:00:00",
  "note": "doctor on Tuesday",
  "base_revision": 3,
  "add": [{"kind": "fixed_event", "id": "doctor", ...}],
  "remove": ["old-rule"],
  "facts": {"commute_minutes": 30},
  "preview_fingerprint": "9f2c..."
}
```

- `add` items are validated against the `Rule` union by their `kind`, exactly as the store does, so the LLM's proposals pass the same schema whichever path they take.
- `now` is required (D2). The API never reads the clock, like the planner. See section 7 for what it means.
- `base_revision` is required and may be `null` only while nothing is stored (D3). A preview checks it too: a preview of an outdated state is of no use.
- `preview_fingerprint` is optional and only read by `POST /changes` (section 3).

### 3. Preview and apply share one path

`planner.apply_change` today solves and then saves. It is split in two:
- `prepare_change(store, now, add, remove, facts) -> PreparedChange`: validates, solves every week that has not ended, checks the joins, and records the revision it read. It only reads.
- `commit_change(store, prepared, note) -> ChangeOutcome`: writes it in one transaction, after checking that the latest revision is still the one `prepare_change` read.

`apply_change` becomes `prepare` then `commit`, so its existing tests stay as they are. `POST /changes/preview` only prepares, and `POST /changes` prepares and commits.

Apply solves again instead of reusing a stored preview (D4). The solver uses one worker and a fixed seed, so the same rules give the same schedule. The one exception is a week that hits the solver's time limit (status `feasible`), which may come out differently.

**Fingerprint.** So the user never gets something other than what they agreed to, every prepared change has a fingerprint: a SHA-256 of the base revision, the change itself (rules added, ids removed, new facts) and the solved weeks. A preview returns it; `POST /changes` may send it back as `preview_fingerprint`. If the re-solve's fingerprint differs, nothing is saved and the answer is `409 preview_changed`, with the new fingerprint, so the caller previews again and shows the user the new result.
- The note and `now` are left out: the note is only a label, and `now` is always a little later at apply time. Anything `now` actually changes shows up in the solved weeks.
- Lists are sorted before hashing. Sets (such as a pause's rule ids) are dumped in an order that differs between Python processes, and a preview and its apply may run in different processes.

### 4. Concurrent changes

Two changes that are prepared at the same time and then both saved would each have re-planned the old weeks, and the second would silently undo the first's re-planning. So:
- The API compares `base_revision` with the latest revision before solving, and `commit_change` compares again inside the write transaction. Either mismatch answers `409 stale_revision` with the current revision, and the caller previews again.
- Write transactions start with `BEGIN IMMEDIATE`, so SQLite lets one writer through at a time.
- `plan_week` gets the same check, so a week is never saved from rules that changed while it was being solved.

### 5. Errors

Every error has the same shape:

```json
{"error": {"code": "hard_clash", "message": "The week of 2026-12-14 cannot be planned: hard rules clash (dentist and shift-weekly).", "details": {...}}}
```

**All error codes are listed in one place**, the `ErrorCode` enum with its HTTP status in `api_models.py`. The API returns no other code, and the tests check every one:

| Code | Status | When | `details` |
|---|---|---|---|
| `invalid_request` | 422 | The body or query fails the schema (a bad rule, a missing field, a time with an offset). FastAPI's own 422 is reshaped to this format. | `errors`: field path, message and type for each. The submitted values are left out. |
| `invalid_change` | 422 | The schema passes but the rule set does not: an override or buffer naming a missing rule, removing a missing rule, a pause of a protected rule without acknowledgment, a change that changes nothing. | `{}` |
| `hard_clash` | 409 | A week is infeasible: hard rules clash. | The refusal: `week_start`, `conflicts` (each with both rule ids and the overlap start and end) and `unmet`. That is what the chat layer needs to offer an override or a pause. |
| `week_refused` | 409 | The solver refuses a week outright, for example an override of a shift that has already started. | `week_start`. |
| `stale_revision` | 409 | `base_revision` is not the latest revision. | `{"current_revision": n}` |
| `preview_changed` | 409 | The re-solve differs from the previewed one. | `{"fingerprint": "<new>"}` |
| `not_plannable` | 409 | `POST /weeks/...` for a week already planned, ended, out of order, or past the cap, or before any rules exist. | `{}` |
| `not_found` | 404 | Unknown week, version, revision, rule id or path. | `{}` |

A stale revision and a hard clash are different codes: the first means "preview again", the second "change the request". The planner's `Refusal` gets a `kind` (`hard_clash` or `week_refused`) for the same reason. The planner raises `ValueError` subclasses (`InvalidChange`, `NotPlannable`) and a `StaleRevision` exception that carries the current revision, so the API never guesses from message text. Existing tests that expect `ValueError` still pass.

D5: a preview that would be refused still answers 200, with `accepted: false` and the refusal filled in. The request worked; the answer is "this would clash". `POST /changes` answers 409.

### 6. Responses

- **Preview** (`200`): `accepted` (would apply save it), `base_revision`, `fingerprint` (null if not accepted), `results` (one `ScheduleResult` per re-planned week, each with its change list and causes, conflicts and unmet goals), `join_problems` and `refusal`. The field is `accepted`, not `committed`: a preview never commits.
- **Apply** (`201`): `revision`, `results` and `join_problems`. Refusals are errors (section 5), so it needs no status field.
- `Refusal`, `JoinProblem` and the planner's outcomes are dataclasses; the API has pydantic response models that mirror them, so the planner and boundary modules need no pydantic changes.

### 7. Settings, time, logging and running

- **Settings** come from the environment, with `.env` loaded at startup by `python-dotenv` (already in `requirements.txt`): `PLIANT_DB` (from milestone 10) and `PLIANT_PORT` (default 8000).
- **What `now` means.** Time zones are not handled yet (`time-model.md`). `now` is the user's local wall-clock time, with no offset, on the same clock as the rules: "7 PM" in a rule and `now` = `...T19:00:00` mean the same moment. The client sends its own local time. A `now` with an offset or `Z` is refused (`invalid_request`), since converting it would need a time zone the app does not have. This also means the API is only right for a user who stays in one time zone, and is off by an hour around daylight saving changes (known gap 1).
- **Bound to localhost only.** `python -m app.main` starts uvicorn on `127.0.0.1`; there is no host setting (D6). **Authentication (and HTTPS) is needed before the API is exposed beyond this machine.** Until then anyone who can reach the port can read and change the calendar. This is said in the module docstring and in the README.
- **CORS** is off now. When the frontend is built, it will be allowed for localhost origins only.
- **No request bodies are logged.** The app adds no logging. Uvicorn's access log writes the method, path, query and status (for example `DELETE /rules/doctor?now=...`), never bodies. Validation errors do not echo submitted values back either. A test checks that a request's note and rule title appear in no log record.
- **One database connection per request.** A FastAPI dependency opens a `Store` and closes it after the response. The connection is opened with `check_same_thread=False`, because FastAPI may run the dependency and the endpoint on different threads of its pool; one request still uses it one call at a time.

### 8. Slow requests

A change re-plans up to 9 weeks (the current one and `MAX_PLANNED_WEEKS` ahead), and a week takes up to 10 seconds (`TIME_LIMIT_SECONDS`). In practice a week takes about a second, but a request can be slow. Endpoints are plain `def` functions, so FastAPI runs them on its thread pool and the server stays responsive. Background jobs wait until they are needed.

## Files

- `backend/app/main.py` (new): the app, endpoints, error handlers, settings, the `Store` dependency, `python -m app.main`.
- `backend/app/api_models.py` (new): `ErrorCode` and its statuses, request and response models.
- `backend/app/planner.py`: `PreparedChange`, `prepare_change`, `commit_change`, `fingerprint`, `Refusal.kind`, `InvalidChange`, `NotPlannable`, `StaleRevision`, and a base-revision check in `plan_week`. No change in behavior for existing callers.
- `backend/app/storage.py`: `BEGIN IMMEDIATE`, `check_same_thread=False`, `revisions()` and `version_history(week)`.
- `requirements-dev.txt` (new): `-r requirements.txt` and `httpx` (D7). `httpx2` in `requirements.txt` stays as it is.
- `.env.example`: `PLIANT_PORT`.
- `README.md` (new, short): how to install, run the tests and the API, and the authentication warning.

## Tests

`backend/tests/test_api.py`, with `TestClient` and a temporary database per test (`PLIANT_DB` set to `tmp_path / "test.db"`). The rules and dates are those of the planner tests. Planner tests for the split and the fingerprint go in `test_planner.py`, and storage tests for the new reads in `test_storage.py`.

- **Health:** 200 with schema version 1 and revision null on an empty database.
- **Preview saves nothing:** a full `store.dump()` is identical before and after a preview of the doctor change, and the preview's results and fingerprint equal what `POST /changes` then saves and returns.
- **Preview of a clash:** 200, `accepted: false`, the refusal names the week, both rule ids and the overlap times, and nothing is saved.
- **Apply:** 201 with the new revision. `GET /weeks/2026-12-14` shows version 2, with only Tuesday's sleep moved and the change naming `doctor`. `GET /weeks/2026-12-14/versions` lists both versions with their notes, and `?version=1` still returns the first.
- **Fingerprint:** apply with the preview's fingerprint saves. Apply with the fingerprint of a different previewed change answers `preview_changed` with the new fingerprint and saves nothing. Planner: the fingerprint ignores the order of a pause's rule ids.
- **Every error code** has a test, and a check that the tested codes are exactly the members of `ErrorCode`. Each refusal and validation test also checks that the database is unchanged.
- **Stale revision:** two changes previewed on the same base; the first saves and the second gets `stale_revision` with the current revision. Planner: `commit_change` refuses when the revision moved between prepare and commit.
- **Shortcuts:** `POST /rules`, `DELETE /rules/{id}` and `PUT /facts` each create one revision and re-plan, like the full change.
- **Rules and facts as of a revision** match what the store returns.
- **Nothing logs bodies:** with logging captured at DEBUG, a change's note and a rule's title appear in no record.
- **Settings:** `PLIANT_DB` chooses the file, and the server is set to bind to `127.0.0.1`.
- Every existing test unchanged.

## Not in this milestone

- Authentication, HTTPS, users and multiple calendars. **Needed before any exposure beyond localhost.**
- The chat layer (the LLM endpoint). It calls preview and apply.
- CORS (localhost only, with the frontend) and the frontend.
- Undo (milestone 10, section 2).
- Pagination: the lists are small for one user.

## Later milestones

The LLM layer (the chat layer) is milestone 12 and the general `Modify` rule (`milestone-6-plan.md`) milestone 13; the frontend follows (`roadmap.md`). The folder refactor in `design/architecture.md` is not a milestone; it is done as separate commits before milestone 12.

## Decisions (approved)

- **D1. Shortcut endpoints.** `POST /rules`, `DELETE /rules/{id}` and `PUT /facts` are thin wrappers over a change, so they still re-plan, need `now` and `base_revision`, and can be refused. The chat layer uses `/changes`, because one user request can change several rules at once and must be one revision.
- **D2. `now` is always required**, with no server-clock default.
- **D3. `base_revision` is required on every write** (and on previews).
- **D4. Apply solves again**, guarded by the optional fingerprint (section 3), instead of saving a stored preview.
- **D5. Status codes:** a refused preview answers 200 with `accepted: false`, a refused apply answers 409, and a saved apply answers 201.
- **D6. No host setting.** The bind address is fixed at `127.0.0.1` until authentication exists.
- **D7. `httpx` as a test dependency**, in `requirements-dev.txt`.

## Findings

1. **Preview and apply agreed in every test.** The fingerprint only differed where a test made it differ on purpose. The solver's single worker and fixed seed make re-solving on apply safe in practice.
2. **The stale check runs three times:** before solving (a stale request is not worth solving), right after `prepare_change` reads the store (a change saved between the two), and under the write lock in `commit_change`. Only the last one is needed for correctness; the first two save a pointless solve and give the error sooner.
3. **Status codes of the shortcuts.** `POST` endpoints that save answer 201; `PUT /facts` and `DELETE /rules/{id}` answer 200 with the same body.
4. **A wrong HTTP method** answers `invalid_request` with status 405, the only code whose status is not the one in `ERROR_STATUS`. Unknown paths answer `not_found`.
5. **What the access log shows.** No bodies, but paths and queries: `DELETE /rules/{id}?now=...&base_revision=...` puts a rule id and a time in the log. Rule ids are short labels (`doctor`), not the user's words; the note and the rule titles never reach the log (tested).
6. **A run of the real server** (`python -m app.main`) bound to 127.0.0.1 and answered `/health`. It also caught an ungrammatical 404 message, now fixed.
7. **Test time:** the 29 API tests add about 27 seconds; the suite is 357 tests in about 90 s. Most of it is solving. If it keeps growing, the slowest scenario tests could be marked and skipped in quick runs.
