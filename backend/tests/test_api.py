"""The HTTP API (main.py), through FastAPI's TestClient.

Every test uses its own temporary database (PLIANT_DB). The rules, dates and
changes are those of the planner tests: "today" is Tue 2026-12-08, and the
weeks of 2026-12-14 and 2026-12-21 are planned. Every refusal checks that
the database is unchanged.
"""

import logging
from datetime import date, datetime, time

import pytest
from fastapi.testclient import TestClient

import app.api.main as api
from app.api.api_models import ERROR_STATUS, ErrorCode
from app.core.schema import Override, SessionGoal
from app.store.storage import Store
from test_planner import COMMUTE, DOCTOR, FIRST, SECOND, TODAY, base_rules, one_off

# Every test here solves weeks (in its fixtures or itself), so the whole
# module is slow. Quick runs skip it: pytest -m "not slow".
pytestmark = pytest.mark.slow

NOW = TODAY.isoformat()
CLASH = one_off("dentist", date(2026, 12, 16), time(20), time(21))  # during Wednesday's shift


def js(model):
    return model.model_dump(mode="json")


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    monkeypatch.setenv("PLIANT_DB", str(path))
    return path


@pytest.fixture
def client(db):
    return TestClient(api.app)


@pytest.fixture
def planned(client):
    """The base rules stored (revision 1) and both weeks planned."""
    body = {"now": NOW, "note": "base rules", "base_revision": None,
            "add": [js(r) for r in base_rules()], "facts": js(COMMUTE)}
    assert client.post("/changes", json=body).status_code == 201
    for week in (FIRST, SECOND):
        response = client.post(f"/weeks/{week}", json={"now": NOW, "base_revision": 1})
        assert response.status_code == 201, response.json()
    return client


def dump(db):
    with Store(db) as store:
        return store.dump()


def change(add=(), remove=(), base=1, note="a change", **extra):
    return {"now": NOW, "note": note, "base_revision": base,
            "add": [js(r) for r in add], "remove": list(remove), **extra}


def error_of(response):
    return response.json()["error"]


# --- Health and reading --------------------------------------------------------

def test_health_on_an_empty_database(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "schema_version": 1, "revision": None}


def test_rules_and_facts_now_and_as_of_a_revision(planned, db):
    five = SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=5, session_minutes=60)
    assert planned.post("/changes", json=change(add=[five], note="five")).status_code == 201
    with Store(db) as store:
        assert planned.get("/rules").json() == [js(r) for r in store.rules()]
        assert planned.get("/rules?as_of=1").json() == [js(r) for r in store.rules(as_of=1)]
        assert planned.get("/facts").json() == js(store.facts())
    assert [r["note"] for r in planned.get("/revisions").json()] == ["base rules", "five"]


def test_planned_weeks_are_listed(planned):
    assert planned.get("/weeks").json() == [str(FIRST), str(SECOND)]


# --- Preview -------------------------------------------------------------------

def test_preview_saves_nothing_and_matches_what_apply_saves(planned, db):
    before = dump(db)
    preview = planned.post("/changes/preview", json=change(add=[DOCTOR]))
    assert preview.status_code == 200
    body = preview.json()
    assert body["accepted"] is True and body["base_revision"] == 1 and body["refusal"] is None
    assert dump(db) == before
    applied = planned.post("/changes", json=change(add=[DOCTOR], preview_fingerprint=body["fingerprint"]))
    assert applied.status_code == 201
    assert applied.json()["results"] == body["results"]


def test_preview_of_a_clash_answers_with_the_refusal_and_saves_nothing(planned, db):
    before = dump(db)
    response = planned.post("/changes/preview", json=change(add=[CLASH]))
    assert response.status_code == 200
    body = response.json()
    assert body["accepted"] is False and body["fingerprint"] is None
    refusal = body["refusal"]
    assert refusal["week_start"] == str(FIRST) and refusal["kind"] == "hard_clash"
    assert any(
        set(c["rule_ids"]) == {"dentist", "shift-weekly"}
        and c["overlap_start"] == "2026-12-16T20:00:00" and c["overlap_end"] == "2026-12-16T21:00:00"
        for c in refusal["conflicts"]
    )
    assert dump(db) == before


