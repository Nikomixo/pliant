# Milestone 5: late start (scenario 5)

Status: done (commits `bcb6706` to `735013f`). See "Findings" at the end.

**Scenario 5:** "I'm starting work two hours late today." Only the start moves: the shift becomes 9:00 PM to 7:30 AM, and the end time and the commute home stay unchanged. Sleep stays at least 6 hours, and unrelated events do not change.

**Correction (during the milestone):** the first version of this plan had the end move too (9:00 PM to 9:30 AM). A late start moves the start only. This is now the default, also in CLAUDE.md.

Milestone 4 already keeps unrelated events in place. What is new is a **one-day change to a recurring rule** that leaves the rule itself alone, and a **current time**: the change is made partway through the week, and nothing that has already started may move.

## Design

### 1. A new rule type: `Override`

It changes one occurrence of a fixed event:

```python
Override(id="late-start", rule_id="shift-weekly", date=date(2026, 12, 16),
         start_time=time(21))
```

- **Start only by default.** `end_time` is optional. Left out, the occurrence keeps the rule's end time, so "starting two hours late" only needs the new start. The LLM fills in an end time only when the user says the end moves too, and asks when that is unclear.

- `date` is the day the occurrence starts. An overnight shift that starts Wednesday evening belongs to Wednesday.
- New times follow the same rule as `FixedEvent`: if the end is at or before the start, the event ends the next day. A new start equal to the end is refused (it would be 0 or 24 hours).
- The override replaces that one occurrence. Every other date uses the normal rule, so the change is temporary by construction.
- Commute blocks are built after overrides are applied, so they move with the shift automatically.
- Turning "today" into a date and "two hours late" into a new start time is the LLM's job.

### 2. The shift keeps its identity

The overridden shift is still a `shift-weekly` event, so the change list shows the shift as moved instead of one event removed and an unrelated one added. Scheduled events get an optional `override_id`, which names the override that set their times.

### 3. Causes for fixed events

A fixed event moves because a rule told it to, not because something took its old slot.
- A fixed event changed by an override, and its commute, name the override as their cause.
- Movable events keep milestone 4's overlap rule, so causes chain. With an override that also moves the end, Thursday's sleep would overlap the later trip home and name the shift, and the shift's change names the override. In scenario 5 itself only the start moves, so the late start takes over nothing but free evening time and nothing else needs to move.

### 4. Checking overrides

An override is an error if any of these is true:
- its rule does not exist
- its rule is not a fixed event
- the rule has no occurrence on that date (for example an off-week Saturday of the biweekly shift)
- another override already targets the same occurrence
- the occurrence has already started (see 5)

`check_overrides(rules, frozen_before=None)` finds these. The storage and chat layer can then refuse an override before it is saved, and the solver raises the same errors.

### 5. The current time: `frozen_before`

`solve_week(..., previous=..., frozen_before=datetime)` re-plans as of that moment.
- **Already started:** every sleep and session in the previous schedule that started before `frozen_before` keeps its exact start and length, including one still in progress.
- **No new events in the past:** no other sleep or session may start before `frozen_before`.
- **Overrides:** an override for an occurrence that started before `frozen_before` is refused. Changing a shift that is already under way ("staying two hours late") is a later feature.
- **Needs a previous schedule:** without one, the past is unknown, so `frozen_before` without `previous` is an error.
- **Fixed events** follow the current rules as before. Freezing past fixed events (for example keeping a deleted appointment that already happened in the record) waits for storage, which owns schedule history.
- **Explanations:** the checks that explain unmet goals use the same frozen constraints, so a goal that fails because of the past is still reported.

### 6. Sleep

Nothing new is needed. The 6-hour minimum is already hard, and the move cost keeps every other sleep where it was.

## Files

- `schema.py`: `Override` (added to the `Rule` union), and `override_id` on `ScheduledEvent`.
- `recurrence.py`: `expand_week` applies overrides to occurrences before adding commute blocks.
- `goals.py`: the frozen constraints.
- `solver.py`: `check_overrides`, passing overrides to `expand_week`, and `frozen_before`.
- `changes.py`: a changed fixed event names its override, or its own rule.

No new dependencies.

## Tests

