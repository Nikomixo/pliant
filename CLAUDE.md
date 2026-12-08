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

## Reference scenarios (use these as tests)

1. Shifts: 7:00 PM to 7:30 AM the next morning on Wed, Thu, Fri, and every other Saturday starting this Saturday.
2. Exercise: at least four sessions a week, at least one hour each, spaced as evenly as possible, never during work, commute, or sleep.
3. Sleep: at least 6 hours, ideally 8. On days off, do not flip the sleep schedule unless strictly necessary.
4. Appointment: a doctor's appointment next Tuesday at 10 AM. The week re-balances and the change is explained.
5. Late start: "I'm starting work two hours late today." The shift becomes 9:00 PM to 9:30 AM, sleep stays at least 6 hours, and unrelated events do not change.
6. Out of town: "Next week I'm out of town." Normal rules pause for those dates and return afterward.
7. Impossible request: more exercise than the free time allows. The system warns and names the conflicting rules instead of breaking a hard rule.

## Working agreements

- Plan first. For anything larger than a small fix, propose a plan and wait for approval.
- Work in small vertical slices. The first milestone is a solver that schedules scenario 1 and passes tests, before any chat or UI work.
- Write tests for solver behavior, using the reference scenarios.
- Ask before adding a new dependency.
- Keep functions small and explain non-obvious solver constraints in comments.
- Never commit secrets. Use `.env` and keep `.env.example` up to date.
- Commit often with clear messages.

## Layout

```
pliant/
  CLAUDE.md
  README.md
  .env.example
  .gitignore
  requirements.txt
  backend/
    app/          # main.py (API), schema.py (rules), solver.py
    tests/
  frontend/       # later
  docs/           # proposal, rubric, test notes
```
