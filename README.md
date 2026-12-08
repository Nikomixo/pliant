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
.venv\Scripts\python -m pytest                     # the test suite
.venv\Scripts\python demo\demo_all_scenarios.py    # every reference scenario
.venv\Scripts\python demo\demo_my_schedule.py      # a sample personal schedule
```

## The API

A local HTTP API over the store and the planner (milestone 11). From the `backend` folder:

```
..\.venv\Scripts\python -m app.main
```

It serves on `http://127.0.0.1:8000` (port from `PLIANT_PORT`), with interactive docs at `/docs`. The database file comes from `PLIANT_DB` (default `backend/data/pliant.db`).

> **Local only. There is no authentication.** The server binds to 127.0.0.1 and has no setting to change that. Anyone who can reach the port can read and change the calendar, so authentication (and HTTPS) must be added before it is exposed beyond this machine.

Times are local wall-clock times without an offset (`2026-12-08T12:00:00`). Time zones and daylight saving time are not handled yet. Every change can be previewed (`POST /changes/preview`, saves nothing) before it is applied (`POST /changes`). Errors and their codes are listed in [docs/milestone-11-plan.md](docs/milestone-11-plan.md), section 5.