# --- Apply ---------------------------------------------------------------------

def test_apply_saves_a_revision_and_new_versions(planned):
    response = planned.post("/changes", json=change(add=[DOCTOR], note="doctor on Tuesday"))
    assert response.status_code == 201 and response.json()["revision"] == 2
    week = planned.get(f"/weeks/{FIRST}").json()
    assert week["version"] == 2 and week["revision"] == 2
    moved = [c for c in week["schedule"]["changes"] if c["kind"] != "added"]
    assert [(c["rule_id"], c["before_start"][:10]) for c in moved] == [("sleep", "2026-12-15")]
    versions = planned.get(f"/weeks/{FIRST}/versions").json()
    assert [(v["version"], v["note"]) for v in versions] == [(1, "base rules"), (2, "doctor on Tuesday")]
    assert planned.get(f"/weeks/{FIRST}?version=1").json()["version"] == 1


def test_apply_with_the_fingerprint_of_another_change_is_refused(planned, db):
    other = planned.post("/changes/preview", json=change(add=[DOCTOR])).json()["fingerprint"]
    later_doctor = DOCTOR.model_copy(update={"start_time": time(14), "end_time": time(15)})
    before = dump(db)
    response = planned.post("/changes", json=change(add=[later_doctor], preview_fingerprint=other))
    assert response.status_code == 409
    error = error_of(response)
    assert error["code"] == "preview_changed"
    assert error["details"]["fingerprint"] not in (None, other)
    assert dump(db) == before


def test_a_second_change_on_the_same_base_is_stale(planned, db):
    assert planned.post("/changes/preview", json=change(add=[DOCTOR])).status_code == 200
    assert planned.post("/changes", json=change(add=[DOCTOR])).status_code == 201
    before = dump(db)
    five = SessionGoal(id="exercise", title="Exercise", min_sessions_per_week=5, session_minutes=60)
    response = planned.post("/changes", json=change(add=[five]))  # still on revision 1
    assert response.status_code == 409
    assert error_of(response)["code"] == "stale_revision"
    assert error_of(response)["details"] == {"current_revision": 2}
    assert dump(db) == before


# --- Shortcuts -----------------------------------------------------------------

def test_shortcuts_each_make_one_revision_and_replan(planned):
    added = planned.post("/rules", json={"now": NOW, "base_revision": 1, "rule": js(DOCTOR)})
    assert added.status_code == 201 and added.json()["revision"] == 2
    removed = planned.delete(f"/rules/doctor?now={NOW}&base_revision=2")
    assert removed.status_code == 200 and removed.json()["revision"] == 3
    facts = planned.put("/facts", json={"now": NOW, "base_revision": 3, "facts": {"commute_minutes": 45}})
    assert facts.status_code == 200 and facts.json()["revision"] == 4
    assert planned.get(f"/weeks/{FIRST}/versions").json()[-1]["version"] == 4
    assert [r["note"] for r in planned.get("/revisions").json()][1:] == [
        "add doctor", "remove doctor", "update facts"
    ]


def test_deleting_an_unknown_rule_is_not_found(planned):
    response = planned.delete(f"/rules/nothing?now={NOW}&base_revision=1")
    assert response.status_code == 404 and error_of(response)["code"] == "not_found"


# --- Every error code ----------------------------------------------------------
# One trigger per code. The last test checks that the triggers cover exactly
# the codes in ErrorCode, so a new code cannot be added without a test.

def missing_now(client):
    body = change(add=[DOCTOR])
    del body["now"]
    return client.post("/changes/preview", json=body)


def override_of_missing_rule(client):
    orphan = Override(id="x", rule_id="no-such-rule", date=date(2026, 12, 16), start_time=time(21))
    return client.post("/changes", json=change(add=[orphan]))


def clash(client):
    return client.post("/changes", json=change(add=[CLASH]))


def override_of_a_started_shift(client):
    late = Override(id="late", rule_id="shift-weekly", date=date(2026, 12, 16), start_time=time(21))
    return client.post("/changes", json={**change(add=[late]), "now": "2026-12-16T20:00:00"})


def old_base_revision(client):
    return client.post("/changes", json=change(add=[DOCTOR], base=0))


