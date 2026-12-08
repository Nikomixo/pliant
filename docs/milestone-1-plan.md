# Milestone 1: fixed recurring events and scenario 1

Status: approved and done (commits `fbad920` to `bec08ce`).

## Goal

Take the stored rules for reference scenario 1, expand them into concrete events for a given week, place them in a CP-SAT model, and return a schedule that tests check against exact times.

Scenario 1 has no decisions for a solver to make, because every event is fixed. The value of this milestone is the setup: the time model, the schema, recurrence expansion, the model skeleton, and how a result is reported. Milestone 2 (exercise) then only needs to add variables to a model that already works.

## Key design decisions

1. **Time model.** The planning week runs from Monday 00:00 local time, and times are whole minutes from that point. The solver works only with integers, and datetimes are converted back only in the output. Local times have no timezone for now; see [time-model.md](time-model.md) for the daylight-saving gap.
2. **Scenario 1 is two rules, not one complex rule:**
   - `Work shift`: Wed, Thu, Fri, every week
   - `Work shift`: Sat, every 2 weeks, starting from the anchor date 2026-12-12

   This keeps the recurrence model simple (weekdays + interval + anchor), and it is also how the LLM would naturally split the sentence later.
3. **Overnight events are stored as a start time and an end time.** If the end time is at or before the start time, the event ends the next day. That rule is worked out in one place and never stored as a separate field. Each occurrence is one interval, for example Sat 19:00 to Sun 07:30. An event where the end equals the start is rejected, because it could mean 0 or 24 hours.
4. **No hidden "today".** The expansion and solver functions always receive `week_start` and the anchor date as arguments, so tests give the same result every time. ("Today" in the tests is Tue 2026-12-08, so "this Saturday" is 2026-12-12.)
5. **Events at the edges of the week.** Expansion includes any occurrence that overlaps the week, so a Sunday-night shift from the week before shows up on Monday morning. Each occurrence belongs to the day it starts.
6. **Conflicts between hard rules.** If two fixed events overlap, the solver returns `status="infeasible"` and the IDs of the clashing rules instead of raising an error. For fixed events a pairwise overlap check gives that explanation directly. Scenario 7 will switch to CP-SAT assumption literals to find conflicting rules.

## Files

```
pytest.ini                      # pythonpath = backend, testpaths = backend/tests
backend/app/schema.py           # pydantic models (rules + solver output)
backend/app/recurrence.py       # rule + week -> concrete occurrences (pure, no solver)
backend/app/solver.py           # occurrences -> CP-SAT model -> ScheduleResult
backend/tests/test_schema.py
backend/tests/test_recurrence.py
backend/tests/test_scenario1.py
```

`recurrence.py` is an addition to the layout in CLAUDE.md, so that date logic can be tested without the solver.

## Schema

- `Weekday`: an enum from MON to SUN, numbered like `date.weekday()`.
- `Recurrence`: `weekdays` (non-empty), `interval_weeks` (>= 1), `anchor`, `until`. An anchor is required when the interval is greater than 1 and must fall on a listed weekday.
- `FixedEvent`: `id`, `title`, `category`, `start_time`, `end_time`, `recurrence`. Computed: `duration`, `crosses_midnight`.
- `ScheduledEvent`, `Conflict`, `ScheduleResult` for output.
- All models use `extra="forbid"` and `frozen=True`, so an LLM proposal with an unknown field fails validation.

## Solver

`solve_week(rules, week_start) -> ScheduleResult`:

1. Expand rules into occurrences, in minutes.
2. Check for overlaps; if any, return infeasible with the conflicting rules named.
3. One fixed interval per occurrence (start variable with a single-value domain) and `AddNoOverlap` across all of them.
4. Solve, read starts back from the solver, convert to datetimes, sort.

## Tests

- **Schema:** overnight shift is 12h30 and crosses midnight; rejects end == start, empty weekdays, interval 2 without anchor, anchor on an unlisted weekday, unknown fields.
- **Recurrence:** anchor week has 4 shifts (Saturday shift is one event ending Sunday 07:30); the week after has 3; two weeks after has 4; no Saturday shift before the anchor; a Sunday-night event carries into Monday.
- **Scenario 1:** exact `(start, end)` lists for an on week and an off week; Friday and Saturday shifts do not conflict; overlapping fixed rules return `infeasible` naming both rules without raising.

## Repo cleanup done in this milestone

- `requirements.txt` re-saved as UTF-8 (it was UTF-16 from PowerShell); `pandas` kept.
- `.env.example.txt` renamed to `.env.example`.
- `.gitignore` typo `__pychache__/` fixed; `.pytest_cache/` added.
- First commits made on `main`.

## Out of scope

Soft rules and the objective, the movement penalty, overrides and pauses, relative timing, SQLite, FastAPI and the LLM.
