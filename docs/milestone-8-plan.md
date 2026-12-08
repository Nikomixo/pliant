# Milestone 8: consecutive weeks join up

Status: done (commits `c562f3d` to `6ac27b1`). See "Findings" at the end.

**Problem** (`known-gaps.md`, gap 1 when this plan was written): each week is solved as a loop that repeats forever. Monday's early morning holds a copy of this week's own Sunday-night sleep, the 12-36 hour gap between sleeps wraps from Sunday to this Monday, and exercise spacing measures its last gap from Sunday back to this Monday. The week actually planned before is never consulted, so:
- **Overlaps at the boundary.** In scenario 7, the week of 2026-12-14 ends with exercise Sun 12:00 PM to Mon 12:00 AM, while the week of 2026-12-21 starts with a (copied) sleep Sun 8:00 PM to Mon 4:00 AM.
- **Bedtime drift.** In the base schedule the bedtime is 9:00 AM one week and 9:30 AM the next, with nothing causing it.
- Nothing stops this week's late-Sunday sleep from running into an event early next Monday that only exists next week (a one-off, a biweekly shift).

**Now:** `solve_week` can be given last week's final schedule, and always sees next Monday's fixed events. A separate function checks that two weekly schedules join up.

## Design

### 1. `last_week`: the real start of the week

```python
solve_week(rules, week_start, facts, previous=None, frozen_before=None, last_week=None)
```

- `last_week` is the final schedule of the week before (`week_start` minus 7 days), or `None`. A different week raises `ValueError`. It is separate from `previous`, which is the old version of *this* week.
- **Carried-in events.** Last week's sleeps and sessions that run past Sunday midnight become fixed blocks on Monday morning. Only events of goals in the current rules are carried in. Fixed events still come from the rules, as today (a Sunday-night shift is already expanded onto Monday).
- **No copy.** With `last_week`, the wrapped copy of this week's last sleep is gone; the carried-in blocks replace it.
- **Sleep gap.** This week's first sleep starts 12 to 36 hours after last week's last sleep, instead of after this week's own Sunday sleep.
- **Rhythm.** Last week's bedtimes count in the steady-rhythm penalty alongside this week's. They cannot move, so they pull the usual bedtime toward last week's; it only changes when this week forces it. A `must` rhythm still only fixes this week's bedtimes to one time of day, so a change of shifts between weeks never makes it infeasible.
- **Spacing.** Each session goal also pays for the gap from last week's last session to this week's first, with the same formula as the other gaps (pauses count as before).
- **The end of the week is unchanged.** The 12-36 hour gap and the spacing still wrap from Sunday to this Monday, as the best guess of what next week looks like.
- **Without `last_week` nothing changes.** The loop stays for the first week ever planned, and every existing test stays as it is.
- If `last_week` has no sleep or no sessions of a goal (it was infeasible, or the goal was paused), that part simply has no link to last week.

### 2. Clashes with last week

The rules may change after last week was planned, so a carried-in event can overlap one of this week's fixed events (for example, a new one-off at Monday 02:00 under last week's Sunday-night sleep). This is reported as a normal `Conflict` naming both rules, and the week is `infeasible`. Last week is not re-planned on the quiet: it is usually already partly lived.

### 3. Next Monday as fixed context

