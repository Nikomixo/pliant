# Milestone 7: impossible request (scenario 7)

Status: done (commits `43f5788` to `daeb286`). See "Findings" at the end.

**Scenario 7:** more exercise than the free time allows. The system warns and names the conflicting rules instead of breaking a hard rule.

**Before:** if the sessions did not fit, the whole result was `infeasible`, with no schedule at all. **Now:** the solver schedules as many sessions as fit, keeps every hard rule, and reports the shortfall together with the rules that take up the time.

## Design

### 1. The count gives way only to hard rules

- "Free time" is time not used by fixed events, commutes, the sleep minimum, and other `must` goals.
- If every session fits in it, nothing changes: earlier schedules stay identical.
- If not, the count drops to the most that fits, and the week is solved as usual with that count. Spacing, move costs, pauses and frozen time all work as before.
- A **`must` session goal keeps its full count.** If it does not fit, the result is `infeasible` with an explanation, as before: `must` makes it a hard rule.

### 2. Finding the count

- The normal passes run first. Only if they find the week infeasible does the count search run, so the normal path is untouched.
- **Base:** fixed events, every non-session goal's hard part, and `must` session goals at their full count. If the base does not fit, the problem is not exercise: the existing `explain_unmet` report runs, as before.
- **Search:** for each normal session goal, most important first, a binary search finds the most sessions that still fit with the base and the goals already counted (about 4 small solves per goal). A higher-ranked goal keeps as many sessions as it can; lower-ranked goals get what is left. Pauses and frozen time apply first: the search starts from the paused week's count and never goes below the sessions already done.
- **Shared time limit:** the count search and the passes after it share the one `TIME_LIMIT_SECONDS` deadline. Each check gets the time left (at most 2 seconds).
- **Deterministic:** each check runs with one worker and a fixed seed, plus a deterministic work limit (CP-SAT's `max_deterministic_time`). A check that runs out of work counts as "does not fit" the same way on every run. Only a check cut off by the wall-clock deadline (a very slow machine) could differ between runs, the same caveat as the existing passes.

### 3. Naming the conflicting rules

- `UnmetGoal` gets two new fields:
  - `conflicts_with`: the hard rules that take time this week, largest first
  - `sessions_placed`
- The time each rule takes is counted from its events this week, with a commute counted under its shift. Sleep counts its 6-hour minimum each day. Higher-ranked session goals that kept sessions are listed too.
- The reason tells the two causes apart:
  - **not enough free time:** "only 3 of 7 sessions fit: they need 42 h and about 24 h are free; the time goes to sleep (42 h minimum), shift-weekly (37.5 h), …"
  - **enough time, but in pieces too short:** "… the free time comes in gaps shorter than a 2-hour session"

### 4. When exercise cuts sleep below its target

The count still beats the 8-hour sleep target: exercise may cut sleep down to the 6-hour minimum, as before. This is now reported, never silent:
- After solving, if sleep falls short of its target, the solver checks how short it would be without the session goals (one small solve with the same fixed events).
- If exercise makes it shorter, an `UnmetGoal` for the sleep rule says by how much, with the session goals in `conflicts_with`. Goals ranked above sleep are named too.
- A shortfall forced by fixed events alone is not reported, as before (milestone 3's squeezed-week test expects no unmet goals there). Whether to report it is noted for later.

**Deferred: "which goal wins".** CLAUDE.md asks the system to report a conflict between goals, ask the user which wins, and store the answer. The sleep report above is the "report" half. Asking, and storing the answer (most likely as a goal's importance, or a new count category ranked against sleep), is a later milestone. Until then the fixed behavior is that the session count beats the sleep target.

### 5. The change list

With a previous schedule, a session dropped because the count fell names whatever now occupies its old slot (for example a new shift). If nothing does, it names the `conflicts_with` rules, with the "only k of N fit" reason.

## Files

- `schema.py`: `UnmetGoal.conflicts_with` and `UnmetGoal.sessions_placed`.
- `solver.py`: the count search, the reports, the sleep check, the shared deadline for checks.
- `changes.py`: the cause of a dropped session.

No new dependencies. No config changes.

## Tests

- **Schema:** the new `UnmetGoal` fields default to empty or None.
- **Two earlier tests** asserted the old "fail completely" behavior for normal goals:
  - `test_scenario2.py::test_goal_that_cannot_fit_is_named`
  - `test_scenario3.py::test_goals_that_only_fail_together_are_all_reported`

  Their exercise goals become `must`, with a docstring saying why. Not one assertion changes: `must` goals still fail completely. The normal-goal versions move to `test_scenario7.py`.
- **test_scenario7.py** (scenario 1 shifts, on week of 2026-12-21, 30-minute commute, sleep and rhythm):
  - **Too many long sessions** (7 of 6 hours): solved, with fewer sessions. No hard rule broken: every shift is in place, nothing overlaps, every sleep is at least 6 hours.
  - **The report:** exercise is unmet with "only k of 7"; `conflicts_with` names `shift-weekly`, `shift-sat` and `sleep`; `sessions_placed` equals the sessions in the schedule.
  - **The most that fit:** one more session does not fit.
  - **Normal-goal versions of the two old tests:**
    - sessions that fit nowhere: solved with 0 sessions, and the reason says the gaps are too short
    - sleep and exercise that only fail together: sleep keeps its minimum; only exercise is unmet
  - **Sleep cut by exercise:** a count that fits only by shortening sleep reports a sleep `UnmetGoal` naming `exercise`. A shortfall from fixed events alone is not reported.
  - **`must`:** an impossible `must` exercise goal is still `infeasible`.
  - **Two session goals:** the higher-ranked one keeps its sessions first.
  - **Partial pause plus an impossible count:** the paused week's scaled count is reduced further, no session starts on a paused day, and both the pause report and the unmet report are present.
  - **Previous schedule:** adding a shift that forces a session out names the shift as the cause.
  - **Shared time limit:** with no time left, the count search still returns a valid schedule, marked `feasible`.
  - **Repeatable:** the same input gives the same result.
- Every other earlier test is unchanged.

## Not in this milestone

- Asking which goal wins and storing the answer (see 4).
- Reporting a sleep shortfall caused by fixed events alone.
- More or longer sessions than the minimum ("at least four" still schedules exactly four when they fit).
- The general `Modify` rule (now milestone 13, outlined in `docs/milestone-6-plan.md`).

## Findings

1. **Too much exercise now gives a schedule.** In the week of 2026-12-21, seven 12-hour sessions give 4 sessions and the report "only 4 of 7 sessions fit: they need 84 h and about 72 h are free; the time goes to sleep (42 h), shift-weekly (40.5 h), shift-sat (13.5 h)". Shifts, commutes and the sleep minimum are untouched. Seven 10-hour sessions (70 h, under the 72 h free) give 5, and the reason correctly says the free time comes in gaps that are too short.
2. **Earlier schedules are identical.** The count search only runs when the normal passes find the week infeasible, so every earlier test passes unchanged. The two all-or-nothing tests now use `must` goals; their assertions did not change.
3. **Sleep cut by exercise is reported (condition a).** With 12 free hours a day and seven 5-hour sessions, all 7 sessions are placed and sleep drops to 7 hours. A sleep `UnmetGoal` names `exercise`: "7 h short of the 8-hour target … without it, 0 h short". Only the part exercise adds is blamed on it. A shortfall the fixed events force alone is still not reported (milestone 3's squeezed-week test). In the normal-goal version of the "fail together" test, sleep can therefore also be reported, for its target, naming exercise, never for its minimum. This is more than the plan's "only exercise is unmet".
4. **Paused weeks count against the scaled count.** With the exercise goal paused Monday to Wednesday, the report says "only 1 of 4 sessions fit", matching the pause report's 4. The first version of the time accounting counted paused days twice ("about 0 h are free"); now only time outside the paused days counts (23.5 h free).
5. **Dropped sessions name what took their slot.** A one-off 21-hour course on Tuesday drops the count from 4 to 2. The dropped Tuesday session names `course`. A dropped session whose old slot a moved sleep now fills names `sleep`, by the same overlap rule as milestone 4.
6. **Time limit and determinism (condition d).**
   - The count search and the passes after it share the one `TIME_LIMIT_SECONDS` deadline.
   - Each check also has a deterministic work limit, so a check cut short is cut short the same way on every run. If any check does not finish, the result is marked `feasible`, not `optimal`.
   - With no time at all, the result is still a valid `feasible` schedule.
   - The same input gave the same result on repeated runs. Only a check cut off by the wall clock on a very slow machine could differ, the same caveat as the existing passes.
7. **The search is cheap.** Scenario 7's impossible weeks solve in about 0.2 seconds, and the whole scenario 7 test file runs in about 1.5 seconds.
