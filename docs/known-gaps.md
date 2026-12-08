# Known gaps

Shortcomings of the solver after milestone 7, found by reviewing the code and
milestone findings and by printing two consecutive weeks (2026-12-14 and
2026-12-21) for every reference scenario, and those exposed by later
milestones (14 and 15: the API, milestone 11). Ordered by severity within each
group. When an entry is fixed, move it to "Fixed so far" and name the
milestone that fixed it in that milestone's plan. Numbers never change, so a
number always means the same gap.

Fixed so far: weeks solved in isolation did not join up, and scenario 7
differed between weeks without explanation (both milestone 8, before
numbers were fixed); 7, no buffers around sleep (milestone 9: the user
states the buffers they want); 12, forward re-planning was manual
(milestone 10: `apply_change` re-plans every stored week that has not ended).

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
   It needs a new solver rule type (an event anchored to another rule's
   occurrence, with an offset, that moves when that occurrence moves), not
   only LLM work: the LLM can only propose rules that exist. Planned as a
   small solver milestone before or alongside milestone 12 (roadmap).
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
8. **One sleep a day.** No naps or split sleep, which matters for night-shift
   recovery.
9. **Sessions are exactly the minimum.** "At least four, at least one hour"
   always becomes exactly four one-hour sessions; nothing rewards more or
   longer.
10. **No return-to-work transition.** After time away, bedtime is not shifted
    gradually before the first shift back (milestone 6, open question).

## Smaller limits

11. **Fixed events in the current week follow the current rules, even
    after they happened.** Only sleeps and sessions are frozen before the
    current time, so deleting a rule mid-week removes its earlier
    occurrences that week too. Ended weeks are stored and never re-solved
    (milestone 10), so the gap is limited to the current week
    (milestone 5, finding 6).
13. **No travel to appointments.** Only work shifts get a commute. A trip to
    an appointment or a meetup should be its own calendar block, like the
    work commute, with its length stored as a fact. Separate from buffers,
    which are free time and produce no event (milestone 9).

## API

14. **No authentication, so the API is local only.** Anyone who can reach
    the port can read and change the calendar. The server binds to
    127.0.0.1 with no setting to change that, and CORS is off.
    Authentication (and HTTPS) must come before the API is exposed beyond
    the machine; CORS will then be allowed for localhost origins only
    (milestone 11, section 7).
15. **Apply may not match the preview after a solver timeout.** Apply
    solves again instead of saving the preview. The solver is
    deterministic, except for a week that hits the 10-second time limit
    (status `feasible`), which may come out differently. A caller that
    sends the preview's fingerprint gets `preview_changed` and nothing is
    saved, but the fingerprint is optional: without it, the saved weeks
    can differ from what the user saw. The chat layer should always send
    it (milestone 11, section 3).

## Code

Noticed during the folder refactor (`refactor(layers)` commits) and left
as they were, since the refactor changed no behavior.

16. **Two paths are found by counting parent folders.** The default
    database path (`store/storage.py`) and the `.env` file (`api/main.py`)
    are located with `Path(__file__)` plus a fixed number of parents, so
    moving either file silently points them somewhere else. The refactor
    had to add one level to each. Only the database path is checked by a
    test; nothing checks where `.env` is read from.
17. **`app.solver.solver`.** The module that builds and solves a week has
    the same name as its folder, so imports stutter
    (`from app.solver.solver import solve_week`). Renaming it was out of
    scope for a pure move (`design/architecture.md`, refactor choices).
18. **`solver/boundary.py` serves two layers.** Most of it prepares last
    week for the solver, but `check_consecutive_weeks` is plain Python
    that the store layer (`planner.py`) and the tests use. Its docstring
    still says the check is "later for storage", which the planner now
    does.
