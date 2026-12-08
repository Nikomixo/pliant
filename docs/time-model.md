# Time model

## Current model (milestone 1)

- A planning week starts Monday 00:00 local time.
- Inside the solver, every time is an integer number of minutes from the week start. CP-SAT only works with integers.
- Rules store wall-clock times (`start_time`, `end_time`) and dates. Datetimes are naive (no timezone).
- An event whose end time is at or before its start time ends the next day. It is one event, not two.
- An occurrence belongs to the day it starts. Expansion includes every occurrence that overlaps the week, so a Sunday-night shift from the previous week appears on Monday morning.

## IMPORTANT: Daylight saving time is not handled yet

**Status: known gap, high priority. Must be fixed before the schedule is used for real dates or synced to Google Calendar.**

The current model assumes every day is exactly 24 hours long. That is false twice a year in most US time zones, and the overnight shifts in reference scenario 1 are exactly the events that cross the change:

- **Spring forward** (2:00 AM becomes 3:00 AM): a 7:00 PM to 7:30 AM shift is really 11h30, not 12h30. Times between 2:00 and 3:00 AM do not exist.
- **Fall back** (2:00 AM becomes 1:00 AM): the same shift is really 13h30. Times between 1:00 and 2:00 AM happen twice.

What goes wrong today if this is ignored:

- Durations of overnight events (work, sleep) are off by an hour on the transition night, which matters for the "sleep at least 6 hours" rule.
- Minute offsets inside the week no longer match the wall clock after the transition, so events would export to a calendar one hour off.

Planned approach (to be designed in its own milestone):

1. Store the user's IANA time zone (for example `America/New_York`) as a fact.
2. Keep rules in wall-clock time, which is how people state them ("7 PM").
3. When expanding a week, turn each wall-clock start and end into a zone-aware datetime (`zoneinfo`, `tzdata` is already installed), then into real elapsed minutes from the week start. The solver then works in real minutes and durations come out correct.
4. Define behavior for nonexistent and repeated local times (for example, shift a nonexistent time forward, use the first of a repeated time) and test it.
5. Add tests for one spring-forward week and one fall-back week using the scenario 1 shifts and the sleep rule.

Until then, keep `week_start` handling and minute conversion in one place (`recurrence.py`) so the fix touches only that module.