`expand_week` already looks at the Monday after the week, then drops it. Now that day's fixed occurrences (with their commutes) are kept as fixed context:
- They are in the model, so this week's late-Sunday sleep cannot overlap them.
- They are not in the result's events: they belong to next week.
- A conflict between two context occurrences is not reported (it is next week's); one between a context occurrence and this week's event is.
- One day is enough: the latest this week's events can end is a 12-hour sleep starting Sunday 23:45, and sessions must end inside the week.
- Next week's movable events (sleeps, sessions) are never passed to the solver.

### 4. Checking two weeks

`check_consecutive_weeks(first, second)` in a new module `boundary.py` takes two weekly schedules (the second starting 7 days after the first) and returns a list of problems, each with a kind, the rule ids, a time and a sentence:
- `overlap`: two events overlap. An event that appears in both weeks (one running across Sunday midnight) is counted once.
- `carry_over`: an event of the first week that runs into the second is missing from the second, or the second shows an event before its start that the first week does not have (such as the old copy).
- `sleep_gap`: two consecutive sleeps start less than 12 or more than 36 hours apart, the solver's own limits.
- `exercise_gap`: for each session goal, the gap from the first week's last session to the second week's first is under half or over twice the ideal gap (one week divided by the second week's session count), *and* shorter (or longer) than every gap inside the two weeks. Only the boundary gap is checked: inside a week, spacing is the solver's soft goal. The second condition is there because sessions that barely fit (scenario 7) are packed back to back inside the weeks too, and a boundary just as packed is not a failure to join. A goal paused in either week is skipped.

It is plain Python with no solver, for tests and later for storage to check what it saves.

### 5. Deferred: forward re-planning

When week N changes after week N+1 was planned, week N+1 must be re-solved with `last_week` set to the new week N and `previous` set to the old week N+1, so it changes as little as possible. Doing that automatically needs stored weeks, so it is deferred to the storage milestone. Until then, callers re-solve week N+1 themselves.

## Files

- `recurrence.py`: next Monday's occurrences as context.
- `goals.py`: `LastWeek` (last week's sleep starts and last session per goal); sleep gap and rhythm from last week; the extra spacing gap; `spacing_score` gets the same option.
- `boundary.py` (new): carried-in events and `LastWeek` from a schedule, and `check_consecutive_weeks`.
- `solver.py`: the `last_week` argument, context and carried-in occurrences, conflicts, reading events.

No new dependencies. No config changes.

## Tests

- **Next Monday's context** (busy 06:00-20:00 daily, sleep 6-8 h): a one-off Monday 02:00-03:00 in the week of 2026-12-21 shortens the week of 2026-12-14's Sunday-night sleep so it ends by 02:00; the one-off is not in that week's events.
- **`check_consecutive_weeks`** on hand-built schedules: each kind of problem, and none for a clean pair.
- **Goals on a bare model:** the spacing gap from last week's last session; `spacing_score` with it.
- **`test_week_boundary.py`** (weeks of 2026-12-14 and 2026-12-21):
  - base scenario solved in order: no problems from the check, same bedtime both weeks
  - scenario 7 solved in order: no problems; solved without `last_week` the check finds the overlap
  - exercise alone, last week ending with a Sunday 23:00 session: the first session this week is a full ideal gap later
  - a clash with last week's carried-in sleep is a conflict naming `sleep` and the new event
  - a `must` rhythm still solves when last week's bedtime differs
  - `last_week` for the wrong week raises
- Every existing test unchanged.

## Not in this milestone

- Forward re-planning (see 5).
- Solving more than one week in one model.
- Daylight saving time (`time-model.md`).

## Findings

1. **Every scenario joins up.** Solving the weeks of 2026-12-14 and 2026-12-21 in order, `check_consecutive_weeks` finds no problems for the base rules or any of scenarios 4 to 7. The base bedtime is 9:00 AM in both weeks; before, the second week picked 9:30 AM (a tie the first week's bedtimes now break).
2. **The loop copy was taking real time.** In scenario 7's on week, the copied Sunday sleep (Sun 20:00 to Mon 04:00) blocked Monday morning, which was really free: the first week's last session ends at Monday 00:00 and its last sleep at Sunday 12:00. Linked, the week fits 5 sessions instead of 4 and cuts sleep the same way as the week before. This explains `known-gaps.md` gap 13: the remaining difference (6 vs 5 sessions) is the extra Saturday shift.
3. **The exercise-gap check needed a second condition.** In scenario 7, sessions are packed back to back inside both weeks, so the 12-hour gap across the boundary is under half the ideal (33.6 h) but no worse than the gaps inside. A boundary gap is now flagged only if it is also worse than every gap inside the two weeks.
4. **Next Monday's events are merged into blocks.** Two of next Monday's events that clash with each other would make one no-overlap constraint infeasible for this week. They only keep this week's events out, so overlapping ones are merged; the clash is left for next week to report.
5. **Sessions never carry over today.** Sessions must end inside their week, so only sleeps run into the next Monday. `carried_in` handles sessions anyway, in case that changes.
6. **A `must` rhythm ignores last week.** It only holds this week to one bedtime (`RhythmParts.must_part`). Last week's bedtimes stay in the soft penalty, so a change of shifts between weeks never makes a `must` rhythm infeasible.
7. **Earlier results are unchanged.** Without `last_week` the week is still a loop, and next Monday's context changed none of the earlier tests' schedules.
8. **Test time.** The earlier tests take about the same time (31 s including the new goal tests); the two new test files add about 6 s.
