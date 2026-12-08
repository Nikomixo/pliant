# Milestone 9: user-supplied buffers between events

Status: planned.

**Problem** (`known-gaps.md`, "No buffers around sleep"): the solver puts events back to back. Sleep can end the minute the commute starts, and exercise can start the minute the user gets home from work. Nothing leaves time to wake up, get ready, wind down, or catch a breath.

**Now:** the user states the buffer they want, for example "I want a 30-minute buffer between getting home from work and exercise". The solver keeps it as a soft goal (or a hard rule if `must`) and reports every time it cannot.

There are no default buffers. Buffers exist only when the user asks for them.

## Design

### 1. The `Buffer` rule

```python
Buffer(id="home-before-exercise", minutes=30,
       first=EventMatch(category="work"), then=EventMatch(category="exercise"))
```

- **Meaning:** after an event matching `first` ends, no event matching `then` starts within `minutes`. One direction only; "30 minutes between exercise and sleep, either way" is two buffers.
- **`EventMatch`** names either a category (`work`, `exercise`, `sleep`, ...) or one rule id (`boardgames`), exactly one of the two.
- **Either side may be left out**, meaning any event:
  - `first=None, then=sleep`: a wind-down before sleep
  - `first=sleep, then=None`: time to wake up before anything
  - Leaving out both is refused: a buffer between all events is not a buffer around anything.
- `minutes` is a multiple of 15 (the slot grid), from 15 to 240.
- A rule id that does not exist is refused (`check_buffers`, like `check_overrides`), so the chat layer asks again instead of a buffer silently doing nothing.
- A buffer cannot be paused (like sleep and rhythm). Pausing the events it is about is enough: a paused exercise goal has no sessions to keep a buffer from.

### 2. A shift and its commute are one event

For buffers, a work shift and its two commute blocks count as one event: it starts when the trip to work starts and ends when the trip home ends. So:
- "after getting home from work" is measured from the end of the commute home
- a buffer before work is measured to the start of the commute to work: with a 15-minute commute and a 7:00 PM shift, a 30-minute buffer before work means exercise ends by 6:15 PM, not 6:30 PM
- a buffer never applies between a shift and its own commute

The combined event matches `work` (the shift), `commute` (its trips) and the shift's rule id. This is the same "a commute belongs to its shift" rule that `owner_rule_id` already applies for time accounting.

### 3. Hard or soft, and ranking

- A new goal category, `buffer`, with default importance `normal`, placed in `CATEGORY_ORDER` right after sleep length (before sleep rhythm and exercise spacing).
- So by default a buffer gives way to sleep length (high), and wins ties against sleep rhythm and exercise spacing (normal, later in the order).
- **A buffer's own importance overrides its default tier**, like every other goal: a `low` buffer gives way to the rhythm and spacing, a `high` one ranks with sleep length (after it, by the category order), and `must` makes it a hard rule.
- **Penalty:** the total minutes the buffer falls short, over every pair of events it covers. 0 when every buffer is kept.
- **Move cost** (`config.MOVE_COST`): 10. A move is worth it to win back one 15-minute slot of buffer.

### 4. In the model

For each pair (A matching `first`, B matching `then`), the model adds a Boolean "B comes after A":
- if true: B starts at or after A ends, and `short >= minutes - (B.start - A.end)`
- if false: B ends at or before A starts (no-overlap holds anyway; this only defines the Boolean)
- `short` is between 0 and `minutes`; the penalty is the sum of the `short` variables

Pairs between two fixed events are left out of the model: the solver cannot change them, and with a `must` buffer they would make the week infeasible for something only a rule change can fix. They are reported instead (section 5).

The fixed side of a pair has a constant start and end, so the pair only limits where the movable side can go. Pairs between two movable events (exercise then sleep) need the Boolean on both variables. Their count is small: a week has 7 sleeps (plus the wrapped copy without `last_week`), the sessions, and about ten fixed events, so a buffer adds at most a few hundred Booleans.

Last week's carried-in events and next Monday's context events are fixed events here, so a buffer holds across the week boundary too.

### 5. Reporting

