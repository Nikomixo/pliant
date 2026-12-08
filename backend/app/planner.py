"""Planning weeks and applying changes against the store.

This joins storage.py and the solver; neither knows about the other. Two
entry points:

- `plan_week`: solve a new week from the current rules and save it.
- `apply_change`: add, replace or remove rules and change facts, then
  re-plan every stored week that has not ended, oldest first, each from its
  stored version and from the week before it. Everything is saved in one
  transaction, or nothing is.

The LLM never calls these directly with its own output: the backend
validates a proposal first (CLAUDE.md, "Core architecture rule"). The
current time `now` is always passed in; the clock is never read here.
See docs/milestone-10-plan.md.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from app.boundary import JoinProblem, check_consecutive_weeks
from app.config import MAX_PLANNED_WEEKS
from app.pauses import check_pauses
from app.recurrence import DAYS_PER_WEEK
from app.schema import Conflict, Facts, Rule, ScheduleResult, UnmetGoal
from app.solver import check_buffers, check_overrides, solve_week
from app.storage import Store

WEEK = timedelta(days=DAYS_PER_WEEK)


@dataclass(frozen=True)
class Refusal:
    """Why a change or a new week was not saved.

    `conflicts` name the two rules that clash and when, so the chat layer can
    offer a fix (for example an override or a pause of one of them on that
    date). Both are empty when `solve_week` refused the week outright; then
    `reason` says why.
    """

    week_start: date
    reason: str
    conflicts: tuple[Conflict, ...] = ()
    unmet: tuple[UnmetGoal, ...] = ()


@dataclass(frozen=True)
class ChangeOutcome:
    """What `plan_week` or `apply_change` did.

    If `committed`, `results` are the newly saved weeks, oldest first, each
    with its `changes` list (the explanation), and `revision` is the
    revision they were solved from. If not, nothing was saved and `refusal`
    names the failing week; `results` holds the weeks solved before it.
    """

    committed: bool
    revision: int | None
    results: tuple[ScheduleResult, ...] = ()
    join_problems: tuple[JoinProblem, ...] = ()
    refusal: Refusal | None = None


# --- Planning a new week ------------------------------------------------------

def plan_week(store: Store, week_start: date, now: datetime) -> ChangeOutcome:
    """Solve the week starting Monday `week_start` from the current rules and
    facts, following the stored week before it if there is one, and save it.

    Weeks are planned in order and only once: changes to a planned week go
    through `apply_change`. A week planned after it started is planned
    whole, since nothing was stored about its past days.
    """
    revision = store.latest_revision()
    if revision is None:
        raise ValueError("no rules stored yet: apply a change first")
    check_plannable(store, week_start, now)
    rules = store.rules()
    last_week = stored_result(store, week_start - WEEK)
    result = solve_week(rules, week_start, store.facts(), last_week=last_week)
    if result.status == "infeasible":
        return ChangeOutcome(False, None, refusal=refusal_for(result))
    problems = joins(last_week, [result], rules)
    with store.transaction():
        store.add_schedule(result, revision, now)
    return ChangeOutcome(True, revision, (result,), problems)


def check_plannable(store: Store, week_start: date, now: datetime) -> None:
    """Raise unless `week_start` is a Monday that may be planned now."""
    if week_start.weekday() != 0:
        raise ValueError(f"{week_start} is not a Monday")
    planned = store.planned_weeks()
    if week_start in planned:
        raise ValueError(f"the week of {week_start} is already planned; change it with apply_change")
    if planned and week_start < planned[-1]:
        raise ValueError(
            f"the week of {week_start} comes before the planned week of {planned[-1]}; "
            "weeks are planned in order"
        )
    if week_end(week_start) <= now:
        raise ValueError(f"the week of {week_start} has already ended")
    check_cap(week_start, now)


def check_cap(week_start: date, now: datetime) -> None:
    """Raise if the week starts more than MAX_PLANNED_WEEKS weeks after the
    week containing `now`."""
    this_monday = now.date() - timedelta(days=now.weekday())
    if week_start > this_monday + MAX_PLANNED_WEEKS * WEEK:
        raise ValueError(
            f"the week of {week_start} is more than {MAX_PLANNED_WEEKS} weeks ahead"
        )


# --- Applying a change --------------------------------------------------------

def apply_change(
    store: Store,
    now: datetime,
    note: str,
    add: Sequence[Rule] = (),
    remove: Sequence[str] = (),
    facts: Facts | None = None,
) -> ChangeOutcome:
    """Change the rules and facts, re-plan every stored week that has not
    ended, and save it all as one new revision.

    An added rule whose id already exists replaces that rule. `facts`, if
    given, replaces the stored facts. Raises ValueError, saving nothing, if
    the new rule set is invalid (the chat layer then asks again). Returns a
    refused outcome, saving nothing, if any week cannot be planned.
    """
    current = store.rules()
    rules, replaced = new_rule_set(current, add, remove)
    new_facts = store.facts() if facts is None else facts
    if not add and not remove and new_facts == store.facts():
        raise ValueError("the change changes nothing")
    weeks = weeks_to_replan(store, now)
    for week in weeks:
        check_cap(week, now)  # holds by construction (plan_week); checked before solving
    results, refusal = replan(store, weeks, rules, new_facts, now)
    if refusal is not None:
        return ChangeOutcome(False, None, tuple(results), refusal=refusal)
    before = stored_result(store, weeks[0] - WEEK) if weeks else None
    problems = joins(before, results, rules)
    with store.transaction():
        revision = store.add_revision(now, note)
        for rule_id in replaced:
            store.remove_rule(rule_id, revision)
        for rule in add:
            store.add_rule(rule, revision)
        if new_facts != store.facts():
            store.set_facts(new_facts, revision)
        for result in results:
            store.add_schedule(result, revision, now)
    return ChangeOutcome(True, revision, tuple(results), problems)


def new_rule_set(
    current: list[Rule], add: Sequence[Rule], remove: Sequence[str]
) -> tuple[list[Rule], list[str]]:
    """The rules after the change, and the ids of stored rules it takes out
    (removed or replaced). Raises if the result is not a valid rule set."""
    current_ids = {r.id for r in current}
    missing = sorted(set(remove) - current_ids)
    if missing:
        raise ValueError(f"cannot remove {missing}: no such rule")
    added_ids = [r.id for r in add]
    if len(added_ids) != len(set(added_ids)):
        raise ValueError("the change adds two rules with the same id")
    taken_out = [r.id for r in current if r.id in set(remove) | set(added_ids)]
    rules = [r for r in current if r.id not in taken_out] + list(add)
    # The same checks solve_week runs, but before anything is solved or saved.
    check_overrides(rules)
    check_pauses(rules)
    check_buffers(rules)
    return rules, taken_out


def weeks_to_replan(store: Store, now: datetime) -> list[date]:
    """Stored weeks that have not ended, oldest first. Ended weeks stay as
    they were lived."""
    return [w for w in store.planned_weeks() if week_end(w) > now]


def replan(
    store: Store, weeks: list[date], rules: list[Rule], facts: Facts, now: datetime
) -> tuple[list[ScheduleResult], Refusal | None]:
    """Solve each week in order. Each follows the week before it: the one
    just solved, or else the stored one (stored weeks may have gaps, for
    example after a month without planning). Stops at the first week that
    fails."""
    results: list[ScheduleResult] = []
    for week in weeks:
        just_solved = results[-1] if results and results[-1].week_start == week - WEEK else None
        last_week = just_solved or stored_result(store, week - WEEK)
        started = datetime.combine(week, time.min) <= now
        try:
            result = solve_week(
                rules,
                week,
                facts,
                previous=stored_result(store, week),
                frozen_before=now if started else None,
                last_week=last_week,
            )
        except ValueError as error:
            return results, Refusal(week, f"The week of {week} cannot be planned: {error}")
        if result.status == "infeasible":
            return results, refusal_for(result)
        results.append(result)
    return results, None


# --- Helpers ------------------------------------------------------------------

def stored_result(store: Store, week_start: date) -> ScheduleResult | None:
    stored = store.schedule(week_start)
    return None if stored is None else stored.result


def week_end(week_start: date) -> datetime:
    return datetime.combine(week_start + WEEK, time.min)


def refusal_for(result: ScheduleResult) -> Refusal:
    """A refusal for a week the solver found infeasible."""
    clashes = [f"{a} and {b}" for a, b in (c.rule_ids for c in result.conflicts)]
    reason = f"The week of {result.week_start} cannot be planned: hard rules clash"
    if clashes:
        reason += " (" + "; ".join(clashes) + ")"
    return Refusal(result.week_start, reason + ".", result.conflicts, result.unmet)


def joins(
    before: ScheduleResult | None, results: list[ScheduleResult], rules: list[Rule]
) -> tuple[JoinProblem, ...]:
    """Join problems between each pair of consecutive weeks among `before`
    (the stored week before the first result, if any) and the results.
    Weeks with a gap between them are not compared."""
    weeks = ([before] if before is not None else []) + results
    problems: list[JoinProblem] = []
    for first, second in zip(weeks, weeks[1:]):
        if second.week_start == first.week_start + WEEK:
            problems += check_consecutive_weeks(first, second, rules)
    return tuple(problems)