- **Schema:** `Override` validation: the end time is optional (start only by default); if given, it must differ from the start.
- **Recurrence:**
  - the override replaces only its occurrence, and commute blocks follow it
  - week boundary: an override on a Sunday overnight event before the week still applies to the part that spills into Monday
- **test_scenario5.py:** the week of 2026-12-14, with scenario 1 shifts, a 30-minute commute, sleep, rhythm and exercise. "Today" is Wed 2026-12-16.
  - Wednesday's shift runs 21:00 to Thu 07:30. Only the commute before it moves (to 20:30 to 21:00); the commute home stays 07:30 to 08:00. Thursday's and Friday's shifts are unchanged.
  - **Expected changes:** exactly the shift and its commute before, both naming `late-start`.
  - Every sleep is at least 6 hours.
  - **Unrelated events don't change:** every change traces back to `late-start` through its causes, and every other event is identical to the first schedule.
  - **Causes are real:** the shift and commute changes name the override, and every overlap-based cause overlaps the old slot.
  - **As of 18:00:** applying the late start with `frozen_before` Wed 18:00 changes nothing that started before then. An override for a shift that already started is refused, and `frozen_before` without `previous` is refused.
  - **Nothing after the shift changes:** with a start-only override, every event after the shift (Thursday's sleep included) is identical to the first schedule.
  - **Start and end both move:** an override that also moves the end (21:00 to 09:30) moves the commute home and Thursday's sleep, which names the shift, and every sleep stays at least 6 hours.
  - **Temporary:** the next week's Wednesday shift is back to 19:00.
  - **Biweekly Saturday:** an override on Sat 2026-12-26 (an on-week) moves that shift and its commute. The shift ends Sunday morning, the last day of the week. The Sunday sleep, which wraps past Sunday midnight into the week loop, stays clear of it. A 12-hour shift that starts on Saturday cannot reach Monday, so the week boundary itself is covered by the recurrence test above.
  - **Off-week Saturday:** an override on Sat 2026-12-19 is refused, because there is no shift that day.
  - **Other bad overrides:** an unknown rule, a goal instead of a fixed event, and two overrides for the same occurrence are refused.
  - **Override conflicts:** an override that overlaps another fixed event is reported as a conflict.
  - **Repeatable:** the same input gives the same result.
- Earlier test files are unchanged.

## Not in this milestone

- Cancelling a single occurrence ("I'm not working today"), which belongs with scenario 6's pause design.
- Changing an occurrence that has already started.
- Deleting old overrides (storage).
- Relative timing ("after work").
- Resolving "today" and similar phrases (the LLM's job).

## Findings

1. **A late start moves the start only.** After the correction, `Override.end_time` is optional and left out by default, so "starting two hours late" needs only the new start. In the week of 2026-12-14 the change list is exactly the shift (19:00 to 21:00) and its trip to work (18:30 to 20:30), both naming `late-start`. Everything after the shift, Thursday's sleep included, is identical.
2. **Commute trips only carry an override when their end of the shift moved.** At first both trips copied the shift's `override_id`, so the unchanged trip home looked overridden. Now the trip to work carries it when the start moved, and the trip home when the end moved.
3. **The exercise exchange rate was too low.** With the milestone 4 rate (a session 3 hours off), one session forced out by an override that moves the end set off three more "re-balancing" moves of unrelated sessions. At 8 hours it still happened; from 12 hours on, only the forced session moved. The rate is now a full day, which gives a margin and is easy to explain. Milestone 4's re-balancing tests still pass.
4. **Two kinds of cause.** Milestone 4's check that every cause overlaps the old slot only applies to sleep and exercise. Shifts and commutes name their override instead, and scenario 5's tests check each kind separately.
5. **A start-only change counts as "moved".** The kind follows the start; the before and after times show that the shift also got shorter.
6. **Frozen time limits.**
   - Only sleeps and sessions are frozen. Fixed events follow the current rules even in the past. A rule deleted after its event happened is reported as removed; storage will need to keep the record.
   - The carried-in sleep at the start of Monday is modeled as a copy of this week's Sunday sleep (the week loop), not as last week's real sleep. Freezing early Monday therefore does not pin it to what really happened.
   - An override the previous schedule already shows passes even after its shift has started, so re-solving later in the week does not fail on it.
7. **Explanations respect the past.** The checks behind `unmet` use the same frozen constraints, so a goal that no longer fits because of what already happened is still reported.
