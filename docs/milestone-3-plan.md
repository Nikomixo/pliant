# Milestone 3: sleep (scenario 3) and goal priority

Status: done (commits `1100c33` to `bc434db`). See "Findings" at the end.

**Scenario 3:** at least 6 hours of sleep, ideally 8. On days off, don't flip the sleep schedule unless strictly necessary.

This milestone adds sleep that the solver plans, and the goal priority system described in CLAUDE.md ("Goal priority").

## Goals

Scenario 3 is split into two goals, the same way scenario 1 was split into two shift rules. Every goal then has exactly one category and one importance.

| Goal | Rule type | Category | What it asks for |
|---|---|---|---|
| "At least 6 hours, ideally 8" | `SleepRule` | sleep length | Hard minimum (6 h). Soft target (8 h). |
| "Don't flip on days off" | `SleepRhythmRule` | sleep rhythm | Keep sleep starting at the same time of day. |
| "4 workouts a week, evenly spaced" (milestone 2) | `SessionGoal` | exercise spacing | Hard count. Soft even spacing. |

## Sleep design

1. **One main sleep per day.** The solver places 7 sleeps a week, each starting on the 15-minute grid and lasting between the minimum (6 h) and the target (8 h). Nothing is gained by sleeping longer than the target. Naps and split sleep are not supported yet.
2. **Not tied to calendar days.** Sleeps are ordered, and each starts 12 to 36 hours after the previous one, so there is roughly one per day. Night-shift sleep crosses midnight in awkward places, so calendar days would fit badly.
3. **Same no-overlap constraint** as everything else, so sleep stays out of work, commute and exercise.
4. **Week edges.** The week is treated as a loop, as in milestone 2. If the last sleep runs past Sunday midnight, the overflow also blocks the matching early hours of this Monday, so nothing is scheduled there.
5. **Sleep rhythm.** The solver picks a usual bedtime. Each sleep pays a penalty for how far its start is from it, measured around the clock (23:00 and 01:00 are 2 hours apart). Each sleep is penalized on its own, so a forced change (an appointment on Tuesday) moves only Tuesday's sleep.
6. **Not met.** If a sleep of at least the minimum cannot fit, the sleep goal is reported as not met, with a reason.

### Days off: keep the rhythm, or flip

For the user's own scenario, "don't flip" means **keep the night-shift rhythm on days off** (sleep in the daytime) and only change it when something forces it. This is the default, and it is built in this milestone.

This does not fit everyone. Some night-shift workers sleep in the daytime on work days and at night on days off, and a user may ask for that. A `flip` option (a separate usual bedtime for days off) is **deferred**: it first needs a way to tell work-day sleeps from days-off sleeps, which is its own design problem. The rhythm rule has no days-off setting until then, so no unbuilt option can be stored.

## Goal priority

- The solver's config (`backend/app/config.py`) holds the default category order: **sleep length, then sleep rhythm, then exercise spacing**, plus a default importance for each category. It is the same every time and is never chosen by the LLM.
- Goals carry an optional `importance`: `must`, `high`, `normal`, `low`. If left out, the category default from the config is used.
- The solver ranks soft goals by importance first, then by category order.
- A goal that is not met is never dropped silently: it is reported with a reason.

### What importance applies to

| Goal | Always hard | Importance applies to | `must` means |
|---|---|---|---|
| Sleep length | The minimum (6 h) | The target (8 h) | Every sleep is at least the target |
| Sleep rhythm | Nothing | Staying near the usual bedtime | Every sleep starts exactly at the usual bedtime |
| Exercise | The session count, at every importance level until scenario 7 | Even spacing | Count is hard (as always for now); spacing is still optimized, ranked first among soft goals |

Even spacing cannot be a hard rule, so for exercise `must` only affects ranking until scenario 7 makes the count soft below `must`. The milestone 2 tests keep passing unchanged.

### Solving in priority order

Soft goals are solved in ranked passes. Each pass optimizes one goal, then locks in that goal's result as a constraint before the next pass runs. Lower-ranked goals can therefore never make a higher-ranked goal worse. With the default order:

1. Get as close to the 8-hour target as possible every night.
2. Keep the sleep rhythm steady, without losing any sleep.
3. Space exercise evenly, without losing sleep or rhythm.

