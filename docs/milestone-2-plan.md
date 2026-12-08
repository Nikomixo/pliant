# Milestone 2: exercise (scenario 2)

Status: approved.

**Scenario 2:** at least four sessions a week, at least one hour each, spaced as evenly as possible, never during work, commute, or sleep.

This is the first time the solver has to choose times. Commute is a fact we don't have yet, and sleep is scenario 3. The plan handles both without pulling scenario 3 into this milestone.

## Design

1. **New rule type: `SessionGoal`.** General enough for "work out 4x/week" or "practice piano 3x/week". Fields: `id`, `title`, `category`, `min_sessions_per_week`, `session_minutes`. Each session is exactly `session_minutes` long: nothing in the objective rewards longer sessions yet.
2. **A `kind` field on every rule** (`"fixed_event"` or `"session_goal"`), so the solver accepts one mixed list of rules and LLM proposals can be validated against the right type.
3. **Sessions are movable intervals.**
   - Each session's start is a variable on a 15-minute grid anywhere in the week, so times stay human and the model stays small.
   - Sessions join the existing no-overlap constraint, so they stay out of every fixed event. Back-to-back is allowed.
   - Sessions are ordered (session 1 before session 2, and so on) so the solver does not search the same schedule in a different order.
4. **"Evenly spaced".**
   - Gaps are measured between session start times.
   - The week is treated as a loop: the gap from the last session to the first session of next week counts.
   - The ideal gap is the week length divided by the number of sessions (42 hours for 4).
   - The objective minimizes the sum of squared differences from that ideal, so one very long gap costs more than several slightly-off gaps.
   - The loop is an assumption; once past schedules are stored, use the real last session of the previous week.
5. **Commute.** A new `Facts` model holds `commute_minutes`. The solver adds a fixed commute block right before and right after every work occurrence; these appear on the calendar and are part of the no-overlap constraint. If there is a work rule but no commute fact, the solver uses 0 minutes and returns `missing_facts=["commute_minutes"]`, the hook the chat layer will use to ask once.
6. **Sleep for now.** Tests use fixed sleep events (new `SLEEP` category) as a stand-in, so "never during sleep" is tested through the same no-overlap rule. Milestone 3 replaces them with real sleep variables. Until then the solver could put a workout at 3 AM if no sleep events are given.
7. **When exercise does not fit.** The session count is a hard requirement in this milestone. If the fixed events alone are fine but adding sessions makes the model infeasible, the result names the goal. CLAUDE.md calls exercise count a soft rule; scenario 7 makes it soft properly (optional sessions, shortfall penalty, warning).
8. **Same answer every time.** CP-SAT runs with one worker and a fixed random seed, so the same input gives the same schedule.
9. **Time limit.** The solver stops after about 10 seconds. If it has a schedule but has not proven it is the best, the result is `feasible`. Tests on scenario-sized cases accept `optimal` or `feasible`.
10. **Output changes.** `ScheduledEvent` gets a `category`; `ScheduleResult` gets `missing_facts`.

## Files

- `schema.py`: `SessionGoal`, the `kind` field, a `Rule` union, `Facts`, new categories (exercise, commute, sleep), output fields.
- `recurrence.py`: commute blocks built from work occurrences.
- `solver.py`: small functions for fixed intervals, session intervals, the spacing objective, and reading results back.
- Tests: schema tests for `SessionGoal` and `Facts`, recurrence tests for commute, new `test_scenario2.py`.
- Scenario 1 tests: only the `solve_week` call signature changes. No scenario 1 assertion is loosened.

No new dependencies.

## Tests for scenario 2

1. **Empty week, 4 sessions:** all four gaps are exactly 42 hours (the one exact check on the spacing math).
2. **Scenario 1 shifts + 30-minute commute + stand-in sleep:** exactly 4 sessions of 60 minutes inside the week; none overlaps work, commute or sleep; status `optimal` or `feasible`.
3. **Spacing quality:** the solver's spacing score is better than a naive baseline that puts each session in the earliest free 15-minute slot.
4. **Commute:** a missing commute fact is reported; when given, commute blocks sit right before and after each shift.
5. **Exercise does not fit:** a fully booked week makes the result infeasible and names the exercise goal.
6. **Same answer twice:** solving the same input twice gives the same schedule.

## Decisions (approved)

1. Session count is hard for now, soft in scenario 7.
2. Fixed stand-in sleep events in tests until milestone 3.
3. Missing commute: solve with 0 minutes and flag it.
4. Spacing: sum of squared differences from the ideal gap.

Additions from review:

- Solver time limit of about 10 seconds, returning `feasible` when it runs out with a schedule; scenario-sized tests accept `optimal` or `feasible`.
- Spacing quality is tested against a naive earliest-free-slots baseline, not hand-checked.
- Scenario 1 assertions are not loosened; only the call signature is updated.
- Schema, recurrence, and solver are committed separately, with pytest run before each commit.

## Out of scope

Real sleep (scenario 3), the movement penalty (needs stored past schedules), sessions longer than the minimum, and soft exercise count with warnings (scenario 7).
