"""KAN-888 (AS1-12 follow-up; decision 58: «the people who worked on it see the note»): the
technician reads a failed check's full note on the phone (P2), not only the notice's first 63
characters — the order's latest check while the fail is open (the desk's mark, KAN-891; Anto,
option A), with who and when; never a price (check 25). And the notice of a fail opens a job the
check judged that the person clocked on, his latest such clock; producer and consumer agree on
`jobs`."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from app.aftersales.services import quality_checks
from app.core.auth import AccessRole
from app.core.outbox_model import OutboxMessage
from tests.aftersales.service_order_support import (
    add_job,
    add_position,
    headers,
    labour_by_time,
    make_betrieb,
    new_order,
)
from tests.identity_support import create_user

NOTE = (
    "Bremsflüssigkeit hinten links nicht entlüftet, Pedal geht zu weit durch. Bitte beide hinteren Sättel "
    "nochmals entlüften, Bremsweg auf der Probefahrt prüfen und das Protokoll im Auftrag ergänzen. Danke!"
)


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _technician(client, betrieb, first: str = "Marco") -> uuid.UUID:
    user = create_user(client, str(betrieb.id), firstName=first, lastName="Mechaniker", role="technician",
                       accessRoles=["technician"], isDealerManager=False)
    return uuid.UUID(user["id"])


def _tech(betrieb, user_id: uuid.UUID, if_match: int | None = None) -> dict[str, str]:
    return headers(betrieb, AccessRole.TECHNICIAN, user_id=user_id, if_match=if_match)


def _read(client, betrieb, order: dict) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))


def _labour_id(order: dict, job: int) -> str:
    return next(p["id"] for p in order["jobs"][job]["positions"] if p["kind"] == "labour_time")


def _job_with_labour(client, betrieb, order: dict, name: str, *, check_needed: bool) -> dict:
    order = add_job(client, betrieb, _read(client, betrieb, order), name=name)
    job_id = order["jobs"][-1]["id"]
    order = _ok(add_position(client, betrieb, order, job_id,
                             **labour_by_time(betrieb, "1", text=name, checkNeeded=check_needed)), 201)
    return _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                           json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "accepted"}]},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _work(client, betrieb, order: dict, tech: uuid.UUID, position_id: str) -> dict:
    _ok(client.post(f"/v1/technician/positions/{position_id}/clock", json={}, headers=_tech(betrieb, tech)), 201)
    version = _read(client, betrieb, order)["version"]
    _ok(client.post(f"/v1/technician/positions/{position_id}/done", json={},
                    headers=_tech(betrieb, tech, if_match=version)))
    return _read(client, betrieb, order)


def _arrived(client, db_session, betrieb) -> dict:
    order = new_order(client, db_session, betrieb)
    order = _job_with_labour(client, betrieb, order, "Bremsen", check_needed=True)
    return _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _fail(client, betrieb, order: dict, note: str = NOTE) -> dict:
    order = _read(client, betrieb, order)
    return _ok(client.post(f"/v1/service-orders/{order['id']}/quality-checks", json={"passed": False, "note": note},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _p2(client, betrieb, tech: uuid.UUID, job_id: str) -> dict:
    return _ok(client.get(f"/v1/technician/jobs/{job_id}", headers=_tech(betrieb, tech)))


def test_a_technician_only_user_reads_the_full_note_of_a_200_character_fail_on_p2(client, db_session, betrieb):
    assert len(NOTE) >= 200
    tech = _technician(client, betrieb)
    order = _arrived(client, db_session, betrieb)
    order = _work(client, betrieb, order, tech, _labour_id(order, 0))
    before = dt.datetime.now(dt.UTC)
    _fail(client, betrieb, order)

    job = _p2(client, betrieb, tech, order["jobs"][0]["id"])
    failed = job["failedCheck"]
    assert failed["note"] == NOTE
    assert failed["checkedByLabel"] == "Sandra Kundendienst"
    assert dt.datetime.fromisoformat(failed["checkedAt"]) >= before.replace(microsecond=0)
    assert set(failed) == {"note", "checkedByLabel", "checkedAt"}
    # A technician-only user cannot open the desk's order page, where D10 shows the note.
    assert client.get(f"/v1/service-orders/{order['id']}", headers=_tech(betrieb, tech)).status_code == 403


def test_p2_shows_the_fail_while_it_is_open_through_the_rework(client, db_session, betrieb):
    """Anto, 2026-12-01, option A: P2 shows the fail as long as it is open — the desk's mark —
    through his clock, the work done again and the wait for the new check; a pass ends it."""

    tech = _technician(client, betrieb)
    order = _arrived(client, db_session, betrieb)
    position = _labour_id(order, 0)
    order = _work(client, betrieb, order, tech, position)
    job_id = order["jobs"][0]["id"]
    assert _p2(client, betrieb, tech, job_id)["failedCheck"] is None  # no check yet
    failed = _fail(client, betrieb, order)
    reopened = _ok(client.post(f"/v1/technician/positions/{position}/reopen", json={},
                               headers=_tech(betrieb, tech, if_match=failed["version"])))
    assert reopened["failedCheck"]["note"] == NOTE
    # His clock starts the rework: the fail no longer holds (decision 84), but it is still open.
    started = _ok(client.post(f"/v1/technician/positions/{position}/clock", json={}, headers=_tech(betrieb, tech)),
                  201)
    assert started["job"]["failedCheck"]["note"] == NOTE
    version = _read(client, betrieb, order)["version"]
    done = _ok(client.post(f"/v1/technician/positions/{position}/done", json={},
                           headers=_tech(betrieb, tech, if_match=version)))
    assert done["job"]["failedCheck"]["note"] == NOTE
    # Done again, the car waits for the new check: still open, the desk's mark agrees.
    order = _read(client, betrieb, order)
    assert order["qualityCheckFailed"] is True
    assert _p2(client, betrieb, tech, job_id)["failedCheck"]["note"] == NOTE
    # A pass — with a note of its own — ends it and is never shown as a fail.
    passed = _ok(client.post(f"/v1/service-orders/{order['id']}/quality-checks",
                             json={"passed": True, "note": "Bremsen jetzt in Ordnung"},
                             headers=headers(betrieb, if_match=order["version"])), 201)
    assert passed["qualityCheckFailed"] is False
    assert _p2(client, betrieb, tech, job_id)["failedCheck"] is None


def test_the_customers_stop_of_the_failed_work_ends_it_on_p2(client, db_session, betrieb):
    """The fail's other end (KAN-891): the customer's stop or no on the work it judged — here a stop
    (a no on a job with clocked time, hours billed); the plain no is KAN-891's own test."""

    tech = _technician(client, betrieb)
    order = _arrived(client, db_session, betrieb)
    order = _job_with_labour(client, betrieb, order, "Licht", check_needed=False)
    order = _work(client, betrieb, order, tech, _labour_id(order, 0))
    order = _work(client, betrieb, order, tech, _labour_id(order, 1))
    failed = _fail(client, betrieb, order)
    other_job = failed["jobs"][1]["id"]
    assert _p2(client, betrieb, tech, other_job)["failedCheck"]["note"] == NOTE  # the order's fail, every job
    _ok(client.post(f"/v1/service-orders/{failed['id']}/answers",
                    json={"channel": "desk", "jobs": [{"jobId": failed["jobs"][0]["id"], "result": "declined",
                                                       "note": "Kunde verzichtet", "hoursBilled": True}]},
                    headers=headers(betrieb, if_match=failed["version"])), 201)
    assert _p2(client, betrieb, tech, other_job)["failedCheck"] is None


