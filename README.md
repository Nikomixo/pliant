# Pliant

An adaptive scheduling assistant. You state your rules and changes in plain language, and Pliant builds and maintains your calendar, re-planning when life changes. A constraint solver (Google OR-Tools CP-SAT) builds the schedule; the LLM only handles the conversation. M.S. project.

- **What it can do today:** [docs/capabilities.md](docs/capabilities.md)
- **What it can't do yet:** [docs/known-gaps.md](docs/known-gaps.md)
- **How it was built, milestone by milestone:** the plans in [docs/](docs/)

## Setup

Python 3.14 on Windows, from the repo root:

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
copy .env.example .env    # then fill it in; never commit .env
```

`requirements-dev.txt` installs the app's dependencies plus those needed only by the tests.

## Try it

```
.venv\Scripts\python -m pytest                     # the full test suite (about 100 s)
.venv\Scripts\python -m pytest -m "not slow"      # quick subset while developing (about 12 s)
.venv\Scripts\python demo\demo_all_scenarios.py    # every reference scenario
.venv\Scripts\python demo\demo_my_schedule.py      # a sample personal schedule
```

## The API

A local HTTP API over the store and the planner (milestone 11). From the `backend` folder:

```
..\.venv\Scripts\python -m app.api.main
```

It serves on `http://127.0.0.1:8000`, with interactive docs at `http://127.0.0.1:8000/docs`. Stop it with Ctrl+C.

> **Local only. There is no authentication.** The server binds to 127.0.0.1 and has no setting to change that. Anyone who can reach the port can read and change the calendar, so authentication (and HTTPS) must be added before it is exposed beyond this machine ([known gap 14](docs/known-gaps.md)).

### Settings

Read from the environment; `.env` in the repo root fills in anything unset (see `.env.example`).

| Variable | Default | What it sets |
|---|---|---|
| `PLIANT_DB` | `backend/data/pliant.db` | The SQLite database file. The folder is created if missing and ignored by git. Tests always use a temporary file. |
| `PLIANT_PORT` | `8000` | The API's port. The host is always `127.0.0.1`. |
| `ANTHROPIC_API_KEY` | — | Not used yet; for the LLM layer. Never commit it. |

### Using it

- **Times** are the user's local wall-clock time without an offset (`2026-12-08T12:00:00`). A time with an offset or `Z` is refused: time zones and daylight saving time are not handled yet.
- **Every write sends `base_revision`**, the latest revision the caller has seen (`GET /health` shows it). If someone else saved a change in between, the answer is `409 stale_revision`.
- **Preview before applying:** `POST /changes/preview` saves nothing and returns the new weeks, the changes with their causes, and a `fingerprint`. Send that fingerprint with `POST /changes` so the change is saved only if it still gives what was previewed.
- **Errors** all have the shape `{"error": {"code", "message", "details"}}`. The codes are listed in [docs/milestone-11-plan.md](docs/milestone-11-plan.md), section 5, and defined in `backend/app/api/api_models.py`.