- **Shared time limit.** The 10-second limit is shared across all passes: each pass gets what is left of it.
- **Locking in.** If a pass runs out of time, the best score it found is locked in and the final result is `feasible`, not `optimal`.
- **Repeatable.** Every pass uses one worker and a fixed seed, so repeated runs give the same schedule.
- **Hints.** Each pass starts from the previous pass's schedule, so later passes always have a valid starting point.

### What waits for later milestones

- `flip` to night sleep on days off.
- The LLM mapping new goals to categories (chat).
- Asking whether a day or deadline is fixed, and goals with deadlines as hard windows (chat; no such goal type exists yet).
- Detecting that two soft goals traded off, asking the user which wins, and storing the answer (scenario 7 and storage).
- Soft exercise count (scenario 7).

## Files

- `schema.py`: `Importance`, `GoalCategory`, `SleepRule`, `SleepRhythmRule`, `importance` on `SessionGoal`, and `UnmetGoal` (goal + reason). Results store `unmet` (goals with reasons); `unmet_goals` stays as a read-only list of their ids, so the milestone 2 tests are unchanged.
- `config.py`: default category order and default importances.
- `solver.py`: sleep placement, week-loop copy, rhythm penalty, ranked passes. The objective code may move to its own module if `solver.py` gets too long.
- `recurrence.py`: no changes expected.

No new dependencies.

## Tests

- **Schema:** sleep rule validation (minimum not above target, both on the 15-minute grid); importance values; unknown importance rejected.
- **Priority:**
  - With no importances given, the pass order is sleep length, rhythm, exercise spacing.
  - Ranking follows importance first, then category order (raising exercise to `high` puts it ahead of rhythm).
  - `must` on sleep length forces 8 hours; if that cannot fit, the result is infeasible and the goal is reported with a reason.
- **test_scenario3.py** (scenario 1 shifts, 30-minute commute):
  - 7 sleeps, each at least 6 hours; when there is room, all are 8 hours.
  - Sleep never overlaps work or commute.
  - **Days off keep the rhythm:** in the anchor week (off Sun, Mon, Tue) and the off week of 2026-12-14 (off Sat, Sun, Mon, Tue), every sleep starts at the same time of day as on work days.
  - **Flip only when necessary:** with a fixed appointment Tue 10:00 to 11:00, only Tuesday's sleep moves; it is still at least 6 hours and every other sleep keeps its start time.
  - **Squeezed day:** room for only 7 hours gives a 7-hour sleep, not infeasible. Less than 6 hours free gives infeasible, and the sleep goal is reported with a reason.
  - **Week edges:** nothing is scheduled in the Monday-morning overflow of Sunday's sleep.
  - **With exercise:** real sleep plus the exercise goal gives 4 sessions that never overlap sleep, work or commute, and the sleep results are the same as without exercise.
  - Same input, same schedule.
- Scenario 1 and scenario 2 tests unchanged.

## Out of scope

Naps or split sleep, wind-down buffers, `flip` on days off, the penalty for moving events between re-plans (scenario 4), soft exercise count (scenario 7).

## Findings

Things learned while building this milestone that later milestones need to handle.

1. **Without a movement penalty, unaffected sleeps can still move.** In the anchor week, any usual bedtime from 08:00 to 10:30 is equally good (home at 08:00, leave for work at 18:30). With no appointment the solver picks 08:00. With the Tuesday 10:00 appointment it picks 10:30 for the whole week, so Tuesday only has to move 30 minutes. Within that week only Tuesday is off-rhythm, which is what the test checks. Compared with the week before the appointment, though, every sleep moved. Scenario 4's movement penalty is what keeps unaffected events where they were.
2. **Sleep can end exactly when the commute starts.** Back-to-back is allowed, so the 10:30 bedtime above ends at 18:30, the moment the user leaves for work. A buffer for waking up and getting ready (and winding down before sleep) is out of scope here but will be needed.
3. **Ties are broken by later passes.** Exercise is optimized after sleep is locked in, and may pick a different bedtime among equally good ones (09:00 instead of 08:00 with exercise added). Sleep length and rhythm are never made worse, as the tests check.
4. **The `unmet` list replaces plain ids.** `ScheduleResult.unmet` holds each goal with its reason; `unmet_goals` is a read-only list of their ids so the milestone 2 tests stay unchanged.
5. **Goal model code moved to `goals.py`.** `solver.py` now coordinates (rule checks, model building, ranked passes, explanations), and `goals.py` holds the CP-SAT pieces for sessions and sleep.
