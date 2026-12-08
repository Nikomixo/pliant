# Milestone 3: sleep (scenario 3) and goal priority

Status: draft, approved in outline; open questions at the end.

**Scenario 3:** at least 6 hours of sleep, ideally 8. On days off, don't flip the sleep schedule unless strictly necessary.

This milestone also replaces the stand-in sleep events in the scenario 2 tests with real sleep the solver plans, and adds the goal priority system described in CLAUDE.md.

## Sleep design

1. **One main sleep per day.** The solver places 7 sleeps a week, each starting on the 15-minute grid and lasting between the minimum (6 h) and the ideal (8 h). Nothing is gained by sleeping longer than the ideal. Naps and split sleep are not supported yet (approved).
2. **Not tied to calendar days.** Sleeps are ordered, and each starts 12 to 36 hours after the previous one, so there is roughly one per day. Night-shift sleep crosses midnight in awkward places, so calendar days would fit badly.
3. **Same no-overlap constraint** as everything else, so sleep stays out of work, commute and exercise.
4. **Week edges.** The week is treated as a loop, as in milestone 2. If the last sleep runs past Sunday midnight, the overflow also blocks the matching early hours of this Monday, so nothing is scheduled there.
5. **Sleep rhythm ("don't flip on days off").** The solver picks a usual bedtime. Each sleep pays a penalty for how far its start is from it, measured around the clock (23:00 and 01:00 are 2 hours apart). Each sleep is penalized on its own, so a forced change (an appointment on Tuesday) moves only Tuesday's sleep.
6. **Not met.** If a sleep of at least the minimum cannot fit, the sleep goal is reported as not met, with a reason.

### Days off: keep the rhythm, or flip

For the user's own scenario, "don't flip" means **keep the night-shift rhythm on days off** (sleep in the daytime) and only change it when something forces it. This is the default.

This does not fit everyone. Some night-shift workers sleep in the daytime on work days and at night on days off, and a user may ask for that. The rhythm rule therefore has a days-off setting:

- `keep` (default): one usual bedtime for every day.
- `flip`: a usual bedtime for work days and a separate one for days off. (Scope: see open questions.)

## Goal priority

From CLAUDE.md ("Goal priority"):

- The solver's config (`backend/app/config.py`) holds the default category order: **sleep length, then sleep rhythm, then exercise spacing**, plus a default importance for each category. It is the same every time and is never chosen by the LLM.
- The LLM maps each new soft goal to the closest existing category (chat milestone).
- Goals carry an optional `importance`: `must`, `high`, `normal`, `low`. If left out, the category default from the config is used. `must` makes the goal a hard rule; the others are soft.
- The solver ranks soft goals by importance first, then by category order.
- A goal with a fixed day or deadline is a hard window; when unclear, the system asks (chat milestone).
- When goals conflict, the system reports it and asks the user which wins, then stores the answer (chat and storage milestones).
- A goal that is not met is never dropped silently: it is reported with a reason.

### Solving in priority order

Soft goals are solved in stages, in ranked order. Each stage optimizes one goal, then locks in that goal's best score before the next stage runs. Lower-ranked goals can therefore never make a higher-ranked goal worse. With the default order:

1. Get as close to the ideal sleep length as possible every night.
2. Keep the sleep rhythm steady, without losing any sleep.
3. Space exercise evenly, without losing sleep or rhythm.

The 10-second time limit is shared across the stages. A stage that runs out of time locks in the best score it found, and the result is `feasible`. One worker and a fixed seed keep results repeatable.

### What `must` means for each category

| Category | Soft (`high`/`normal`/`low`) | `must` |
|---|---|---|
| Sleep length | Get as close to the ideal as possible; minimum is always hard | Every sleep is at least the ideal |
| Sleep rhythm | Stay close to the usual bedtime | Every sleep starts exactly at the usual bedtime |
| Exercise spacing | Spread as evenly as possible | See open questions |

### What this milestone builds, and what waits

Built now:

- `config.py` with the default category order and default importances.
- The optional `importance` field on soft goals, and ranking by importance then category order.
- `must` turned into hard constraints.
- Staged solve in ranked order.
- Unmet goals reported with a reason (`unmet_goals` becomes a list of goal + reason, not just ids).

Waits for later milestones:

- LLM mapping new goals to categories (chat).
- Asking whether a day or deadline is fixed, and goals with deadlines (chat; no such goal type exists yet).
- Detecting that two soft goals traded off against each other, asking which wins, and storing the answer (scenario 7 and storage).

## Files

- `schema.py`: `SleepRule`, `SleepRhythmRule` (see open questions), `Importance`, `importance` on soft goals, `UnmetGoal`.
- `config.py`: default category order and importances.
- `solver.py`: sleep placement, week-loop copy, rhythm penalty, staged solve. The objective code may move to its own module if `solver.py` gets too long.
- `recurrence.py`: no changes expected.

No new dependencies.

## Tests

- **Schema:** sleep rule validation; importance values; unknown importance rejected.
- **Priority:** ranking follows importance, then category order; with no importances given, the order is sleep length, rhythm, exercise spacing; raising exercise spacing to `high` puts it ahead of rhythm; `must` on sleep length forces 8 hours (infeasible and reported if it cannot fit).
- **test_scenario3.py** (scenario 1 shifts, 30-minute commute):
  - 7 sleeps, each at least 6 hours; when there is room, as in this week, all are 8 hours.
  - Sleep never overlaps work or commute.
  - No flip on days off: every sleep starts at the same time of day, Sunday, Monday and Tuesday included.
  - Flip only when necessary: with a fixed appointment Tue 10:00 to 11:00, only Tuesday's sleep moves; it is still at least 6 hours and every other sleep keeps its start time.
  - Squeezed day: room for only 7 hours gives a 7-hour sleep, not infeasible. Less than 6 hours free gives infeasible, and the sleep goal is reported with a reason.
  - Week edges: nothing is scheduled in the Monday-morning overflow of Sunday's sleep.
  - Same input, same schedule.
- **test_scenario2.py:** stand-in sleep replaced by real sleep rules, all assertions kept, baseline comparison kept.
- Scenario 1 tests unchanged.

## Out of scope

Naps or split sleep, wind-down buffers, the penalty for moving events between re-plans (scenario 4), soft exercise count (scenario 7).

## Open questions

1. **Split sleep into two goals?** Recommended: "sleep at least 6, ideally 8" becomes a `SleepRule` (category: sleep length), and "don't flip on days off" becomes a `SleepRhythmRule` (category: sleep rhythm, with the days-off setting). Then every goal has exactly one category and one importance, matching how scenario 1 was split into two shift rules.
2. **`must` on exercise.** Even spacing cannot be a hard rule. Recommended: a session goal's importance covers the goal as a whole. `must` makes the session count hard; spacing stays an objective ranked at the goal's importance. Count is already hard in this milestone; scenario 7 makes it soft for `high`/`normal`/`low`.
3. **Days-off `flip` setting:** build it in this milestone, or record it in the schema plan and build it later? Recommended: later. It needs a way to tell work-day sleeps from days-off sleeps, which is its own design problem.
