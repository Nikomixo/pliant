# Milestone 5: late start (scenario 5)

Status: in progress.

**Scenario 5:** "I'm starting work two hours late today." The shift becomes 9:00 PM to 9:30 AM, sleep stays at least 6 hours, and unrelated events do not change.

Milestone 4 already keeps unrelated events in place. What is new is a **one-day change to a recurring rule** that leaves the rule itself alone, and a **current time**: the change is made partway through the week, and nothing that has already started may move.

## Design

### 1. A new rule type: `Override`

It changes one occurrence of a fixed event:

```python
Override(id="late-start", rule_id="shift-weekly", date=date(2026, 12, 16),
         start_time=time(21), end_time=time(9, 30))
```

- `date` is the day the occurrence starts. An overnight shift that starts Wednesday evening belongs to Wednesday.
- New times follow the same rule as `FixedEvent`: if the end is at or before the start, the event ends the next day.
- The override replaces that one occurrence. Every other date uses the normal rule, so the change is temporary by construction.
- Commute blocks are built after overrides are applied, so they move with the shift automatically.
- Turning "today" into a date and "two hours late" into explicit times is the LLM's job. The LLM should also ask when it's unclear whether the end time moves too.

### 2. The shift keeps its identity

The overridden shift is still a `shift-weekly` event, so the change list shows the shift as moved instead of one event removed and an unrelated one added. Scheduled events get an optional `override_id`, which names the override that set their times.

### 3. Causes for fixed events

A fixed event moves because a rule told it to, not because something took its old slot.
- A fixed event changed by an override, and its commute, name the override as their cause.
- Movable events keep milestone 4's overlap rule, so causes chain. Thursday's sleep now overlaps the late shift's trip home, so it names the shift. The shift's change names `late-start`. Any workout the sleep pushes out names the sleep.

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

- **Schema:** `Override` validation (start and end must differ; overnight times allowed).
- **Recurrence:**
  - the override replaces only its occurrence, and commute blocks follow it
  - week boundary: an override on a Sunday overnight event before the week still applies to the part that spills into Monday
- **test_scenario5.py:** the week of 2026-12-14, with scenario 1 shifts, a 30-minute commute, sleep, rhythm and exercise. "Today" is Wed 2026-12-16.
  - Wednesday's shift runs 21:00 to Thu 09:30, with commute blocks 20:30 to 21:00 and 09:30 to 10:00. Thursday's and Friday's shifts are unchanged.
  - Every sleep is at least 6 hours.
  - **Unrelated events don't change:** every change traces back to `late-start` through its causes, and every other event is identical to the first schedule.
  - **Causes are real:** the shift and commute changes name the override, and every overlap-based cause overlaps the old slot.
  - **As of 18:00:** applying the late start with `frozen_before` Wed 18:00 changes nothing that started before then. An override for a shift that already started is refused, and `frozen_before` without `previous` is refused.
  - **Squeezed:** a 4-hour-late start leaves only 6.5 hours before the next commute. Sleep shrinks to fit, never below 6 hours.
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
