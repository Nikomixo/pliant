# Architecture: modules, layers and allowed imports

How the backend is split into layers, what each module does, and which layer may import which. The rule is checked by `backend/tests/test_architecture.py`, so a wrong import fails the test suite instead of slowly eroding the design.

The point of the layers is CLAUDE.md's core rule: **the LLM never builds the schedule**. The solver is the only thing that builds a calendar, the store is the only thing that saves one, and the future LLM layer can only talk through the API's models, never to the solver.

## Layers

```
            llm  (future)
             │  only core and api_models
             ▼
   api ────► store ────► solver ────► core
    │          │                        ▲
    └──────────┴────────────────────────┘
```

| Layer | What it is | May import (inside `app`) | Third-party packages only this layer may import |
|---|---|---|---|
| **core** | The rule schema, fixed settings and the time model. Plain data and plain Python; no solver, no database, no web. | core | — |
| **solver** | Builds and solves a week with CP-SAT, explains changes, checks weeks join. | core, solver | `ortools` |
| **store** | Saves rules, facts and schedule versions (SQLite), and plans or re-plans stored weeks by calling the solver. Everything that writes goes through here. | core, solver, store | — (`sqlite3` is the standard library) |
| **api** | The HTTP layer: request and response models, endpoints, error codes. | core, store, api | `fastapi`, `starlette`, `uvicorn`, `dotenv` |
| **llm** (future) | Turns what the user says into proposed changes, asks clarifying questions, explains results. Proposes changes through the API; never edits rules or schedules itself. | core, and `api_models` only from api | `anthropic` |

Notes on the rules:
- **The api layer does not import the solver.** It goes through the store, which decides when to solve.
- **The llm layer may import `api_models` but no other api module**, so it sees the same request and response shapes a client sees, but cannot call the planner or open the store. `api_models` itself imports only core, so importing it pulls in nothing else.
- **Lower layers never import higher ones.** core imports nothing from `app` but core; the solver knows nothing of storage or HTTP.
- **Third-party packages are tied to layers** the same way: only the solver uses OR-Tools, only the api uses FastAPI, and only the llm layer will use the Anthropic SDK.
- Tests and demo scripts are outside the layers and may import anything.

## Module map

Paths are relative to `backend/app/`. Each layer has its own folder, and a module's layer is the folder it is in.

| Module | Layer | What it does |
|---|---|---|
| `core/schema.py` | core | Pydantic models for every rule kind (`FixedEvent`, `Override`, `Pause`, `SessionGoal`, `SleepRule`, `SleepRhythmRule`, `Buffer`), the `Rule` union, `Facts`, and the result models (`ScheduledEvent`, `Conflict`, `UnmetGoal`, `Change`, `ScheduleResult`, and `JoinProblem` for weeks that do not join). Everything the LLM proposes is validated against these. |
| `core/config.py` | core | Fixed solver settings: goal category order, default importance, move costs, pausability defaults, time limit, `MAX_PLANNED_WEEKS`. Never chosen by the LLM. |
| `core/recurrence.py` | core | The time model: minutes from the week start, expanding recurring rules (anchors, intervals, overnight events) into a week's occurrences, commute blocks, applying overrides and pauses to occurrences. |
| `solver/goals.py` | solver | CP-SAT variables and penalties for sleep (length, gap, rhythm) and exercise sessions (count, spacing), including the link to last week. |
| `solver/buffers.py` | solver | Buffer spans (a shift and its commutes as one event), buffer constraints and the report of unkept buffers. |
| `solver/priority.py` | solver | Ranks soft goals: importance first, then category order. |
| `solver/pauses.py` | solver | Pausability checks and what a pause does to a week (days blocked, session counts scaled, reports). |
| `solver/shortfall.py` | solver | Time accounting for goals that only partly fit: which rules take the time, and the reason text. |
| `solver/changes.py` | solver | Compares two schedules of the same week and explains each change with its cause. |
| `solver/boundary.py` | solver | Joins consecutive weeks: events carried in from last week, last week's ends, and `check_consecutive_weeks`. |
| `solver/solver.py` | solver | `solve_week`: builds the model from the rules, runs the ranked passes, and reads back the result. |
| `store/storage.py` | store | `Store`: SQLite tables for revisions, rules, facts and schedule versions; transactions. No solver code. |
| `store/planner.py` | store | `plan_week`, `prepare_change`, `commit_change`, `apply_change`: validate a change, re-plan stored weeks with the solver, save in one transaction, fingerprints, stale checks. |
| `api/api_models.py` | api | `ErrorCode` and its HTTP statuses; request and response models. Imports only core, so the llm layer may use it. |
| `api/main.py` | api | The FastAPI app: endpoints, error handlers, the store per request, settings, `python -m app.api.main`. |