After solving, plain code (`buffer_reports`) walks the final schedule and finds each pair that is closer than the buffer. A buffer with any such pair is an `UnmetGoal`:
- the reason lists each shortfall: "30-minute buffer kept 0 of 30 minutes between shift-sat (ends Sat 07:45) and exercise (Sat 07:45)"
- when both sides are fixed events: "... both are fixed, so only changing one of them helps"
- `conflicts_with` names the rules on both sides of the shortfalls

A soft buffer that falls short does not change the status (`optimal`). A `must` buffer that cannot be kept between movable events makes the week `infeasible`, explained like other `must` goals: it is tried with only the goals whose events it covers, and if that fails alone the reason says so.

### 6. Time limit and determinism

Buffers use the same solver setup as everything else: one shared `TIME_LIMIT_SECONDS` deadline for all passes, one worker and a fixed seed. Pair constraints between movable events add Booleans, which could slow the search. The build checks:
- the reference scenarios and the test week with buffers still solve `optimal`, well inside the time limit (timings recorded in the findings)
- the same input gives the same schedule on repeated runs

## Files

- `schema.py`: `EventMatch`, `Buffer` (in `Rule` and `SoftGoal`), `GoalCategory.BUFFER`.
- `config.py`: the buffer category in `CATEGORY_ORDER`, `DEFAULT_IMPORTANCE` and `MOVE_COST`.
- `buffers.py` (new): combined events (a shift with its commutes), matching, the model constraints and penalty, and the reports. The report part is plain Python.
- `solver.py`: `check_buffers`, buffers in `build_model`, `explain_unmet` and the unmet list.

No new dependencies.

## Tests

- **Schema:** exactly one of category or rule id in `EventMatch`; either side of a buffer may be left out, not both; minutes on the grid and in range; a `Buffer` validates as a `Rule`.
- **Ranking:** checks relative order, not positions:
  - by default a buffer ranks after sleep length and before rhythm and spacing
  - a `low` buffer ranks after them; a `must` buffer ranks before sleep length
  - the existing "default order" test checks relative order instead of the exact tuple
- **Combined events (no solver):** a shift with its commutes is one event from the start of the trip to work to the end of the trip home; sessions back to back are not combined.
- **Bare model:**
  - `first=work`: exercise starts no earlier than 30 minutes after the commute home ends
  - `then=work`: exercise ends at least 30 minutes before the commute to work starts (with a 15-minute commute and a 7:00 PM shift, the latest session start is 5:15 PM, not 5:30 PM)
- **Solver:**
  - **Work then exercise** (scenarios 1-3): no session starts within 30 minutes of getting home from a shift. Without the buffer, at least one does, so the test is not empty.
  - **Exercise then sleep** (two movable events): no sleep starts within 30 minutes after a session.
  - **Wind-down before sleep** (`first` left out; busy 06:00-22:00 daily, sleep 6-8 h):
    - default importance: sleep length wins, so sleep stays 8 hours and the buffer is reported as unmet
    - `must`: every sleep starts at least 30 minutes after the event before it, and is shorter
  - **Ordering behavior against the rhythm:** a week where keeping the buffer on one night moves that night's bedtime. A default buffer is kept and the rhythm gives way; a `low` buffer gives way and is reported.
  - **Two fixed events too close:** reported as unmet, naming both rules, and the week is still `optimal`.
  - **`must` that cannot be kept:** `infeasible`, with the buffer in `unmet`.
  - **Missing rule id:** refused.
  - **Repeatable:** the same input twice gives the same schedule.
- Every existing test unchanged, apart from the default-order test above.

## Not in this milestone

- **Travel to appointments.** A trip to the doctor or the meetup is time spent traveling, with a place and a length, and it should appear on the calendar as its own block, the way the work commute does. A buffer is free time and produces no event. Travel is a separate item (`known-gaps.md`).
- **Preferred time windows** ("I'd rather exercise in the afternoon"). Not a defect for this user, who works nights; low priority with no milestone (`known-gaps.md`).
- Buffers that depend on the event, such as "longer after a 12-hour shift".
- Naming the buffer as the cause of a moved event in the change list (moves it causes read as re-balancing).
- The general `Modify` rule (milestone 10, outlined in `docs/milestone-6-plan.md`).
