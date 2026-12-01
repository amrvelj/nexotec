"""KAN-880 (AS1-12 follow-up; Anto, 2026-12-01, option B): while a passed quality check still holds,
no further check is recorded — 409 `service_order_check_passed_holds`, and D10 offers none with its
reason. A finding after a pass is put right by opening the position again: once the work is done
again, the pass no longer holds (decision 84) and a new check — which can fail, with its note — is
offered. The record stays append-only and a later pass never replaces an earlier fail (check 34)."""

from __future__ import annotations

import uuid

import pytest

from app.core.auth import AccessRole
from tests.aftersales.service_order_support import (
    add_job,
    add_position,
    headers,
    labour_by_time,
    make_betrieb,
    new_order,
)
from tests.identity_support import create_user


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _tech(betrieb, user_id: uuid.UUID, if_match: int | None = None) -> dict[str, str]:
    return headers(betrieb, AccessRole.TECHNICIAN, user_id=user_id, if_match=if_match)


def _read(client, betrieb, order: dict) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))


def _check(client, betrieb, order: dict, *, passed: bool, note: str | None = None):
    order = _read(client, betrieb, order)
    body: dict = {"passed": passed}
    if note is not None:
        body["note"] = note
    return client.post(f"/v1/service-orders/{order['id']}/quality-checks", json=body,
                       headers=headers(betrieb, if_match=order["version"]))


def _work(client, betrieb, order: dict, tech: uuid.UUID, position_id: str) -> dict:
    _ok(client.post(f"/v1/technician/positions/{position_id}/clock", json={}, headers=_tech(betrieb, tech)), 201)
    _ok(client.post(f"/v1/technician/positions/{position_id}/done", json={},
                    headers=_tech(betrieb, tech, if_match=_read(client, betrieb, order)["version"])))
    return _read(client, betrieb, order)


@pytest.fixture()
def passed(client, db_session, betrieb) -> tuple[dict, uuid.UUID, str]:
    """An order whose one labour position needs the check, done by Marco, checked and passed."""

    tech = uuid.UUID(create_user(client, str(betrieb.id), firstName="Marco", lastName="Mechaniker", role="technician",
                                 accessRoles=["technician"], isDealerManager=False)["id"])
    order = add_job(client, betrieb, new_order(client, db_session, betrieb))
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id,
                             **labour_by_time(betrieb, "1.5", text="Bremsen", checkNeeded=True)), 201)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                            json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "accepted"}]},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    position = next(p["id"] for p in order["jobs"][0]["positions"] if p["kind"] == "labour_time")
    order = _work(client, betrieb, order, tech, position)
    order = _ok(_check(client, betrieb, order, passed=True), 201)
    return order, tech, position


def test_while_a_pass_holds_d10_offers_no_check_and_says_why(client, betrieb, passed):
    order, _tech_id, _position = passed
    assert order["workshopStatus"] == "checked"
    assert order["qualityCheckRefusal"] == "service_order_check_passed_holds"


@pytest.mark.parametrize("result", [True, False])
def test_a_further_check_is_refused_while_the_pass_holds(client, betrieb, passed, result):
    order, _tech_id, _position = passed
    refused = _check(client, betrieb, order, passed=result, note=None if result else "Doch nicht gut")
    assert refused.status_code == 409
    assert refused.json()["error"]["details"]["reason"] == "service_order_check_passed_holds"
    order = _read(client, betrieb, order)
    assert [c["passed"] for c in order["qualityChecks"]] == [True]
    assert order["workshopStatus"] == "checked"


def test_a_finding_after_a_pass_goes_through_the_work_and_a_new_check(client, betrieb, passed):
    """Opened again and done again: the pass no longer holds, and the new check is taken — here a
    fail with its note, kept beside the earlier pass."""

    order, tech, position = passed
    _ok(client.post(f"/v1/technician/positions/{position}/reopen", json={},
                    headers=_tech(betrieb, tech, if_match=order["version"])))
    order = _read(client, betrieb, order)
    assert order["qualityCheckRefusal"] == "service_order_check_work_not_done"
    order = _work(client, betrieb, order, tech, position)
    assert order["qualityCheckRefusal"] is None
    failed = _ok(_check(client, betrieb, order, passed=False, note="Bremsweg zu lang"), 201)
    assert [(c["passed"], c["note"]) for c in failed["qualityChecks"]] == [(False, "Bremsweg zu lang"), (True, None)]
    assert failed["workshopStatus"] == "in_work"
