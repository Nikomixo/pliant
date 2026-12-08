# Roadmap

What comes next, in order. Gaps are referred to by their number in [known-gaps.md](known-gaps.md), not copied here; what is already built is in [capabilities.md](capabilities.md). Updated as part of every milestone's closing checklist (CLAUDE.md).

## Next steps

1. **Architecture doc and import test.** Done: [design/architecture.md](design/architecture.md) and `backend/tests/test_architecture.py`.
2. **Rubric into the repo** (`docs/`), so `capabilities.md` can fill in its rubric column. Waiting on the rubric (below).
3. **Benchmark statements.** A fixed set of plain-language statements, each with the rules it should become, to test the LLM layer against. Written by the project author (below).
4. **Folder reorganization.** The pure-move refactor in [design/architecture.md](design/architecture.md), "Proposed refactor": fix the one known import exception, then one folder per layer, with no behavior change. Before the LLM layer, so it is built in its own folder from the start.
5. **Milestone 12: the LLM layer.** Turns what the user says into proposed changes, asks clarifying questions only when the answer changes the schedule, and explains results. It uses the API's preview and apply and always sends the preview fingerprint (gap 15). Relative timing (gap 3) and asking which goal wins (gap 4) need it.
6. **Web interface and voice.** The mobile-first PWA, then voice input.
7. **Daylight saving time (gap 1), before calendar sync.** Then Google Calendar sync.
8. **Authentication and CORS (gap 14), before exposing the API** beyond this machine. CORS is then allowed for localhost origins only.

**Not placed yet:** the general `Modify` rule (temporary changes to any rule) is outlined as milestone 12 in [milestone-6-plan.md](milestone-6-plan.md), but step 5 now makes the LLM layer milestone 12. Where Modify goes, and its number, is to be decided.

## Waiting on someone else

- **The rubric**, to be added to `docs/` (step 2).
- **The benchmark statements**, written by the project author (step 3).

## Decisions

- **API costs are self-funded**, with a spending cap set in the Anthropic Console. The key lives in `.env` only (CLAUDE.md).