def _published_jobs(db_session) -> dict[str, str]:
    (fact,) = db_session.scalars(select(OutboxMessage).where(OutboxMessage.event_type == quality_checks.FAILED_EVENT))
    assert set(fact.payload["jobs"]) == set(fact.payload["people"])
    return fact.payload["jobs"]


def test_the_notice_opens_his_latest_clocked_job_among_those_the_check_judged(client, db_session, betrieb):
    """Clocked on job A, then on job B, both judged: the notice opens B (KAN-815 re-review)."""

    tech = _technician(client, betrieb)
    order = _arrived(client, db_session, betrieb)
    order = _job_with_labour(client, betrieb, order, "Licht", check_needed=False)
    order = _work(client, betrieb, order, tech, _labour_id(order, 0))
    order = _work(client, betrieb, order, tech, _labour_id(order, 1))
    _fail(client, betrieb, order)
    assert _published_jobs(db_session) == {str(tech): order["jobs"][1]["id"]}


def test_the_notice_prefers_a_judged_job_over_a_later_clock_on_a_stopped_one(client, db_session, betrieb):
    """His latest clock is on a job the customer stopped before the check, which the check did not
    judge: the notice opens the judged job he clocked on, where the note's work is."""

    tech = _technician(client, betrieb)
    order = _arrived(client, db_session, betrieb)
    order = _job_with_labour(client, betrieb, order, "Scheibenwischer", check_needed=False)
    order = _work(client, betrieb, order, tech, _labour_id(order, 0))
    stopped_job = order["jobs"][1]["id"]
    _ok(client.post(f"/v1/technician/positions/{_labour_id(order, 1)}/clock", json={}, headers=_tech(betrieb, tech)),
        201)
    order = _read(client, betrieb, order)
    _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                    json={"channel": "desk", "jobs": [{"jobId": stopped_job, "result": "declined",
                                                       "note": "Kunde verzichtet", "hoursBilled": True}]},
                    headers=headers(betrieb, if_match=order["version"])), 201)
    _fail(client, betrieb, order)
    assert _published_jobs(db_session) == {str(tech): order["jobs"][0]["id"]}
