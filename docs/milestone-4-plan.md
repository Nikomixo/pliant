# Milestone 4: appointment, re-balancing and explanations (scenario 4)

Status: done (commits `26b00aa` to `eb6fa1e`). See "Findings" at the end.

**Scenario 4:** a doctor's appointment next Tuesday at 10 AM. The week re-balances and the change is explained.

What is new here is that the solver compares against the schedule the user already has. That needs three things: a previous schedule to compare to, a cost for moving events, and a list of what changed and why. Milestone 3 (Finding 1) showed the problem to solve: adding the appointment moved all seven sleeps, not just Tuesday's.

## Design

### 1. The previous schedule is an input

- `solve_week(..., previous=None)` takes the last schedule for the same week (a `ScheduleResult`).
- Storing schedule versions in SQLite waits for the storage milestone. Until then the caller passes the previous schedule in.
- With no previous schedule, nothing changes: scenarios 1 to 3 behave exactly as before.
- **Same week only.** `ScheduleResult` now records its `week_start`. A previous schedule for a different week (or with no week) is refused with an error, because comparing two different weeks would report nonsense changes.
- **Rules that no longer exist.** Events in the previous schedule whose rule has been deleted are not used for move costs. They are reported as removed, naming the deleted rule. Commute blocks belong to the work rule they surround.

### 2. What counts as a move

- A sleep or exercise session counts as moved if its start time or length differs from every event of the same rule in the previous schedule.
- Events are matched to old time slots, not by their order. A session that moves from Tuesday to Friday is one move, not several sessions changing places.
- The cost is the **number of moved events**, not the distance they moved. "Change as few things as possible" is closer to "unrelated events do not change" than "move things a little".

### 3. How the move cost fits with goal priorities

Neither strict option works:
- **Keeping things in place always wins:** if the appointment is later cancelled, Tuesday's sleep stays off-rhythm forever, because moving it back costs a move.
- **Keeping things in place always loses:** that is milestone 3's behavior. The rhythm pass moves all seven sleeps to save Tuesday 2.5 hours.

CLAUDE.md asks for "a small penalty on moving events", meaning a trade-off. So **each goal category has an exchange rate in `config.py`: how much improvement one move must buy.**

- Each ranked pass minimizes the goal's penalty plus the exchange rate times the number of moves, then locks in the goal's penalty as before.
- A final pass then minimizes moves without making any goal worse.
- Sleep length never trades sleep for stability (no exchange rate).
- Rhythm and exercise spacing have rates set so that an event only moves for a clear improvement. The values live only in `config.py`, with a comment explaining each. Tests check behavior, not the values.
- Checking the examples with the rhythm rate (one move is worth about an hour of total bedtime deviation):
  - **Appointment:** moving six other sleeps to save Tuesday 2.5 hours costs 6 moves, so only Tuesday moves.
  - **Cancelled appointment:** moving Tuesday back saves 3 hours for 1 move, so it moves back.

### 4. Explaining changes

The result gets a `changes` list. It is built by plain Python (`changes.py`, no solver and no LLM) by comparing the old and new schedules.

- **Kinds:** added, removed, moved (different start), resized (same start, different length). Moved and resized changes carry the before and after times.
- **Matching:** within each rule, events that did not change are paired first. The rest are paired in time order; extras are added or removed. Events that start before the week (the carried-in end of last week) are not compared, since they are copies of this week's last sleep or belong to last week.
- **Cause of a move:** a moved or resized event names a cause **only when its old slot now overlaps a new or moved event**: that event's rule is the cause, for example "Tuesday's sleep moved because Doctor (10:00 to 11:00) now occupies its old time". This chains: a session pushed out by a moved sleep names the sleep. If nothing new overlaps the old slot, the reason is "moved to re-balance the week" and no rule is named.
- **Added and removed:** an added event names its own rule. A removed event names its rule, and says if that rule was deleted.
- The later chat layer turns this list into sentences. The facts come from the solver code, as CLAUDE.md requires.

### 5. One-off events

A one-off appointment is a recurrence on one weekday whose anchor and until are the same date. `Recurrence.once(date)` builds that. No schema change is needed.

## Files

- `schema.py`: `Change`, `ScheduleResult.changes`, `ScheduleResult.week_start`, `Recurrence.once`.
- `config.py`: the exchange rate for each goal category.
- `goals.py` and `solver.py`: counting moves, the per-pass objectives, the final move pass, checking the previous schedule.
- `changes.py` (new): comparing schedules and finding causes. Plain Python, tested on its own.

No new dependencies.

## Tests

- **Schema:** `Recurrence.once`; `Change` validation.
- **changes.py on its own:** added, removed, moved, resized; no changes for identical schedules; causes only when the old slot overlaps a new or moved event; chained causes.
- **test_scenario4.py** (off week of Mon 2026-12-14, scenario 1 shifts, 30-minute commute, sleep, rhythm and exercise; appointment Tue 2026-12-15 10:00 to 11:00):
  - **Previous schedule:** solve the week, then add the appointment and solve again with the first result as `previous`.
  - **Only what is forced changes:** every change is the doctor being added or caused (directly or through a chain) by it; all other sleeps and sessions are identical, and every sleep is still 8 hours.
  - **Explanation:** Tuesday's sleep change names `doctor` as its cause.
  - **Causes are real:** every cause named on a moved or resized event overlaps that event's old slot in the new schedule.
  - **Cancelled appointment:** solving without the appointment, starting from the appointment schedule, moves Tuesday's sleep back into rhythm and reports the doctor as removed with its rule deleted.
  - **No pointless reshuffling:** solving again with no rule changes gives zero changes.
  - **Worthwhile re-balancing still happens:** if the previous schedule had badly clustered workouts, the solver spreads them out and explains it as re-balancing.
  - **Previous schedule checks:** a previous schedule for another week is refused.
  - **Repeatable:** the same input gives the same result. The time limit is shared across all passes, including the new final one.
- Earlier test files are unchanged.

## Not in this milestone

- SQLite storage of schedule versions.
- Turning "next Tuesday" into a date (the LLM's job).
- Explanations as sentences (chat).
- Buffers for getting ready around sleep.
- **Travel time to appointments.** Only work has commute blocks; time to get to and from the doctor is deferred.

## Findings

1. **Only Tuesday's sleep moves.** In the week of 2026-12-14 the first schedule has every sleep at 09:00 to 17:00. Adding the doctor moves only Tuesday's sleep, to 11:00 to 19:00, and the change names `doctor`. This fixes milestone 3's Finding 1.
2. **A cancellation is explained as re-balancing.** When the appointment is deleted, Tuesday's sleep moves back. Nothing new sits in its old slot, so by the cause rule its reason is "moved to re-balance the week", while the doctor is reported as removed because its rule was deleted. The chat layer can link the two, since they happen on the same day, but the solver code does not claim it.
3. **Moves are never locked in.** Only each goal's own penalty is locked after its pass. A later goal can still move an event, but only if it gains more than its own exchange rate. The final pass then removes any moves that were not needed.
4. **Sessions can make room for each other.** When clustered workouts are spread out, a session can land in another session's old slot, so that change names `exercise` as its cause. The test accepts that; any other rule would be wrong.
5. **Workouts at odd hours.** With nothing saying when the user is awake, the off week puts a workout at Monday 03:00. Time-of-day preferences, and buffers around sleep (milestone 3, Finding 2), are still needed.
6. **Changes ignore events that start before the week.** These are last week's events, or the copy of this week's last sleep. Comparing them would report a Sunday sleep move twice.
