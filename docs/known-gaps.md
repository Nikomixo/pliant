# Known gaps

Shortcomings of the solver after milestone 7, found by reviewing the code and
milestone findings and by printing two consecutive weeks (2026-12-14 and
2026-12-21) for every reference scenario. Ordered by severity within each
group. When an entry is fixed, move it to "Fixed so far" and name the
milestone that fixed it in that milestone's plan. Numbers never change, so a
number always means the same gap.

Fixed so far: weeks solved in isolation did not join up, and scenario 7
differed between weeks without explanation (both milestone 8).

## Bugs

1. **Daylight saving time is not handled.** Every day is assumed to be 24
   hours. Overnight shifts cross the transition, so durations and exported
   times are off by an hour twice a year. See `time-model.md`. Must be fixed
   before real dates or Google Calendar sync.
2. **A missing commute is scheduled as 0 minutes.** It is reported in
   `missing_facts`, but the schedule is built as if there were no commute
   until the fact is supplied.

## Required behavior not built yet

3. **Relative timing.** "After work" or "before my shift" has no rule type,
   though CLAUDE.md requires it to resolve to the actual event and move with it.
4. **Asking which goal wins.** Conflicts between goals are reported but not
   asked about or stored. Until then the session count always beats the sleep
   target (milestone 7).
5. **Flipping sleep on days off.** The rhythm rule always keeps one bedtime;
   the "flip to night sleep on days off" option does not exist
   (milestone 3).

## Schedule quality

6. **Optional preferred time windows for goals (for users on other
   schedules).** Low priority; no milestone planned. Not a defect: the
   solver treats all time outside sleep and fixed events as awake time, which
   suits the reference user, who works nights (exercise at 2 to 4 AM is
   normal for them). A user on a day schedule might want to say "exercise
   in the afternoon" (milestone 4, finding 5).
7. **No buffers around sleep.** Sleep can end the minute the commute starts;
   there is no time to wake up, get ready, or wind down (milestone 3,
   finding 2). Planned: user-supplied buffers, milestone 9.
8. **One sleep a day.** No naps or split sleep, which matters for night-shift
   recovery.
9. **Sessions are exactly the minimum.** "At least four, at least one hour"
   always becomes exactly four one-hour sessions; nothing rewards more or
   longer.
10. **No return-to-work transition.** After time away, bedtime is not shifted
    gradually before the first shift back (milestone 6, open question).

## Smaller limits

11. **Only sleeps and sessions are frozen in the past.** Fixed events follow
    the current rules even after they happened, so deleting a rule rewrites
    history (milestone 5, finding 6).
12. **Forward re-planning is manual.** When a week changes after the next
    week was planned, the next week must be re-solved with `last_week` set to
    the new week and `previous` set to its old schedule. Nothing does this
    automatically until weeks are stored (milestone 8, section 5).
13. **No travel to appointments.** Only work shifts get a commute. A trip to
    an appointment or a meetup should be its own calendar block, like the
    work commute, with its length stored as a fact. Separate from buffers,
    which are free time and produce no event (milestone 9).
