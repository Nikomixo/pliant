# Milestone 10: storage (rules, facts, schedule versions)

Status: done (commits `1152d97` and `66ff53f`). See "Findings" at the end.

**Problem:** nothing is stored. Every caller (tests, demo scripts) builds the rules, the facts, the previous schedule and last week's schedule by hand and passes them to `solve_week`. So:
- There is no "current calendar" to re-plan against. `previous` and `last_week` exist in the solver but nothing supplies them.
- Forward re-planning is manual (`known-gaps.md`, gap 12): when a week changes, the weeks after it are not re-solved.
- A fact such as the commute cannot be "asked once and then stored" (CLAUDE.md).
- Deleting a rule rewrites history (gap 11), because past weeks are always rebuilt from the current rules.

**Now:** a SQLite store keeps every version of the rules, the facts and each week's schedule. One function applies a change: it validates the new rule set, re-plans the affected weeks against their stored versions, and saves everything in one transaction, or nothing.

The LLM still cannot write here. It proposes a change; the backend validates it and calls this layer (CLAUDE.md, "Core architecture rule").

## Design

### 1. No new dependency

Python's built-in `sqlite3` module, plain SQL, no ORM. Every stored row is a pydantic model saved as JSON (`model_dump_json`) and read back through the same model (`model_validate_json`), so what comes out of the store is validated exactly like what went in. A rule is also validated once more from its JSON before it is written. A few columns (ids, kind, dates, status) are copied out of the JSON so they can be queried.

**New rule types need no migration.** A rule's `kind` sits in its own column next to its JSON, and the JSON is read through the `Rule` union, so adding a rule type to `schema.py` changes no table.

**The clock is never read.** Every function that needs the current time takes it as an argument (`now`), as `solve_week` already does with `frozen_before`. Tests and the demo pick their own "today".

### 2. Revisions

Every accepted change to the rules or facts is one **revision**: a numbered row with a time and a short note ("added doctor"). Revisions are never edited or deleted. Rules and facts are stored against revisions:

```sql
CREATE TABLE revisions (
    id         INTEGER PRIMARY KEY,   -- 1, 2, 3, ...
    made_at    TEXT NOT NULL,         -- ISO datetime, naive like the rest of the app
    note       TEXT NOT NULL
);
CREATE TABLE rules (
    rule_id      TEXT NOT NULL,
    kind         TEXT NOT NULL,        -- copied from the JSON, for queries
    body         TEXT NOT NULL,        -- the rule as JSON
    added_in     INTEGER NOT NULL REFERENCES revisions(id),
    removed_in   INTEGER REFERENCES revisions(id),  -- NULL: still in force
    PRIMARY KEY (rule_id, added_in)
);
CREATE TABLE facts (
    revision   INTEGER PRIMARY KEY REFERENCES revisions(id),
    body       TEXT NOT NULL           -- the whole Facts model as JSON
);
```

- **Current rules:** rows with `removed_in IS NULL`.
- **Rules as of revision r:** `added_in <= r AND (removed_in IS NULL OR removed_in > r)`. This is what makes old schedules explainable: each stored schedule names the revision it was solved from.
- **Replacing a rule** (same id, new body) closes the old row and adds a new one in the same revision.
- **Facts** are small, so each revision that changes them stores the whole `Facts` model. The current facts are the latest row. "Ask once" is then simply: the chat layer asks only when the current facts lack it.
- **Undo (later)** will be a new revision that restores an earlier revision's rules and facts, never a deletion of revisions. History only grows.

### 3. Schedule versions

```sql
CREATE TABLE schedules (
    week_start     TEXT NOT NULL,      -- a Monday
    version        INTEGER NOT NULL,   -- 1, 2, ... per week
    revision       INTEGER NOT NULL REFERENCES revisions(id),
    solved_at      TEXT NOT NULL,      -- the "now" it was solved as of
    status         TEXT NOT NULL,      -- optimal / feasible / infeasible
    body           TEXT NOT NULL,      -- the ScheduleResult as JSON
    PRIMARY KEY (week_start, version)
);
```

- The **current schedule** of a week is its highest version.
- Every version is kept, with its change list, so "what changed last Tuesday and why" can be answered later.
- Only weeks that have been planned are stored. Planning a new week (`plan_week`) solves it with `last_week` set to the stored week before, if any.
- Weeks are planned in order: `plan_week` refuses a week that is already planned, has already ended, or comes before a planned week (that would leave the later week built on a different past).
- **Cap:** `plan_week` refuses a week starting more than `config.MAX_PLANNED_WEEKS` (8) weeks after the week containing `now`. So a change never re-plans more than 8 future weeks plus the current one, and `apply_change` also checks this before solving anything.

### 4. Applying a change: `apply_change`

```python
apply_change(store, now, note, add=[...], remove=[...], facts=None) -> ChangeOutcome
```

