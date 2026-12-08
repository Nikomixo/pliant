# Roadmap

What comes next, in order. Gaps are referred to by their number in [known-gaps.md](known-gaps.md), not copied here; what is already built is in [capabilities.md](capabilities.md), which also counts capabilities per [rubric](rubric.md) criterion. Updated as part of every milestone's closing checklist (CLAUDE.md).

## Next session

1. **Project author:** write the benchmark statements and split them into a tuning set and a held-out set (next step 1).
2. **Project author:** create the API key and set the spending cap ("Setup" below).
3. **Then:** plan the relative timing rule (next step 2) and milestone 12 against the tuning set. Plan first, as always; no code before the plan is approved.

## Done since milestone 11

- **Architecture doc and import test:** [design/architecture.md](design/architecture.md) and `backend/tests/test_architecture.py`. The layer exception list can only shrink, and is now empty.
- **Rubric in the repo:** [rubric.md](rubric.md); `capabilities.md` maps each capability to its criteria.
- **Folder reorganization** (not a milestone): one folder per layer (`app/core`, `app/solver`, `app/store`, `app/api`), as the labeled commits `refactor(layers) 1/5` to `5/5` (`63b26ff` to `6eba0f0`), merged into `main` by fast-forward (verified: the branch is an ancestor of `main`). Same tests passing, identical demo output, no behavior change. It exposed gaps 16 to 18.
- **Slow tests marked:** `pytest -m "not slow"` runs a quick subset during development.

## Next steps

1. **Benchmark statements.** A fixed set of plain-language statements, each with the rules it should become, to test the LLM layer against. Written by the project author (below). The benchmark also includes **requests the system does not support yet**: temporary changes to a rule (milestone 13), flipping to night sleep on days off (gap 5), relative timing (gap 3) and travel to appointments (gap 13). For these the correct result is a clear "not supported yet", with nothing proposed or saved, so the LLM layer must recognize them and answer gracefully instead of forcing them into a rule that does something else.
   - **Two sets.** A **tuning set**, used while building and adjusting the LLM layer, and a **held-out set**, not looked at or used for any change until the evaluation (step 4). Both include supported and unsupported requests. Only the held-out results count as the measure of accuracy.
2. **Relative timing rule (gap 3): a small solver milestone, before or alongside milestone 12.** "After work" or "before my shift" needs a new solver rule type: an event anchored to another rule's occurrence, with an offset, that moves when that occurrence moves. The LLM can only propose rule types that exist, so this comes first or with milestone 12, with its own plan and tests. If it is not built by the evaluation, relative timing stays an unsupported request in the benchmark.
3. **Milestone 12: the LLM layer.** Plan first, then build in `app/llm/`, which may import only core and `api/api_models.py` (enforced by the architecture test). It turns what the user says into proposed changes, asks clarifying questions only when the answer changes the schedule, and explains results. It uses the API's preview and apply and always sends the preview fingerprint (gap 15). It turns "after work" into the relative timing rule (step 2). Asking which goal wins (gap 4) needs it. It also closes **gap 2**: a missing fact such as the commute is asked for before the week is planned, instead of the week being built as if the commute took 0 minutes. This is where the rubric's Language Input, Effort to use and Clarifying questions, which have nothing built yet, start to move.
4. **Evaluation of milestone 12.** Run the held-out set once and record, per statement, whether the proposed rules were right on the first try, whether unsupported requests got a clear "not supported yet", and whether questions were asked only when they mattered. Report the first-try accuracy against the rubric's Language Input level (90%). Failures become known gaps. A change made after seeing held-out results needs new held-out statements before it is measured again.
5. **Milestone 13: the general `Modify` rule.** Temporary changes to any rule for a date range, generalizing pauses ([milestone-6-plan.md](milestone-6-plan.md), "Later: milestone 13 outline").
6. **Before daily use: the past stays as it happened (gap 11).** Today a rule deleted mid-week also removes its earlier occurrences that week. Once the calendar is used every day, what already happened must stay put, so this is fixed before the app that makes daily use possible.
7. **Authentication and HTTPS (gap 14), before the mobile PWA and voice.** The app on a phone reaches the API over the network, so the API must not be exposed without them. CORS is then allowed for the app's own origin and localhost only.
8. **Web interface and voice.** The mobile-first PWA, then voice input.
9. **Daylight saving time (gap 1), before calendar sync and before March 14, 2027.** On that Sunday, US clocks spring forward at 2:00 AM; the overnight shifts in scenario 1 cross the change. If the calendar is in real use by then, this must be fixed first.
10. **Google Calendar sync.**
11. **Final write-up.** The M.S. report: the design ([design/architecture.md](design/architecture.md) and the milestone plans), each rubric criterion with its evidence (the covering tests in `capabilities.md` and the held-out evaluation), and what is still missing ([known-gaps.md](known-gaps.md)).

**Not scheduled yet:** gaps 5, 6, 8 to 10, 13 and 16 to 18. Each is to be placed in a milestone, or done as a small fix, when it starts to matter.

## Waiting on someone else

- **The benchmark statements**, tuning and held-out, written by the project author (next step 1). Milestone 12 is planned against the tuning set.
- **The API key and spending cap**, set up by the project author ("Setup" below), before milestone 12 calls the API.

## Setup: API key and spending cap

1. In the Anthropic Console, create an API key for this project.
2. In the Console's billing limits, set a monthly spending cap. Calls are refused once it is reached, so a bug cannot run up costs.
3. Copy `.env.example` to `.env` in the repo root and set `ANTHROPIC_API_KEY`. `.env` is ignored by git; the key is never committed, logged or sent anywhere but the Anthropic API, and only the backend's LLM layer reads it.

## Decisions

- **API costs are self-funded**, with a spending cap set in the Anthropic Console. The key lives in `.env` only (CLAUDE.md).
- **Milestone numbers:** the LLM layer is milestone 12 and the `Modify` rule milestone 13. The folder reorganization was not a milestone.