## Current exceptions

Imports that break the rules today. They are listed in the test as known exceptions, so they are allowed, and **the list can only shrink**: the test holds a fixed ceiling (the exceptions that existed when the rules were introduced), fails if the list contains anything outside it, and fails if a listed exception has been fixed but is still listed. When one is fixed, it is removed from both the list and the ceiling. Nothing is ever added to the ceiling.

**None.** The one exception there was, `main.py` (api) importing `JoinProblem` from `boundary.py` (solver), was fixed by moving `JoinProblem`, a plain result type, into `schema.py` (core). The list and the ceiling are both empty, so no exception can be added.

No code was changed when this document was written.

## How the test works

`backend/tests/test_architecture.py` reads every module in `backend/app/` with Python's `ast` module (nothing is imported or run) and collects its `import` and `from ... import` statements, including relative ones. Then it checks:
- every module is in a layer folder (a module's layer is its folder; add new modules to the module map here)
- every import from `app` is allowed for the importing module's layer
- every third-party package tied to a layer is only imported by that layer
- the known exceptions still exist (remove them from the list once fixed)

Any module placed in `app/llm/` belongs to the llm layer automatically.

## Refactor: one folder per layer (done)

Done on the branch `refactor-layers` as five labeled commits, `refactor(layers) 1/5` to `5/5`, before milestone 12. It was not a milestone. The plan below is kept as it was carried out.

**Not done yet.** A pure move: files change folders and import lines change; no function, behavior or test assertion changes.

Target:

```
backend/app/
  core/     schema.py, config.py, recurrence.py
  solver/   solver.py, goals.py, buffers.py, priority.py, pauses.py,
            shortfall.py, changes.py, boundary.py
  store/    storage.py, planner.py
  api/      main.py, api_models.py
  llm/      (empty until the LLM milestone)
```

Steps:
1. **Fix the known exception first**, in its own commit. Done: `JoinProblem` moved into `schema.py` (core), so `main.py` no longer imports from the solver, and the exception list and ceiling are empty.
2. **Record a baseline:** the pytest count (357 today) and the output of both demo scripts, saved to files outside the repo.
3. **Move one layer per commit**, core first, then solver, store, api. Each commit:
   - `git mv` the files, so `git log --follow` keeps their history
   - rewrite the import lines (for example `from app.schema` becomes `from app.core.schema`) in `app`, the tests and the demo scripts
   - add an `__init__.py` to the new folder (empty: no re-exports, so every import says where it comes from)
   - run pytest: the same number of tests pass
4. **Update what names paths:** the architecture test maps layers by folder instead of by file (a module's layer is its folder, so the table in the test disappears); `python -m app.main` becomes `python -m app.api.main` in the README and `main.py`'s docstring; CLAUDE.md's layout. Milestone plans stay as written: they describe the code as it was.
5. **Check nothing changed:** the same pytest count passes, and both demo scripts print exactly the baseline output (`diff` shows nothing).

Choices for then:
- `solver/solver.py` stutters in imports (`from app.solver.solver import solve_week`). Keeping the name makes the refactor a pure move. Renaming it (for example to `solver/week.py`) is clearer but is a rename; it can be its own commit after the move.
- `boundary.py`'s `check_consecutive_weeks` is plain Python used by the planner and tests, while the rest of the module feeds the solver. It could move to store later; the pure move keeps it in solver.
