# Known gaps

Shortcomings of the solver after milestone 7, found by reviewing the code and
milestone findings and by printing two consecutive weeks (2026-12-14 and
2026-12-21) for every reference scenario. Ordered by severity within each
group. Remove an entry when it is fixed, and name the milestone that fixed it
in that milestone's plan.

## Bugs

1. **Weeks are solved in isolation and do not join up.** The solver treats
   each week as a loop: Monday's early morning is a copy of this week's own
   Sunday-night sleep, and exercise spacing wraps from Sunday back to this
   Monday (`goals.py`, `add_sleep` and `spacing_penalty`). The real previous
   week is never consulted.
   - Overlaps at the boundary: in scenario 7 the week of 2026-12-14 ends with
     exercise Sun 12:00 PM to Mon 12:00 AM, while the week of 2026-12-21
     starts with sleep Sun 8:00 PM to Mon 4:00 AM. The combined calendar is
     impossible.
   - Bedtime drifts: in the base schedule bedtime is 9:00 AM one week and
     9:30 AM the next, with nothing causing it. The rhythm goal only holds
     within a week.
   - Spacing ignores the real last session of the previous week.
2. **Daylight saving time is not handled.** Every day is assumed to be 24
   hours. Overnight shifts cross the transition, so durations and exported
   times are off by an hour twice a year. See `time-model.md`. Must be fixed
   before real dates or Google Calendar sync.
3. **A missing commute is scheduled as 0 minutes.** It is reported in
   `missing_facts`, but the schedule is built as if there were no commute
   until the fact is supplied.

## Required behavior not built yet

4. **Relative timing.** "After work" or "before my shift" has no rule type,
   though CLAUDE.md requires it to resolve to the actual event and move with it.
5. **Asking which goal wins.** Conflicts between goals are reported but not
   asked about or stored. Until then the session count always beats the sleep
   target (milestone 7).
6. **Flipping sleep on days off.** The rhythm rule always keeps one bedtime;
   the "flip to night sleep on days off" option does not exist
   (milestone 3).

## Schedule quality

7. **Odd hours.** Nothing says when the user is awake or prefers to exercise,
   so a workout can land at Monday 3:00 AM (milestone 4, finding 5).
8. **No buffers around sleep.** Sleep can end the minute the commute starts;
   there is no time to wake up, get ready, or wind down (milestone 3,
   finding 2).
9. **One sleep a day.** No naps or split sleep, which matters for night-shift
   recovery.
10. **Sessions are exactly the minimum.** "At least four, at least one hour"
    always becomes exactly four one-hour sessions; nothing rewards more or
    longer.
11. **No return-to-work transition.** After time away, bedtime is not shifted
    gradually before the first shift back (milestone 6, open question).

## Smaller limits

12. **Only sleeps and sessions are frozen in the past.** Fixed events follow
    the current rules even after they happened, so deleting a rule rewrites
    history (milestone 5, finding 6).
13. **Scenario 7 differs between weeks, unexplained.** The week of
    2026-12-14 cuts sleep to fit 6 of 7 sessions; the week of 2026-12-21
    places 4 and keeps every sleep at 8 hours. Probably fragmented gaps, but
    not verified that a 5th session could not fit with shorter sleep.
