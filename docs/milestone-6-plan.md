# Milestone 6: out of town (scenario 6)

Status: done (commits `d76b3d7` to `1d33c98`). See "Findings" at the end.

**Scenario 6:** "Next week I'm out of town." Normal rules pause for those dates and return afterward. "Today" is Tue 2026-12-08, so next week is Mon 2026-12-14 to Sun 2026-12-20.

What is new is a **date range in which chosen rules do not apply**. The rules themselves stay stored and unchanged, so they return by themselves afterward. The same tool covers cancelling one occurrence ("I'm not working today"): a pause of one rule for one day.

## Design

### 1. A new rule type: `Pause`

```python
Pause(id="trip", rule_ids={"shift-weekly", "shift-sat", "exercise"},
      first_day=date(2026, 12, 14), last_day=date(2026, 12, 20))
```

- **Always explicit.** A pause lists the ids of the rules it pauses, at least one. There is no "pause everything" mode.
- Both days are included, and `last_day` may not be before `first_day`.
- `acknowledged` (default false) confirms that the user agreed to pause a protected rule (see 2).
- Pauses never edit the rules they pause, so they are temporary by construction.
- Turning "next week" into dates is the LLM's job, as for overrides.

### 2. Which rules can be paused

Each rule has a **pausability**:
- `pausable`: may be paused.
- `protected`: essential, such as taking medication. It may only be paused when the pause is `acknowledged`.
- `never`: may not be paused at all.

The default comes from the rule's category, in `config.py`:

| Category | Default |
|---|---|
| work, appointment, exercise, commute | pausable |
| medication (new category) | protected |
| sleep | never |

- Fixed events and session goals have an optional `pausable` field that overrides the default for that rule, for example an on-call shift marked `protected`.
- A per-rule value can never loosen `never`: sleep is not pausable whatever the rule says.
- Sleep and rhythm rules have no such field. They are always `never`. You still sleep while away, and keeping the usual bedtime matches "do not flip the sleep schedule on days off".

### 3. The chat layer proposes, the user confirms

The engine never decides what to pause. For "I'm out of town", the chat layer proposes a pause list from the defaults (every pausable rule; never a protected or `never` rule) and asks the user to confirm it in one question, since the answer changes the schedule. Only after the user explicitly confirms a protected rule does the chat layer set `acknowledged`. The LLM cannot set it on its own: the flag is checked again here before anything is stored.

### 4. What a pause does

- **Fixed events:** an occurrence is skipped if it *starts* on a paused day (an overnight shift belongs to the day it starts, as for overrides). Its commute blocks disappear with it. A Tuesday night shift still ends Wednesday morning even if the pause starts on Wednesday.
- **Session goals (exercise):**
  - No session starts on a paused day.
  - The weekly count scales with the days not paused, rounded up because the goal says "at least": `ceil(count * days not paused / 7)`. With 4 sessions: 3 days away gives 3, a whole week away gives none.
  - Even spacing ignores paused days: gaps are measured as if those days were cut out of the week. Otherwise the loop formula would push the sessions to the very edges of the free days.
- **Overrides:** an override on a day its rule is paused is refused. Nothing happens that day to override.
- Overlapping pauses are allowed; their days simply combine.

### 5. Reporting: nothing dropped silently

`ScheduleResult` gets a `paused` list with one entry for each pause and rule that affects this week:
- the paused days within this week
- for session goals, the reduced count ("3 of 4 sessions")
- a **warning when a pause cancels a one-off event.** If every date a fixed event can happen on falls inside the pause (a one-off appointment, or a rule whose `until` is reached during the pause), the event does not come back afterward: it is cancelled, not postponed. The chat layer should ask whether the user meant to reschedule it.

This is reported even without a previous schedule.

### 6. Causes in the change list

- A removed shift or commute whose day is paused names the pause: "paused by 'trip' from 2026-12-14 to 2026-12-20".
- A session removed because the count dropped, or moved because its old slot is on a paused day, names the pause.
- Every other change follows milestone 4 and 5's cause rules.

### 7. Checks: `check_pauses(rules)`

A pause is refused if any of its rules:
- does not exist
- is a pause or an override
- is `never` pausable (sleep, rhythm)
- is `protected` and the pause is not `acknowledged`

It also refuses an override on a paused day of its rule. The storage and chat layer can call it before saving, and the solver raises the same errors.

### 8. The current time (`frozen_before`)

- The past stays frozen: sessions that already happened on a now-paused day are kept. Paused days only block the future, and the count never drops below the sessions already done.
- Pausing a shift that has already started is refused, as for overrides. A pause the previous schedule already shows (the occurrence is not in it) passes.

## Files

- `schema.py`: `Pause` (in the `Rule` union), `Pausability`, `EventCategory.MEDICATION`, the `pausable` field on `FixedEvent` and `SessionGoal`, `PausedRule`, `ScheduleResult.paused`.
- `config.py`: default pausability for each category.
- `pauses.py` (new, plain Python): effective pausability, `check_pauses`, which days are paused, the scaled count, the `paused` reports.
- `recurrence.py`: `expand_week` skips paused occurrences.
- `goals.py`: sessions blocked from paused days, the scaled count, spacing with paused days cut out.
- `solver.py`: calling the checks, passing pauses through, pauses in `check_not_started`.
- `changes.py`: a pause as a cause.

No new dependencies. No new exchange rates.

