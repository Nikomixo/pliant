# Roadmap

What comes next, in order. Gaps are referred to by their number in [known-gaps.md](known-gaps.md), not copied here; what is already built is in [capabilities.md](capabilities.md), which also counts capabilities per [rubric](rubric.md) criterion. Updated as part of every milestone's closing checklist (CLAUDE.md).

## Done since milestone 11

- **Architecture doc and import test:** [design/architecture.md](design/architecture.md) and `backend/tests/test_architecture.py`. The layer exception list can only shrink, and is now empty.
- **Rubric in the repo:** [rubric.md](rubric.md); `capabilities.md` maps each capability to its criteria.
- **Folder reorganization** (not a milestone): one folder per layer (`app/core`, `app/solver`, `app/store`, `app/api`), as the labeled commits `refactor(layers) 1/5` to `5/5` (`63b26ff` to `6eba0f0`), merged into `main` by fast-forward (verified: the branch is an ancestor of `main`). Same tests passing, identical demo output, no behavior change. It exposed gaps 16 to 18.
- **Slow tests marked:** `pytest -m "not slow"` runs a quick subset during development.

## Next steps

1. **Benchmark statements.** A fixed set of plain-language statements, each with the rules it should become, to test the LLM layer against. Written by the project author (below). The benchmark also includes **requests the system does not support yet**: temporary changes to a rule (milestone 13), flipping to night sleep on days off (gap 5), relative timing (gap 3) and travel to appointments (gap 13). For these the correct result is a clear "not supported yet", with nothing proposed or saved, so the LLM layer must recognize them and answer gracefully instead of forcing them into a rule that does something else.
2. **Milestone 12: the LLM layer.** Plan first, then build in `app/llm/`, which may import only core and `api/api_models.py` (enforced by the architecture test). It turns what the user says into proposed changes, asks clarifying questions only when the answer changes the schedule, and explains results. It uses the API's preview and apply and always sends the preview fingerprint (gap 15). Relative timing (gap 3) and asking which goal wins (gap 4) need it. This is where the rubric's Language Input, Effort to use and Clarifying questions, which have nothing built yet, start to move.
3. **Milestone 13: the general `Modify` rule.** Temporary changes to any rule for a date range, generalizing pauses ([milestone-6-plan.md](milestone-6-plan.md), "Later: milestone 13 outline").
4. **Web interface and voice.** The mobile-first PWA, then voice input.
5. **Daylight saving time (gap 1), before calendar sync.** Then Google Calendar sync.
6. **Authentication and CORS (gap 14), before exposing the API** beyond this machine. CORS is then allowed for localhost origins only.

**Not scheduled yet:** gaps 2, 5, 6, 8 to 11, 13 and 16 to 18. Each is to be placed in a milestone, or done as a small fix, when it starts to matter.

## Waiting on someone else

- **The benchmark statements**, written by the project author (next step 1). Milestone 12 is planned against them.

## Decisions

- **API costs are self-funded**, with a spending cap set in the Anthropic Console. The key lives in `.env` only (CLAUDE.md).
- **Milestone numbers:** the LLM layer is milestone 12 and the `Modify` rule milestone 13. The folder reorganization was not a milestone.