def wrong_fingerprint(client):
    return client.post("/changes", json=change(add=[DOCTOR], preview_fingerprint="not-the-preview"))


def week_planned_twice(client):
    return client.post(f"/weeks/{FIRST}", json={"now": NOW, "base_revision": 1})


def unknown_week(client):
    return client.get("/weeks/2027-01-04")


TRIGGERS = {
    ErrorCode.INVALID_REQUEST: missing_now,
    ErrorCode.INVALID_CHANGE: override_of_missing_rule,
    ErrorCode.HARD_CLASH: clash,
    ErrorCode.WEEK_REFUSED: override_of_a_started_shift,
    ErrorCode.STALE_REVISION: old_base_revision,
    ErrorCode.PREVIEW_CHANGED: wrong_fingerprint,
    ErrorCode.NOT_PLANNABLE: week_planned_twice,
    ErrorCode.NOT_FOUND: unknown_week,
}


@pytest.mark.parametrize("code", list(TRIGGERS), ids=str)
def test_every_error_code(planned, db, code):
    before = dump(db)
    response = TRIGGERS[code](planned)
    assert response.status_code == ERROR_STATUS[code]
    error = error_of(response)
    assert error["code"] == code.value and error["message"]
    assert dump(db) == before


def test_every_error_code_has_a_trigger():
    assert set(TRIGGERS) == set(ErrorCode)


def test_a_hard_clash_names_the_rules_and_dates(planned):
    details = error_of(clash(planned))["details"]
    assert details["week_start"] == str(FIRST)
    assert any(set(c["rule_ids"]) == {"dentist", "shift-weekly"} for c in details["conflicts"])


# --- Validation ----------------------------------------------------------------

@pytest.mark.parametrize("bad", [
    {"add": [{"kind": "spaceship", "id": "x"}]},
    {"add": [{**js(SessionGoal(id="e", title="E", min_sessions_per_week=1, session_minutes=60)), "session_minutes": 10}]},
    {"now": "2026-12-08T12:00:00Z"},
    {"now": "2026-12-08T12:00:00+01:00"},
    {"surprise": True},
], ids=["unknown-kind", "ten-minute-session", "utc-now", "offset-now", "unknown-field"])
def test_invalid_requests_name_the_field_and_save_nothing(planned, db, bad):
    before = dump(db)
    response = planned.post("/changes", json={**change(add=[DOCTOR]), **bad})
    assert response.status_code == 422
    error = error_of(response)
    assert error["code"] == "invalid_request" and error["details"]["errors"]
    assert all(e["loc"] and "input" not in e for e in error["details"]["errors"])
    assert dump(db) == before


def test_unknown_paths_and_versions_are_not_found(planned):
    assert error_of(planned.get("/nothing"))["code"] == "not_found"
    assert error_of(planned.get(f"/weeks/{FIRST}?version=9"))["code"] == "not_found"
    assert error_of(planned.get("/weeks/2027-01-04/versions"))["code"] == "not_found"
    assert error_of(planned.get("/rules?as_of=9"))["code"] == "not_found"


# --- Logging and settings ------------------------------------------------------

def test_nothing_logs_request_bodies(client, caplog):
    secret_note = "note-that-must-not-be-logged"
    secret_title = "Title That Must Not Be Logged"
    rule = SessionGoal(id="exercise", title=secret_title, min_sessions_per_week=4, session_minutes=60)
    with caplog.at_level(logging.DEBUG):
        client.post("/changes/preview", json=change(add=[rule], base=None, note=secret_note))
        client.post("/changes", json=change(add=[rule], base=None, note=secret_note))
        client.post("/changes", json={**change(add=[rule], base=None, note=secret_note), "now": "bad"})
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert secret_note not in logged and secret_title not in logged


def test_the_database_comes_from_pliant_db(client, db):
    assert client.get("/health").status_code == 200
    assert db.exists()


def test_the_server_binds_to_localhost_only(monkeypatch):
    seen = {}
    monkeypatch.setattr(api.uvicorn, "run", lambda app, host, port: seen.update(host=host, port=port))
    monkeypatch.setenv("PLIANT_PORT", "8123")
    api.main()
    assert seen == {"host": "127.0.0.1", "port": 8123}