## Tests

- **Schema:** `Pause` validation (empty rule list, last day before first day), `acknowledged` defaults to false, the per-rule `pausable` field.
- **Pausability:**
  - category defaults: work and exercise pausable, medication protected, sleep never
  - a per-rule value overrides the default (work marked protected, medication marked pausable)
  - a per-rule value cannot loosen `never` (a fixed sleep event marked pausable is still never)
  - sleep and rhythm rules are always never
- **check_pauses:**
  - a pausable rule passes
  - a protected rule is refused without `acknowledged` and passes with it
  - sleep, rhythm, an unknown rule, a pause and an override are refused
  - an override on a paused day is refused
- **Recurrence:** paused occurrences and their commutes are dropped; an overnight shift starting the day before the pause stays; the day after the pause is back to normal.
- **Goals:** the scaled count (no days, some days and all days paused); no session starts on a paused day; with no pause, the spacing penalty is unchanged.
- **test_scenario6.py:**
  - **Whole week away (14 to 20 Dec):** no work, commute or exercise; seven 8-hour sleeps at one bedtime (not flipped); `paused` reports each rule, exercise with 0 of 4 sessions.
  - **Changes from the normal schedule:** exactly the removed shifts, commutes and sessions, all naming `trip`; every sleep is identical.
  - **Rules return:** the week of 21 Dec (Saturday shift included) is identical to solving it with no pause, and so is the current week of 7 Dec.
  - **Partial week (Thu 17 to Sat 19):** Wednesday's overnight shift stays; Thursday and Friday shifts are gone; 3 sessions, none starting on a paused day, reported as 3 of 4.
  - **Pause spanning two weeks (Fri 18 to Tue 22):** each week handles only its own part.
  - **"I'm not working today":** a one-day pause of `shift-weekly` on Wed 16 removes only that shift and its commutes; it is accepted as of 12:00 and refused as of 20:00 (the shift has started).
  - **Protected rule:** a medication rule in the pause is refused unless acknowledged.
  - **One-off warning:** a pause covering the doctor's appointment removes it and warns that it will not come back.
  - **Trip cancelled:** deleting the pause brings everything back.
  - **Repeatable:** the same input gives the same result.
- Earlier test files are unchanged.

## Not in this milestone

- Time zones while traveling.
- Travel days themselves (a flight as an event).
- A pause that starts or ends partway through a day.
- Naming the deleted pause when a cancelled trip brings rules back. Those events read "new event from rule ...", because the old pause is not visible in the previous schedule. Storage can fix this.

## Later: milestone 13 outline, a general `Modify` rule

A pause is one kind of temporary change. Milestone 13 generalizes it (milestone 7 is scenario 7, the impossible request; milestone 8 joins consecutive weeks; milestone 9 adds buffers; milestone 10 adds storage; milestone 11 adds the API; milestone 12 adds the LLM layer):

```python
Modify(id="recovery", rule_id="sleep", first_day=..., last_day=...,
       changes={"target_minutes": 600})
```

- **Rule id, a date range, and parameter changes**, each validated against the target rule's own model (the changed rule must still pass its validators).
- Examples: a temporary sleep target or a sleep window, a different exercise count, a different commute while staying elsewhere. The commute is a fact, not a rule, so a temporary fact change needs its own target type.
- **Pause is the "disable" case.** A `Pause` is the same shape (rules, a date range) with "does not apply" as the change. Milestone 6 keeps the date range logic, the pausability checks and the reports in `pauses.py` so a `Modify` can reuse them: pausability then also limits which parameters may change, and a protected rule needs acknowledgment for any change.
- **Open question: the return-to-work transition.** After time away, a night-shift worker's sleep may need to shift back before the first shift, and a user may want night sleep while away. Should the solver plan a gradual change in bedtime across the days before the return, and how many days ahead? This also touches the deferred "flip to night sleep on days off" option and time zones.
- Rules for overlapping modifications of the same parameter (refuse, or the later one wins) need deciding.

## Findings

1. **Away all week: only the paused events go.** In the week of 2026-12-14 the change list is exactly 13 removals (3 shifts, 6 commutes, 4 sessions), all naming `trip`. All seven sleeps stay exactly as they were, one bedtime, 8 hours each. The weeks before and after are identical to solving with no pause.
2. **Spacing over the free days works as intended.** Away Thursday to Saturday, the 3 sessions land on Monday, Tuesday and Wednesday about 32 hours apart. Sunday counts as free time in the gap back to Monday, so nothing is pushed to the edges of the trip.
3. **The past stays put.** Pausing Friday to Sunday as of Friday noon keeps the three sessions already done and only drops Saturday's. The count becomes 3, never below what was already done.
4. **A pause already in the schedule passes later.** As with overrides, re-solving after the paused shift's normal start does not fail, because the previous schedule no longer contains it.
5. **Commute causes use the shift's day or the day before.** A removed commute names a pause of its shift on the commute's own day or the day before, since the trip home after an overnight shift starts the next morning. This only runs for commutes that were actually removed, so an unchanged trip home is never blamed.
6. **One-off events.** A pause that covers every date of a fixed event (a one-off appointment, or a rule ending during the pause) removes it and warns that it is cancelled, not postponed. The chat layer should ask whether the user meant to reschedule it.
7. **The test suite takes longer**: about 30 seconds instead of 19, mostly from the scenario 6 solves.
