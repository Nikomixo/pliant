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
