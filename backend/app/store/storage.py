"""SQLite storage for rules, facts and schedule versions.

Plain SQL on Python's built-in sqlite3, no solver code here (that joins in
planner.py). See docs/milestone-10-plan.md.

Everything is versioned and nothing is ever edited in place:
- A **revision** is one accepted change to the rules or facts.
- A **rule row** says in which revision a rule was added and, once it is
  gone or replaced, in which revision it was removed.
- **Facts** are stored whole, once per revision that changes them.
- A **schedule version** is one solve of one week, with the revision it was
  solved from.

Rows hold pydantic models as JSON and are read back through the same models,
so what comes out is validated exactly like what went in. The store never
reads the clock: callers pass the time in.
"""

import os
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from pydantic import TypeAdapter

from app.core.schema import Facts, Rule, ScheduleResult

SCHEMA_VERSION = 1

# Default database file. Override with the PLIANT_DB environment variable.
DEFAULT_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "pliant.db"

RULE = TypeAdapter(Rule)

TABLES = """
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS revisions (
    id      INTEGER PRIMARY KEY,
    made_at TEXT NOT NULL,
    note    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rules (
    rule_id    TEXT NOT NULL,
    kind       TEXT NOT NULL,
    body       TEXT NOT NULL,
    added_in   INTEGER NOT NULL REFERENCES revisions(id),
    removed_in INTEGER REFERENCES revisions(id),
    PRIMARY KEY (rule_id, added_in)
);
CREATE TABLE IF NOT EXISTS facts (
    revision INTEGER PRIMARY KEY REFERENCES revisions(id),
    body     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS schedules (
    week_start TEXT NOT NULL,
    version    INTEGER NOT NULL,
    revision   INTEGER NOT NULL REFERENCES revisions(id),
    solved_at  TEXT NOT NULL,
    status     TEXT NOT NULL,
    body       TEXT NOT NULL,
    PRIMARY KEY (week_start, version)
);
"""


@dataclass(frozen=True)
class StoredSchedule:
    """One saved solve of one week."""

    week_start: date
    version: int
    revision: int  # the revision of the rules and facts it was solved from
    solved_at: datetime  # the "now" it was solved as of
    result: ScheduleResult


@dataclass(frozen=True)
class Revision:
    id: int
    made_at: datetime
    note: str


@dataclass(frozen=True)
class VersionInfo:
    """One version of a week, as listed in its history."""

    version: int
    revision: int
    note: str  # the note of the revision it was solved from
    solved_at: datetime
    status: str


def database_path() -> Path:
    """Where the real database lives: PLIANT_DB, or backend/data/pliant.db."""
    return Path(os.environ.get("PLIANT_DB") or DEFAULT_PATH)