1. **Validate.** Build the new rule set (current rules, minus `remove`, plus `add`; an added rule with an existing id replaces it). Run the existing checks on the whole set (`check_overrides`, `check_pauses`, `check_buffers`). A failed check raises and nothing is stored, so the chat layer can ask again.
2. **Pick the weeks.** Every stored week that ends after `now`. Weeks that are fully past are never re-solved: they stay as they were lived (gap 11, for stored weeks).
3. **Re-plan in order.** For each of those weeks, oldest first: `solve_week(new_rules, week, facts, previous=<its current version>, frozen_before=now if the week has started, last_week=<the week before, as just re-solved or as stored>)`. This is the forward re-planning from milestone 8, section 5: a change in week N flows into N+1 with as little moving as possible.
4. **Check joins.** `check_consecutive_weeks` on every new pair, and on the pair across the oldest re-solved week and the stored week before it. Problems are returned in the outcome (tests expect none).
5. **Save or not.** Every week is solved before anything is written. If every re-solved week is `optimal` or `feasible`, one transaction writes the revision, the rule rows, the facts row and a new version of each week. If any week fails, **nothing is saved**, including weeks before it that solved fine, and the calendar stays as it was. A week fails when it is `infeasible` (a hard clash, such as a new one-off on top of a shift) or when `solve_week` refuses it (for example an override of a shift that already started). Solving stops at the first failing week.

`ChangeOutcome` holds:
- `committed` (bool) and the revision id if committed
- the new result per week (with its `changes` list, which is the explanation) and the join problems
- if refused, a `Refusal`: the failing week's Monday, a sentence naming it, and the structured `conflicts` (each with the two rule ids and the start and end of the overlap) and `unmet` goals of that week. That is what the chat layer needs to offer a fix, such as an override or a pause of one of the named rules on the named date.

Scenario 7 is not a problem here: a request that does not fully fit is `feasible` with `unmet` goals and a warning, so it is saved and reported, as it is today.

### 5. Where the file lives

- Path from the environment variable `PLIANT_DB`, default `backend/data/pliant.db`. `backend/data/` is added to `.gitignore`; the variable is added to `.env.example`.
- Tests use a temporary file per test (pytest `tmp_path`), never the real database.
- A `schema_version` table holds one row with the version of the tables (1). The store creates its tables on first open and refuses a file with a different version. Real migrations wait until a second version exists.

## Files

- `backend/app/storage.py` (new): `Store` (open, tables, read and write rules, facts, schedules, revisions). SQL only, no solver.
- `backend/app/planner.py` (new): `plan_week` and `apply_change`, which join the store and the solver. Keeps `solver.py` unaware of storage.
- `config.py`: `MAX_PLANNED_WEEKS`.
- `.gitignore`, `.env.example`: the database path.

No changes to the solver or the schema. `ChangeOutcome` and `Refusal` live in `planner.py`.

## Tests

- **Round trips:** every rule kind, `Facts` and a solved `ScheduleResult` come back equal to what was saved.
- **Revisions:** add, replace and remove a rule across three revisions; the rules as of each revision are right, and the current set is right.
- **Refused change:** an override of a rule that does not exist raises, and the store is unchanged (no revision, no schedule version).
- **Database unchanged after a refusal:** a full dump of every table is identical before and after each kind of refusal.
- **A later week fails:** a clash in the second planned week refuses the whole change, names that week, and the first week is not saved either.
- **Cap:** planning a week past the cap is refused.
- **Scenario 4 through the store:** plan the weeks of 2026-12-14 and 2026-12-21; add the doctor. Only Tuesday's sleep moves in the first week, its change names `doctor`, the second week is re-solved from the new first week, the pair joins with no problems, and version 1 of both weeks is still readable.
- **Scenario 5 through the store:** the late start applied with `now` partway through the week keeps everything before `now` as stored.
- **The past stays put:** remove the shift rule after a week has ended; the past week is not re-solved and still shows its shifts.
- **Infeasible change not saved:** a one-off on top of a shift returns `committed=False` with a `Refusal` naming the week, both rule ids and the overlap times, and the store is unchanged.
- **Facts asked once:** a week planned without the commute reports it in `missing_facts`; after the fact is stored, re-planning reports nothing missing.
- Every existing test unchanged.

## Not in this milestone

- API endpoints (FastAPI) and the chat layer: the next milestones call `plan_week` and `apply_change`.
- Planning weeks automatically as time passes (for example always keeping the next two weeks planned). For now the caller decides which weeks to plan.
- Undo. It will be a new revision restoring an earlier revision's rules and facts (section 2).
- Daylight saving time (`time-model.md`): datetimes stay naive, as in the solver.

The general `Modify` rule outlined in `milestone-6-plan.md` as milestone 10 became milestone 11, then milestone 12 when the API took milestone 11, and finally milestone 13, after the LLM layer (milestone 12).

## Findings

1. **Scenario 4 runs unchanged through the store.** Adding the doctor moves only Tuesday's sleep in the week of 2026-12-14, the week of 2026-12-21 is re-solved from it, and the two weeks join with no problems. Version 1 of both weeks stays readable.
2. **Solving everything before writing makes rollback simple.** No week is written until every week has solved, so a refusal in a later week needs no undo of earlier writes. The transaction only guards the writes themselves.
3. **Stored weeks can have gaps** (planning resumes after a month away). A week follows the week before it only if that week is exactly 7 days earlier; otherwise it is solved without `last_week`, and the join check skips the pair.
4. **The base weeks have nothing crossing Sunday midnight** (sleep is 9:00 AM to 5:00 PM), so the link between planned weeks shows in the bedtime, the same in both weeks, rather than in a carried-in event.
5. **Gap 11 is narrowed, not closed.** Ended weeks are never re-solved, so deleting a rule no longer rewrites them. Inside the current week, fixed events that already happened still follow the current rules.
6. **Test time:** the 30 new tests add about 15 seconds (318 tests in about 56 s).
