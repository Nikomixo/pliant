# Roadmap

What comes next, in order. Gaps are referred to by their number in [known-gaps.md](known-gaps.md), not copied here; what is already built is in [capabilities.md](capabilities.md). Updated as part of every milestone's closing checklist (CLAUDE.md).

## Next steps

1. **Architecture doc and import test.** Done: [design/architecture.md](design/architecture.md) and `backend/tests/test_architecture.py`.
2. **Rubric into the repo** (`docs/`), so `capabilities.md` can fill in its rubric column. Waiting on the rubric (below).
3. **Benchmark statements.** A fixed set of plain-language statements, each with the rules it should become, to test the LLM layer against. Written by the project author (below). The benchmark also includes **requests the system does not support yet**: temporary changes to a rule (milestone 13), flipping to night sleep on days off (gap 5) and relative timing (gap 3). For these the correct result is a clear "not supported yet", with nothing proposed or saved, so the LLM layer must recognize them and answer gracefully instead of forcing them into a rule that does something else.
4. **Folder reorganization (not a milestone).** The pure-move refactor in [design/architecture.md](design/architecture.md), "Proposed refactor": fix the one known import exception, then one folder per layer. Done as separate, labeled commits before milestone 12, with the same tests passing and identical demo output. Before the LLM layer, so it is built in its own folder from the start.
5. **Milestone 12: the LLM layer.** Turns what the user says into proposed changes, asks clarifying questions only when the answer changes the schedule, and explains results. It uses the API's preview and apply and always sends the preview fingerprint (gap 15). Relative timing (gap 3) and asking which goal wins (gap 4) need it.
6. **Milestone 13: the general `Modify` rule.** Temporary changes to any rule for a date range, generalizing pauses ([milestone-6-plan.md](milestone-6-plan.md), "Later: milestone 13 outline").
7. **Web interface and voice.** The mobile-first PWA, then voice input.
8. **Daylight saving time (gap 1), before calendar sync.** Then Google Calendar sync.
9. **Authentication and CORS (gap 14), before exposing the API** beyond this machine. CORS is then allowed for localhost origins only.

## Waiting on someone else

- **The rubric**, to be added to `docs/` (step 2).
- **The benchmark statements**, written by the project author (step 3).

## Decisions

- **API costs are self-funded**, with a spending cap set in the Anthropic Console. The key lives in `.env` only (CLAUDE.md).