class Store:
    """An open database. Use `Store(":memory:")` or a temporary file in tests.

    Reads may happen at any time. Writes must happen inside `transaction()`,
    so a change is saved whole or not at all.
    """

    def __init__(self, path: str | Path) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        # isolation_level=None: no implicit transactions; `transaction()`
        # opens and closes them explicitly. check_same_thread=False: the API
        # may open the store on one worker thread and use it on another; one
        # request still uses it one call at a time.
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.db.execute("PRAGMA foreign_keys = ON")
        self._in_transaction = False
        self._create_tables()

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _create_tables(self) -> None:
        self.db.executescript(TABLES)
        rows = self.db.execute("SELECT version FROM schema_version").fetchall()
        if not rows:
            self.db.execute("INSERT INTO schema_version (version) VALUES (?)", (SCHEMA_VERSION,))
        elif rows != [(SCHEMA_VERSION,)]:
            raise RuntimeError(
                f"database has schema version {rows}, this code needs {SCHEMA_VERSION}"
            )

    # --- Transactions ---------------------------------------------------------

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Everything written inside is saved together, or not at all if an
        exception leaves the block.

        BEGIN IMMEDIATE takes the write lock at the start, so two writers
        (two API requests) never interleave: the second waits, then sees
        everything the first saved.
        """
        if self._in_transaction:
            raise RuntimeError("transactions do not nest")
        self._in_transaction = True
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        else:
            self.db.execute("COMMIT")
        finally:
            self._in_transaction = False

    def _check_writing(self) -> None:
        if not self._in_transaction:
            raise RuntimeError("writes must happen inside store.transaction()")

    # --- Revisions ------------------------------------------------------------

    def latest_revision(self) -> int | None:
        """The newest revision, or None if nothing was ever stored."""
        return self.db.execute("SELECT MAX(id) FROM revisions").fetchone()[0]

    def revisions(self) -> list[Revision]:
        """Every revision, oldest first."""
        rows = self.db.execute("SELECT id, made_at, note FROM revisions ORDER BY id")
        return [Revision(i, datetime.fromisoformat(t), n) for i, t, n in rows]

    def add_revision(self, made_at: datetime, note: str) -> int:
        self._check_writing()
        cursor = self.db.execute(
            "INSERT INTO revisions (made_at, note) VALUES (?, ?)", (made_at.isoformat(), note)
        )
        return cursor.lastrowid

    # --- Rules ----------------------------------------------------------------

    def rules(self, as_of: int | None = None) -> list[Rule]:
        """The rules in force at revision `as_of` (default: now), in the order
        they were added. A rule replaced in a later revision appears in its
        newest form."""
        if as_of is None:
            rows = self.db.execute(
                "SELECT body FROM rules WHERE removed_in IS NULL ORDER BY rowid"
            )
        else:
            rows = self.db.execute(
                "SELECT body FROM rules WHERE added_in <= ? AND (removed_in IS NULL OR removed_in > ?)"
                " ORDER BY rowid",
                (as_of, as_of),
            )
        return [RULE.validate_json(body) for (body,) in rows]

    def add_rule(self, rule: Rule, revision: int) -> None:
        """Store a new rule. An existing rule with the same id must be removed
        first (in the same revision) to replace it."""
        self._check_writing()
        # Validate again from the JSON that is written, so nothing reaches the
        # table that would not read back.
        body = RULE.dump_json(rule).decode()
        RULE.validate_json(body)
        if self._current_row(rule.id) is not None:
            raise ValueError(f"rule {rule.id!r} already exists; remove it first to replace it")
        self.db.execute(
            "INSERT INTO rules (rule_id, kind, body, added_in) VALUES (?, ?, ?, ?)",
            (rule.id, rule.kind, body, revision),
        )

    def remove_rule(self, rule_id: str, revision: int) -> None:
        self._check_writing()
        if self._current_row(rule_id) is None:
            raise ValueError(f"no rule {rule_id!r} to remove")
        self.db.execute(
            "UPDATE rules SET removed_in = ? WHERE rule_id = ? AND removed_in IS NULL",
            (revision, rule_id),
        )

    def _current_row(self, rule_id: str) -> int | None:
        row = self.db.execute(
            "SELECT rowid FROM rules WHERE rule_id = ? AND removed_in IS NULL", (rule_id,)
        ).fetchone()
        return None if row is None else row[0]

    # --- Facts ----------------------------------------------------------------

    def facts(self, as_of: int | None = None) -> Facts:
        """The facts at revision `as_of` (default: now). Nothing stored yet
        means nothing known: every fact is None."""
        query = "SELECT body FROM facts"
        params: tuple = ()
        if as_of is not None:
            query += " WHERE revision <= ?"
            params = (as_of,)
        row = self.db.execute(query + " ORDER BY revision DESC LIMIT 1", params).fetchone()
        return Facts() if row is None else Facts.model_validate_json(row[0])

    def set_facts(self, facts: Facts, revision: int) -> None:
        self._check_writing()
        self.db.execute(
            "INSERT INTO facts (revision, body) VALUES (?, ?)", (revision, facts.model_dump_json())
        )

    # --- Schedules ------------------------------------------------------------

    def planned_weeks(self) -> list[date]:
        """Mondays of every stored week, oldest first."""
        rows = self.db.execute("SELECT DISTINCT week_start FROM schedules ORDER BY week_start")
        return [date.fromisoformat(w) for (w,) in rows]

    def schedule(self, week_start: date, version: int | None = None) -> StoredSchedule | None:
        """A stored week: the given version, or the current (highest) one.
        None if the week was never planned."""
        query = "SELECT version, revision, solved_at, body FROM schedules WHERE week_start = ?"
        params: tuple = (week_start.isoformat(),)
        if version is not None:
            query += " AND version = ?"
            params += (version,)
        row = self.db.execute(query + " ORDER BY version DESC LIMIT 1", params).fetchone()
        if row is None:
            return None
        version, revision, solved_at, body = row
        return StoredSchedule(
            week_start=week_start,
            version=version,
            revision=revision,
            solved_at=datetime.fromisoformat(solved_at),
            result=ScheduleResult.model_validate_json(body),
        )

    def versions(self, week_start: date) -> list[int]:
        rows = self.db.execute(
            "SELECT version FROM schedules WHERE week_start = ? ORDER BY version",
            (week_start.isoformat(),),
        )
        return [v for (v,) in rows]

    def version_history(self, week_start: date) -> list[VersionInfo]:
        """Every version of a week, oldest first, without the schedules."""
        rows = self.db.execute(
            "SELECT s.version, s.revision, r.note, s.solved_at, s.status"
            " FROM schedules s JOIN revisions r ON r.id = s.revision"
            " WHERE s.week_start = ? ORDER BY s.version",
            (week_start.isoformat(),),
        )
        return [VersionInfo(v, r, n, datetime.fromisoformat(t), st) for v, r, n, t, st in rows]

    def add_schedule(self, result: ScheduleResult, revision: int, solved_at: datetime) -> int:
        """Save a solved week as its next version and return the version number."""
        self._check_writing()
        if result.week_start is None:
            raise ValueError("a stored schedule needs its week_start")
        week = result.week_start.isoformat()
        latest = self.db.execute(
            "SELECT MAX(version) FROM schedules WHERE week_start = ?", (week,)
        ).fetchone()[0]
        version = (latest or 0) + 1
        self.db.execute(
            "INSERT INTO schedules (week_start, version, revision, solved_at, status, body)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (week, version, revision, solved_at.isoformat(), result.status, result.model_dump_json()),
        )
        return version

    # --- Inspection -----------------------------------------------------------

    def dump(self) -> dict[str, list[tuple]]:
        """Every row of every table, for tests that check nothing changed."""
        names: Sequence[str] = ("schema_version", "revisions", "rules", "facts", "schedules")
        return {n: self.db.execute(f"SELECT * FROM {n} ORDER BY rowid").fetchall() for n in names}
