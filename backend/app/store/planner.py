"""Planning weeks and applying changes against the store.

This joins storage.py and the solver; neither knows about the other. Entry
points:

- `plan_week`: solve a new week from the current rules and save it.
- `prepare_change`: add, replace or remove rules and change facts, and
  re-plan every stored week that has not ended, oldest first, each from its
  stored version and from the week before it. Reads only: this is a preview.
- `commit_change`: save a prepared change in one transaction, or nothing if
  the store changed since it was prepared.
- `apply_change`: prepare, then commit.

The LLM never calls these directly with its own output: the backend
validates a proposal first (CLAUDE.md, "Core architecture rule"). The
current time `now` is always passed in; the clock is never read here.
See docs/milestone-10-plan.md and docs/milestone-11-plan.md.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Literal

from app.solver.boundary import check_consecutive_weeks
from app.core.config import MAX_PLANNED_WEEKS
from app.solver.pauses import check_pauses
from app.core.recurrence import DAYS_PER_WEEK
from app.core.schema import Conflict, Facts, JoinProblem, Rule, ScheduleResult, UnmetGoal
from app.solver.solver import check_buffers, check_overrides, solve_week
from app.store.storage import RULE, Store

WEEK = timedelta(days=DAYS_PER_WEEK)


# --- Errors -------------------------------------------------------------------

class InvalidChange(ValueError):
    """The change is not a valid rule set (the chat layer asks again)."""


class NotPlannable(ValueError):
    """The week may not be planned now (already planned, ended, out of
    order, too far ahead, or no rules yet)."""


class StaleRevision(Exception):
    """The store has a newer revision than the one the caller worked from.
    Nothing was saved; prepare (preview) again."""

    def __init__(self, current_revision: int | None) -> None:
        super().__init__(f"the latest revision is now {current_revision}")
        self.current_revision = current_revision


# --- Outcomes -----------------------------------------------------------------

@dataclass(frozen=True)
class Refusal:
    """Why a change or a new week cannot be saved.

    - `hard_clash`: the week is infeasible. `conflicts` name the two rules
      that clash and when, so the chat layer can offer a fix (for example an
      override or a pause of one of them on that date).
    - `week_refused`: `solve_week` refused the week outright (for example an
      override of a shift that already started); `reason` says why.
    """

    week_start: date
    kind: Literal["hard_clash", "week_refused"]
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


@dataclass(frozen=True)
class PreparedChange:
    """A change solved but not saved: what a preview shows.

    `base_revision` is the revision it was prepared from; committing it
    fails if the store has moved on. `fingerprint` identifies the change and
    its solved weeks (None if refused), so a later commit can tell whether
    it saves exactly what was previewed.
    """

    base_revision: int | None
    add: tuple[Rule, ...]
    taken_out: tuple[str, ...]  # stored rules removed or replaced
    new_facts: Facts | None  # None: the facts do not change
    results: tuple[ScheduleResult, ...]
    join_problems: tuple[JoinProblem, ...]
    refusal: Refusal | None
    fingerprint: str | None

    @property
    def accepted(self) -> bool:
        """Whether committing it would save it (if the store is unchanged)."""
        return self.refusal is None


# --- Planning a new week ------------------------------------------------------

def plan_week(
    store: Store, week_start: date, now: datetime, base_revision: int | None = None
) -> ChangeOutcome:
    """Solve the week starting Monday `week_start` from the current rules and
    facts, following the stored week before it if there is one, and save it.

    Weeks are planned in order and only once: changes to a planned week go
    through `apply_change`. A week planned after it started is planned
    whole, since nothing was stored about its past days. If `base_revision`
    is given, it must be the latest revision (else StaleRevision).
    """
    revision = store.latest_revision()
    if revision is None:
        raise NotPlannable("no rules stored yet: apply a change first")
    if base_revision is not None and base_revision != revision:
        raise StaleRevision(revision)
    check_plannable(store, week_start, now)
    rules = store.rules(as_of=revision)
    last_week = stored_result(store, week_start - WEEK)
    result = solve_week(rules, week_start, store.facts(as_of=revision), last_week=last_week)
    if result.status == "infeasible":
        return ChangeOutcome(False, None, refusal=refusal_for(result))
    problems = joins(last_week, [result], rules)
    with store.transaction():
        # Checked again under the write lock: a change saved while this week
        # was being solved means it was solved from outdated rules.
        if store.latest_revision() != revision:
            raise StaleRevision(store.latest_revision())
        if store.schedule(week_start) is not None:
            raise NotPlannable(f"the week of {week_start} was planned meanwhile")
        store.add_schedule(result, revision, now)
    return ChangeOutcome(True, revision, (result,), problems)


def check_plannable(store: Store, week_start: date, now: datetime) -> None:
    """Raise NotPlannable unless `week_start` is a Monday that may be
    planned now."""
    if week_start.weekday() != 0:
        raise NotPlannable(f"{week_start} is not a Monday")
    planned = store.planned_weeks()
    if week_start in planned:
        raise NotPlannable(f"the week of {week_start} is already planned; change it with apply_change")
    if planned and week_start < planned[-1]:
        raise NotPlannable(
            f"the week of {week_start} comes before the planned week of {planned[-1]}; "
            "weeks are planned in order"
        )
    if week_end(week_start) <= now:
        raise NotPlannable(f"the week of {week_start} has already ended")
    check_cap(week_start, now)


def check_cap(week_start: date, now: datetime) -> None:
    """Raise if the week starts more than MAX_PLANNED_WEEKS weeks after the
    week containing `now`."""
    this_monday = now.date() - timedelta(days=now.weekday())
    if week_start > this_monday + MAX_PLANNED_WEEKS * WEEK:
        raise NotPlannable(
            f"the week of {week_start} is more than {MAX_PLANNED_WEEKS} weeks ahead"
        )


# --- Changing rules and facts -------------------------------------------------

def apply_change(
    store: Store,
    now: datetime,
    note: str,
    add: Sequence[Rule] = (),
    remove: Sequence[str] = (),
    facts: Facts | None = None,
) -> ChangeOutcome:
    """Prepare a change and, if every week can be planned, save it as one
    new revision. Returns a refused outcome, saving nothing, otherwise."""
    prepared = prepare_change(store, now, add, remove, facts)
    if not prepared.accepted:
        return ChangeOutcome(False, None, prepared.results, refusal=prepared.refusal)
    return commit_change(store, prepared, now, note)


def prepare_change(
    store: Store,
    now: datetime,
    add: Sequence[Rule] = (),
    remove: Sequence[str] = (),
    facts: Facts | None = None,
) -> PreparedChange:
    """Validate a change and re-plan every stored week that has not ended,
    without saving anything.

    An added rule whose id already exists replaces that rule. `facts`, if
    given, replaces the stored facts. Raises InvalidChange if the new rule
    set is invalid (the chat layer then asks again). A week that cannot be
    planned gives a refused (not accepted) result.
    """
    # Everything is read as of one revision, so a change saved meanwhile
    # cannot mix into this one; committing then fails as stale.
    base = store.latest_revision()
    current_facts = store.facts(as_of=base)
    rules, taken_out = new_rule_set(store.rules(as_of=base), add, remove)
    new_facts = None if facts is None or facts == current_facts else facts
    if not add and not remove and new_facts is None:
        raise InvalidChange("the change changes nothing")
    weeks = weeks_to_replan(store, now)
    for week in weeks:
        check_cap(week, now)  # holds by construction (plan_week); checked before solving
    results, refusal = replan(store, weeks, rules, new_facts or current_facts, now)
    problems = ()
    if refusal is None:
        before = stored_result(store, weeks[0] - WEEK) if weeks else None
        problems = joins(before, results, rules)
    stamp = None if refusal else fingerprint(base, add, taken_out, new_facts, results)
    return PreparedChange(
        base_revision=base,
        add=tuple(add),
        taken_out=tuple(taken_out),
        new_facts=new_facts,
        results=tuple(results),
        join_problems=problems,
        refusal=refusal,
        fingerprint=stamp,
    )


def commit_change(store: Store, prepared: PreparedChange, now: datetime, note: str) -> ChangeOutcome:
    """Save a prepared change as one new revision, with a new version of
    every re-planned week. Raises StaleRevision, saving nothing, if a
    revision was saved since it was prepared."""
    if not prepared.accepted:
        raise ValueError("a refused change cannot be committed")
    with store.transaction():
        # Under the write lock (BEGIN IMMEDIATE), so no other change can be
        # saved between this check and the writes below.
        latest = store.latest_revision()
        if latest != prepared.base_revision:
            raise StaleRevision(latest)
        revision = store.add_revision(now, note)
        for rule_id in prepared.taken_out:
            store.remove_rule(rule_id, revision)
        for rule in prepared.add:
            store.add_rule(rule, revision)
        if prepared.new_facts is not None:
            store.set_facts(prepared.new_facts, revision)
        for result in prepared.results:
            store.add_schedule(result, revision, now)
    return ChangeOutcome(True, revision, prepared.results, prepared.join_problems)


def new_rule_set(
    current: list[Rule], add: Sequence[Rule], remove: Sequence[str]
) -> tuple[list[Rule], list[str]]:
    """The rules after the change, and the ids of stored rules it takes out
    (removed or replaced). Raises InvalidChange if the result is not a valid
    rule set."""
    current_ids = {r.id for r in current}
    missing = sorted(set(remove) - current_ids)
    if missing:
        raise InvalidChange(f"cannot remove {missing}: no such rule")
    added_ids = [r.id for r in add]
    if len(added_ids) != len(set(added_ids)):
        raise InvalidChange("the change adds two rules with the same id")
    taken_out = [r.id for r in current if r.id in set(remove) | set(added_ids)]
    rules = [r for r in current if r.id not in taken_out] + list(add)
    # The same checks solve_week runs, but before anything is solved or saved.
    try:
        check_overrides(rules)
        check_pauses(rules)
        check_buffers(rules)
    except ValueError as error:
        raise InvalidChange(str(error)) from error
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
            return results, Refusal(
                week, "week_refused", f"The week of {week} cannot be planned: {error}"
            )
        if result.status == "infeasible":
            return results, refusal_for(result)
        results.append(result)
    return results, None


# --- Fingerprint --------------------------------------------------------------

def fingerprint(
    base_revision: int | None,
    add: Sequence[Rule],
    taken_out: Sequence[str],
    new_facts: Facts | None,
    results: Sequence[ScheduleResult],
) -> str:
    """SHA-256 of a change and its solved weeks.

    Equal fingerprints mean the same change, from the same revision, gives
    the same weeks. The note and `now` are left out: the note is a label,
    and `now` is always a little later when a preview is applied; anything
    `now` changes shows in the weeks.
    """
    payload = {
        "base_revision": base_revision,
        "add": [RULE.dump_python(r, mode="json") for r in add],
        "remove": list(taken_out),
        "facts": None if new_facts is None else new_facts.model_dump(mode="json"),
        "results": [r.model_dump(mode="json") for r in results],
    }
    text = json.dumps(canonical(payload), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def canonical(value):
    """The same JSON value with every list sorted.

    Sets (such as a pause's rule ids) dump in an order that can differ
    between Python processes, and a preview and its apply may run in
    different ones. Sorting every list makes the dump independent of that.
    Order inside lists is never what tells two changes apart here.
    """
    if isinstance(value, dict):
        return {key: canonical(item) for key, item in value.items()}
    if isinstance(value, list):
        items = [canonical(item) for item in value]
        return sorted(items, key=lambda item: json.dumps(item, sort_keys=True))
    return value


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
    return Refusal(result.week_start, "hard_clash", reason + ".", result.conflicts, result.unmet)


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
