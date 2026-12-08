# Pliant

Pliant is an adaptive scheduling assistant. The user states rules and changes in plain language (typed or spoken), and Pliant builds and maintains their calendar, re-planning on the spot when life changes. This is an M.S. project, so code should be readable and explainable.

## Core architecture rule

The LLM never builds the schedule. It handles the conversation only:
- turns what the user says into structured rules (proposed changes)
- asks clarifying questions, but only when the missing answer would change the schedule
- explains what changed and which rule caused it

Everything the LLM proposes is validated against a schema before it is stored. A constraint solver (Google OR-Tools CP-SAT) builds the schedule from the stored rules and facts. The solver output is the only source of truth for the calendar. The LLM can read rules, facts, and the current schedule, but cannot edit them directly.

## Stack

- Backend: Python, FastAPI, pydantic (rule schema), OR-Tools CP-SAT (solver), pytest
- Storage: SQLite to start (rules, facts, schedule versions)
- LLM: Anthropic API, called only from the backend. The API key lives in `.env` and never in the repo.
- Frontend (later): React, mobile-first (single narrow column), installable as a PWA
- Later: Google Calendar sync, voice input

## Behavior the solver must support

- Hard rules (work shifts, appointments, no overlaps, travel time) are never violated.
- Soft rules (exercise count and spacing, sleep range) are optimized.
- Overnight events that cross midnight are one event, not two.
- Recurrence with an anchor, such as "every other Saturday starting this Saturday".
- Temporary overrides: pause rules for a date range, then restore them.
- On any change, re-plan the whole week against all rules. A small penalty on moving events avoids pointless reshuffling.
- Relative timing ("after work", "before my shift") resolves to the actual event and moves when that event moves.
- Missing information (for example commute time) is asked for once and then stored as a fact.

## Goal priority

The user decides which soft goals matter most. When they have not said, the solver uses a default.

- **Default order.** The solver's config holds an ordered list of goal categories: sleep length, then sleep rhythm, then exercise spacing. It is written down and the same every time, never chosen by the LLM.
- **Categories.** The LLM maps each new soft goal to the closest existing category. Each category has a default importance in the config.
- **Importance.** Goals carry an optional importance field: `must`, `high`, `normal` or `low`. `must` makes the goal a hard rule; the others are soft.
- **Ranking.** The solver ranks soft goals by importance first and breaks ties by category order.
- **Fixed days and deadlines.** A goal with a fixed day or deadline is a hard window. When it is unclear whether a day or deadline is fixed, the system asks.
- **Conflicts.** When goals conflict, the system reports it and asks the user which wins, then stores the answer.
- **Nothing is dropped silently.** A goal that is not met is always reported with a reason.

## Reference scenarios (use these as tests)

1. Shifts: 7:00 PM to 7:30 AM the next morning on Wed, Thu, Fri, and every other Saturday starting this Saturday.
2. Exercise: at least four sessions a week, at least one hour each, spaced as evenly as possible, never during work, commute, or sleep.
3. Sleep: at least 6 hours, ideally 8. On days off, do not flip the sleep schedule unless strictly necessary.
4. Appointment: a doctor's appointment next Tuesday at 10 AM. The week re-balances and the change is explained.
5. Late start: "I'm starting work two hours late today." Only the start moves: the shift becomes 9:00 PM to 7:30 AM, and the end time and the commute home stay unchanged. Sleep stays at least 6 hours, and unrelated events do not change. A late or early start moves the start only by default; when it is unclear whether the end moves too, the LLM asks.
6. Out of town: "Next week I'm out of town." Normal rules pause for those dates and return afterward.
7. Impossible request: more exercise than the free time allows. The system warns and names the conflicting rules instead of breaking a hard rule.

## Working agreements

- Plan first. For anything larger than a small fix, propose a plan and wait for approval.
- Work in small vertical slices. The first milestone is a solver that schedules scenario 1 and passes tests, before any chat or UI work.
- Write tests for solver behavior, using the reference scenarios.
- Mark a test `@pytest.mark.slow` if it takes 0.5 s or more (it solves weeks). During development run the quick subset, `pytest -m "not slow"`; run the full suite before every commit.
- Ask before adding a new dependency.
- Keep functions small and explain non-obvious solver constraints in comments.
- Never commit secrets. Use `.env` and keep `.env.example` up to date.
- Commit often with clear messages.
- Keep imports inside the layers in `docs/design/architecture.md`; `backend/tests/test_architecture.py` enforces them. The LLM layer never imports the solver.
- **Closing checklist** for every milestone, after its code is committed:
  1. Run pytest and report the result.
  2. Update `docs/capabilities.md` (status, covering tests, milestone; only mark a capability built if a test covers it), `docs/known-gaps.md` with anything the build exposed, `README.md` with how to run anything new and its settings, and the status line at the top of the milestone's plan.
  3. Update this file's layout and milestone status.
  4. Update `docs/roadmap.md`.
  5. Commit each doc change separately.

## Status

Milestones 1 to 11 are done: the solver (reference scenarios 1 to 7, consecutive weeks, buffers), storage (milestone 10) and the local HTTP API (milestone 11). What comes next, in order, is in `docs/roadmap.md`; what the system can and cannot do is in `docs/capabilities.md` and `docs/known-gaps.md`.

## Layout

```
pliant/
  CLAUDE.md
  README.md               # setup, running the tests, demos and the API
  .env.example
  .gitignore
  pytest.ini
  requirements.txt        # app dependencies
  requirements-dev.txt    # plus test-only dependencies (httpx)
  backend/
    app/                  # flat for now; one folder per layer is planned
                          # (docs/design/architecture.md has the module map)
      schema.py config.py recurrence.py            # core
      solver.py goals.py buffers.py priority.py
      pauses.py shortfall.py changes.py boundary.py  # solver
      storage.py planner.py                          # store
      main.py api_models.py                          # api
    data/                 # the SQLite database (ignored by git)
    tests/                # pytest; reference scenarios, storage, API, layers
  demo/                   # scripts that print solved weeks
  frontend/               # later
  docs/
    milestone-N-plan.md   # one plan per milestone, with findings
    capabilities.md known-gaps.md roadmap.md time-model.md
    design/architecture.md
```
