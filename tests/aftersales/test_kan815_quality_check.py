"""KAN-815 (AS1-12): the quality check at the desk — section 3.6, D10; ruling 43,
decisions 50, 58, 84; checks 32, 33, 34.

A labour position can carry «Prüfung nötig»; with it the check is offered once all
labour of the accepted jobs is done; passed or not, a fail needs a note; somebody who
clocked on the order cannot check it; a fail puts the car back in work, marks the order
«Kontrolle nicht bestanden» and tells the people who worked on it; every check is kept;
a job accepted, or labour done again, after the check sends the car back to work.
«Checked» is worked out, never stored."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, update

from app.aftersales.models.service_order import ServiceOrder, ServiceOrderQualityCheck, ServiceOrderState
from app.aftersales.models.service_stay import ServiceOrderWorkshopStatus, WorkshopStatus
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
    waits_again,
)
from tests.identity_support import create_user
from tests.postgres_only import POSTGRES_SQL


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _reason(response) -> str:
    return response.json()["error"]["details"]["reason"]


def _technician(client, betrieb, first: str = "Marco", last: str = "Mechaniker") -> uuid.UUID:
    user = create_user(client, str(betrieb.id), firstName=first, lastName=last, role="technician",
                       accessRoles=["technician"], isDealerManager=False)
    return uuid.UUID(user["id"])


def _tech(betrieb, user_id: uuid.UUID, if_match: int | None = None) -> dict[str, str]:
    return headers(betrieb, AccessRole.TECHNICIAN, user_id=user_id, if_match=if_match)


def _read(client, betrieb, order: dict) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))


def _status(db_session, order: dict) -> WorkshopStatus:
    db_session.expire_all()
    return db_session.scalar(
        select(ServiceOrderWorkshopStatus.status).where(
            ServiceOrderWorkshopStatus.service_order_id == uuid.UUID(order["id"])
        )
    )


def _accept(client, betrieb, order: dict, job_id: str) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                           json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "accepted"}]},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _order(client, db_session, betrieb, *, check_needed: bool = True) -> dict:
    """An accepted order with its car here: one job, one labour position by time (with
    «Prüfung nötig» unless said otherwise) and a text."""

    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order)
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id,
                             **labour_by_time(betrieb, "1.5", text="Bremsen", checkNeeded=check_needed)), 201)
    order = _ok(add_position(client, betrieb, order, job_id, kind="text", text="Hinweis"), 201)
    order = _accept(client, betrieb, order, job_id)
    return _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _labour(order: dict, job: int = 0) -> list[dict]:
    return [p for p in order["jobs"][job]["positions"] if p["kind"] == "labour_time"]


def _work(client, betrieb, order: dict, tech: uuid.UUID, position_id: str) -> dict:
    """The technician clocks on the position and reports it done; the order as it is then."""

    _ok(client.post(f"/v1/technician/positions/{position_id}/clock", json={}, headers=_tech(betrieb, tech)), 201)
    version = _read(client, betrieb, order)["version"]
    _ok(client.post(f"/v1/technician/positions/{position_id}/done", json={},
                    headers=_tech(betrieb, tech, if_match=version)))
    return _read(client, betrieb, order)


def _check(client, betrieb, order: dict, *, passed: bool, note: str | None = None, request_headers=None):
    body: dict = {"passed": passed}
    if note is not None:
        body["note"] = note
    return client.post(f"/v1/service-orders/{order['id']}/quality-checks", json=body,
                       headers=request_headers or headers(betrieb, if_match=order["version"]))


@pytest.fixture()
def worked(client, db_session, betrieb) -> tuple[dict, uuid.UUID]:
    """An order whose one labour position needs the check and was done by Marco."""

    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    return _work(client, betrieb, order, tech, _labour(order)[0]["id"]), tech


# --- criterion 1: «Prüfung nötig» on a labour position ------------------------------------------


def test_a_typed_labour_position_carries_check_needed_and_a_change_moves_the_order(client, db_session, betrieb):
    order = _order(client, db_session, betrieb, check_needed=False)
    position = _labour(order)[0]
    assert position["checkNeeded"] is False
    changed = _ok(client.patch(f"/v1/service-orders/{order['id']}/positions/{position['id']}",
                               json={"checkNeeded": True}, headers=headers(betrieb, if_match=order["version"])))
    assert _labour(changed)[0]["checkNeeded"] is True
    assert changed["version"] == order["version"] + 1
    # «Prüfung nötig» moves no amount: the accepted job does not wait for the answer again.
    assert changed["jobs"][0]["answerState"] == "accepted"
    history = _ok(client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)))
    change = next(e for e in history["items"] if e["action"] == "service_order_position_changed")
    assert change["before"]["checkNeeded"] is False and change["after"]["checkNeeded"] is True
    # Left out, it stays.
    again = _ok(client.patch(f"/v1/service-orders/{order['id']}/positions/{position['id']}",
                             json={"text": "Bremsen vorne"}, headers=headers(betrieb, if_match=changed["version"])))
    assert _labour(again)[0]["checkNeeded"] is True


def test_a_text_position_cannot_need_the_check(client, db_session, betrieb):
    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order)
    refused = add_position(client, betrieb, order, order["jobs"][0]["id"], kind="text", text="Hinweis",
                           checkNeeded=True)
    assert refused.status_code == 422
    assert refused.json()["error"]["details"]["field"] == "checkNeeded"
    made = _ok(add_position(client, betrieb, order, order["jobs"][0]["id"], kind="text", text="Hinweis"), 201)
    text = made["jobs"][0]["positions"][0]
    change = client.patch(f"/v1/service-orders/{order['id']}/positions/{text['id']}", json={"checkNeeded": True},
                          headers=headers(betrieb, if_match=made["version"]))
    assert change.status_code == 422
    assert change.json()["error"]["details"]["field"] == "checkNeeded"


# --- check 32: without «check needed» the car is checked as soon as all work is done ---------------


def test_check_32_without_check_needed_all_work_done_is_checked_and_no_check_is_offered(client, db_session, betrieb):
    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb, check_needed=False)
    order = _work(client, betrieb, order, tech, _labour(order)[0]["id"])
    assert _status(db_session, order) is WorkshopStatus.CHECKED
    assert order["qualityCheckRefusal"] == "service_order_check_not_needed"
    refused = _check(client, betrieb, order, passed=True)
    assert refused.status_code == 409
    assert _reason(refused) == "service_order_check_not_needed"


def test_with_check_needed_all_work_done_waits_for_the_check(client, db_session, betrieb, worked):
    order, _tech_id = worked
    assert _status(db_session, order) is WorkshopStatus.WORK_DONE
    assert order["qualityCheckRefusal"] is None
    assert order["qualityChecks"] == [] and order["qualityCheckFailed"] is False


def test_the_check_is_refused_while_work_is_not_done(client, db_session, betrieb):
    order = _order(client, db_session, betrieb)
    assert order["qualityCheckRefusal"] == "service_order_check_work_not_done"
    refused = _check(client, betrieb, order, passed=True)
    assert refused.status_code == 409
    assert _reason(refused) == "service_order_check_work_not_done"


def test_a_passed_check_makes_the_car_checked_and_is_kept_with_who_and_when(client, db_session, betrieb, worked):
    order, _tech_id = worked
    checked = _ok(_check(client, betrieb, order, passed=True, note="Probefahrt ok"), 201)
    assert _status(db_session, order) is WorkshopStatus.CHECKED
    assert checked["workshopStatus"] == "checked"
    assert checked["version"] == order["version"] + 1
    (row,) = checked["qualityChecks"]
    assert row["passed"] is True and row["note"] == "Probefahrt ok"
    assert row["checkedBy"] == str(betrieb.user_id) and row["checkedByLabel"]
    history = _ok(client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)))
    assert any(e["action"] == "service_order_quality_checked" for e in history["items"])
    # A pass tells nobody.
    assert db_session.scalars(select(OutboxMessage).where(OutboxMessage.event_type == quality_checks.FAILED_EVENT)).all() == []


def test_the_check_takes_the_order_version(client, db_session, betrieb, worked):
    order, _tech_id = worked
    stale = _check(client, betrieb, order, passed=True, request_headers=headers(betrieb, if_match=order["version"] - 1))
    assert stale.status_code == 409
    missing = _check(client, betrieb, order, passed=True, request_headers=headers(betrieb))
    assert missing.status_code == 400


# --- check 33: somebody who clocked on the order cannot check it -----------------------------------


def test_check_33_somebody_who_clocked_on_the_order_cannot_check_it(client, db_session, betrieb, worked):
    order, tech = worked
    # The manager may check (ruling 180) — but not when he clocked on the order himself.
    refused = _check(client, betrieb, order, passed=True,
                     request_headers=headers(betrieb, manager=True, user_id=tech, if_match=order["version"]))
    assert refused.status_code == 409
    assert _reason(refused) == "service_order_checker_clocked"
    assert db_session.scalars(select(ServiceOrderQualityCheck)).all() == []


def test_check_33_is_answered_from_the_clocks_not_from_a_role(client, db_session, betrieb):
    """The desk user clocked on the order (as the manager may clock): a stopped clock bars him
    as well as a running one would."""

    order = _order(client, db_session, betrieb)
    manager = headers(betrieb, manager=True)
    _ok(client.post(f"/v1/technician/positions/{_labour(order)[0]['id']}/clock", json={}, headers=manager), 201)
    version = _read(client, betrieb, order)["version"]
    _ok(client.post(f"/v1/technician/positions/{_labour(order)[0]['id']}/done", json={},
                    headers=headers(betrieb, manager=True, if_match=version)))
    order = _read(client, betrieb, order)
    refused = _check(client, betrieb, order, passed=True)
    assert refused.status_code == 409
    assert _reason(refused) == "service_order_checker_clocked"


# --- check 34: a failed check needs a note, puts the car back in work, stays listed ----------------


def test_check_34_a_failed_check_needs_a_note(client, db_session, betrieb, worked):
    order, _tech_id = worked
    for note in (None, "   "):
        refused = _check(client, betrieb, order, passed=False, note=note)
        assert refused.status_code == 422
        assert _reason(refused) == "service_order_check_note_required"


def test_check_34_a_fail_is_back_in_work_marked_and_still_listed_after_a_later_pass(client, db_session, betrieb, worked):
    order, tech = worked
    failed = _ok(_check(client, betrieb, order, passed=False, note="Bremsflüssigkeit nicht entlüftet"), 201)
    assert _status(db_session, order) is WorkshopStatus.IN_WORK
    assert failed["qualityCheckFailed"] is True

    # The list carries the mark, sorts by it and filters on it.
    listed = _ok(client.get("/v1/service-orders", params={"filter": "qualityCheckFailed:is:true"},
                            headers=headers(betrieb)))
    assert [row["id"] for row in listed["items"]] == [order["id"]]
    assert listed["items"][0]["qualityCheckFailed"] is True
    assert _ok(client.get("/v1/service-orders", params={"filter": "qualityCheckFailed:is:false"},
                          headers=headers(betrieb)))["items"] == []
    _ok(client.get("/v1/service-orders", params={"sort": "qualityCheckFailed:desc"}, headers=headers(betrieb)))

    # The technician puts it right: opens the position again, works, reports it done.
    position = _labour(failed)[0]["id"]
    reopened = _ok(client.post(f"/v1/technician/positions/{position}/reopen", json={},
                               headers=_tech(betrieb, tech, if_match=failed["version"])))
    assert reopened["positions"][0]["state"] == "open"
    order = _work(client, betrieb, failed, tech, position)
    # The fail no longer holds (labour done after it): the car waits for a new check, the mark stays.
    assert _status(db_session, order) is WorkshopStatus.WORK_DONE
    assert order["qualityCheckFailed"] is True

    passed = _ok(_check(client, betrieb, order, passed=True), 201)
    assert _status(db_session, order) is WorkshopStatus.CHECKED
    assert passed["qualityCheckFailed"] is False
    assert [(c["passed"], c["note"]) for c in passed["qualityChecks"]] == [
        (True, None), (False, "Bremsflüssigkeit nicht entlüftet")
    ]


def test_a_fail_tells_the_people_who_clocked_on_the_order_with_the_note(client, db_session, betrieb, worked):
    order, tech = worked
    _ok(_check(client, betrieb, order, passed=False, note="Bremsflüssigkeit nicht entlüftet"), 201)
    (fact,) = db_session.scalars(select(OutboxMessage).where(OutboxMessage.event_type == quality_checks.FAILED_EVENT))
    assert fact.aggregate_type == "service_order_quality_check"
    assert fact.payload["people"] == [str(tech)]
    assert fact.payload["jobs"] == {str(tech): order["jobs"][0]["id"]}
    assert fact.payload["note"] == "Bremsflüssigkeit nicht entlüftet"
    assert fact.payload["serviceOrderId"] == order["id"]
    assert fact.payload["orderNumber"] == order["orderNumber"]


# --- decision 84, criterion 5: a job accepted after the check sends the car back to work ----------


def test_a_job_accepted_after_the_check_sends_the_car_back_to_work(client, db_session, betrieb, worked):
    order, _tech_id = worked
    order = _ok(_check(client, betrieb, order, passed=True), 201)
    assert _status(db_session, order) is WorkshopStatus.CHECKED
    order = add_job(client, betrieb, order, name="Scheibenwischer")
    job_id = order["jobs"][1]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "0.5", text="Wischer")), 201)
    assert _status(db_session, order) is WorkshopStatus.CHECKED  # not accepted yet: nothing changes
    _accept(client, betrieb, order, job_id)
    assert _status(db_session, order) is WorkshopStatus.IN_WORK


def test_a_job_accepted_after_the_check_without_new_labour_still_undoes_the_check(client, db_session, betrieb, worked):
    """The check no longer holds once a job is accepted after it, even when that job brings no
    open labour: the car waits for a new check."""

    order, _tech_id = worked
    order = _ok(_check(client, betrieb, order, passed=True), 201)
    order = add_job(client, betrieb, order, name="Beratung")
    order = _accept(client, betrieb, order, order["jobs"][1]["id"])
    assert _status(db_session, order) is WorkshopStatus.WORK_DONE
    assert order["qualityCheckRefusal"] is None


def _answer(client, betrieb, order: dict, entry: dict) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/answers", json={"channel": "desk", "jobs": [entry]},
                           headers=headers(betrieb, if_match=_read(client, betrieb, order)["version"])), 201)


def _second_job_worked(client, betrieb, order: dict, tech: uuid.UUID, name: str = "Licht") -> tuple[dict, str]:
    """A second job, accepted, whose labour position Marco clocked on and reported done."""

    order = add_job(client, betrieb, _read(client, betrieb, order), name=name)
    job_id = order["jobs"][-1]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "0.5", text=name)), 201)
    order = _accept(client, betrieb, order, job_id)
    position = next(p["id"] for p in order["jobs"][-1]["positions"] if p["kind"] == "labour_time")
    return _work(client, betrieb, order, tech, position), job_id


@pytest.mark.parametrize("hours_billed", [True, False])
def test_a_job_stopped_after_the_check_leaves_the_check_standing(client, db_session, betrieb, worked, hours_billed):
    """Decision 84 reads the recorded acceptances, never the answer a job last got: stopping a
    job that was accepted before the check is no acceptance, billed or not (review of KAN-815)."""

    order, tech = worked
    order, job_id = _second_job_worked(client, betrieb, order, tech)
    order = _ok(_check(client, betrieb, _read(client, betrieb, order), passed=True), 201)
    assert _status(db_session, order) is WorkshopStatus.CHECKED
    _answer(client, betrieb, order, {"jobId": job_id, "result": "declined", "note": "Kunde verzichtet",
                                     "hoursBilled": hours_billed})
    assert _status(db_session, order) is WorkshopStatus.CHECKED


def test_a_job_accepted_and_worked_after_the_check_then_declined_does_not_revive_the_check(
    client, db_session, betrieb, worked
):
    """Work on the car after the check undoes it, whatever came of that job later: an acceptance
    and a clock after the check are recorded facts (decision 84; review of KAN-815)."""

    order, tech = worked
    order = _ok(_check(client, betrieb, order, passed=True), 201)
    order = add_job(client, betrieb, order, name="Scheibenwischer")
    job_id = order["jobs"][1]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "0.5", text="Wischer")), 201)
    order = _accept(client, betrieb, order, job_id)
    position = next(p["id"] for p in order["jobs"][1]["positions"] if p["kind"] == "labour_time")
    _ok(client.post(f"/v1/technician/positions/{position}/clock", json={}, headers=_tech(betrieb, tech)), 201)
    _answer(client, betrieb, order, {"jobId": job_id, "result": "declined", "note": "Doch nicht",
                                     "hoursBilled": False})
    assert _status(db_session, order) is WorkshopStatus.WORK_DONE


def test_after_a_fail_the_next_check_waits_for_work_on_the_car(client, db_session, betrieb, worked):
    """A fail puts the car back in work (section 3.6): no check is offered or taken until work
    was done on it again (review of KAN-815)."""

    order, _tech_id = worked
    failed = _ok(_check(client, betrieb, order, passed=False, note="Pedal weich"), 201)
    assert failed["qualityCheckRefusal"] == "service_order_check_work_not_done"
    refused = _check(client, betrieb, failed, passed=True)
    assert refused.status_code == 409
    assert _reason(refused) == "service_order_check_work_not_done"


@pytest.mark.parametrize("hours_billed", [True, False])
def test_a_rework_the_customer_declines_after_a_fail_lets_the_car_be_checked_again(
    client, db_session, betrieb, worked, hours_billed
):
    """A failed check ends with a stop or no recorded after it on a job it judged: the customer's
    no to the rework must not hold the car «in work» for good (ADR-244; re-review of KAN-815)."""

    order, tech = worked
    order, job_id = _second_job_worked(client, betrieb, order, tech)
    failed = _ok(_check(client, betrieb, _read(client, betrieb, order), passed=False, note="Licht falsch eingestellt"),
                 201)
    assert _status(db_session, failed) is WorkshopStatus.IN_WORK
    order = _answer(client, betrieb, failed, {"jobId": job_id, "result": "declined", "note": "Kunde verzichtet",
                                              "hoursBilled": hours_billed})
    assert _status(db_session, order) is WorkshopStatus.WORK_DONE
    assert order["qualityCheckRefusal"] is None
    assert order["qualityCheckFailed"] is True
    passed = _ok(_check(client, betrieb, order, passed=True), 201)
    assert _status(db_session, passed) is WorkshopStatus.CHECKED


def test_a_no_to_a_job_never_accepted_does_not_end_a_fail(client, db_session, betrieb, worked):
    """Only a stop or no on a job the check judged ends a fail: declining a recommendation leaves
    the car in work and the next check waits (second re-review of KAN-815)."""

    order, _tech_id = worked
    order = add_job(client, betrieb, order, name="Wischer")
    job_id = order["jobs"][1]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "0.5", text="Wischer")), 201)
    failed = _ok(_check(client, betrieb, order, passed=False, note="Pedal weich"), 201)
    order = _answer(client, betrieb, failed, {"jobId": job_id, "result": "declined", "note": "Nicht nötig"})
    assert _status(db_session, order) is WorkshopStatus.IN_WORK
    assert order["qualityCheckRefusal"] == "service_order_check_work_not_done"
    refused = _check(client, betrieb, order, passed=True)
    assert refused.status_code == 409


def test_a_no_to_a_job_that_waited_again_at_the_fail_does_not_end_it(client, db_session, betrieb, worked):
    """A job accepted before, with no labour done, waiting for the answer again when the check
    failed was not judged by it: declining it ends nothing (third re-review of KAN-815). (A job
    waiting again with labour done is judged: `labour_to_check`.)"""

    order, _tech_id = worked
    order = add_job(client, betrieb, order, name="Licht")
    job_id = order["jobs"][1]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "0.5", text="Licht")), 201)
    order = _accept(client, betrieb, order, job_id)
    # It waits for the customer's answer again (slice 1's reset, still in older orders).
    waits_again(db_session, job_id)
    order = _read(client, betrieb, order)
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "0.2", text="Birne")), 201)
    assert order["jobs"][1]["answerState"] == "waiting"
    failed = _ok(_check(client, betrieb, order, passed=False, note="Pedal weich"), 201)
    order = _answer(client, betrieb, failed, {"jobId": job_id, "result": "declined", "note": "Doch nicht"})
    assert _status(db_session, order) is WorkshopStatus.IN_WORK
    assert order["qualityCheckRefusal"] == "service_order_check_work_not_done"
    db_session.expire_all()
    (check,) = db_session.scalars(select(ServiceOrderQualityCheck))
    assert check.judged_job_ids == [order["jobs"][0]["id"]]


def test_a_fail_holds_the_car_in_work_while_its_job_waits_for_the_answer_to_a_priced_rework(
    client, db_session, betrieb, worked
):
    """S1 of the full review: a priced rework position waits for the customer's answer (its
    «Ergänzung», KAN-1005 PR-6; or the failed job waiting again in an older order); the fail still
    holds, so the car stays «in work», never «checked»."""

    order, tech = worked
    order, _job_b = _second_job_worked(client, betrieb, order, tech)
    failed = _ok(_check(client, betrieb, _read(client, betrieb, order), passed=False, note="Pedal weich"), 201)
    job_a = failed["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, failed, job_a, **labour_by_time(betrieb, "0.5", text="Entlüften")),
                201)
    # KAN-1005 PR-6: the priced rework is an asked addition — its «Ergänzung» waits, job A stays accepted.
    (addition,) = [job for job in order["jobs"] if job["additionOfJobId"] == job_a]
    assert (order["jobs"][0]["answerState"], addition["answerState"]) == ("accepted", "waiting")
    assert _status(db_session, order) is WorkshopStatus.IN_WORK
    assert order["qualityCheckFailed"] is True
    # The same on a job that waits again (slice 1's reset, still in older orders).
    waits_again(db_session, job_a)
    order = _read(client, betrieb, order)
    assert order["jobs"][0]["answerState"] == "waiting"
    assert _status(db_session, order) is WorkshopStatus.IN_WORK
    assert order["qualityCheckFailed"] is True


def test_done_work_needing_the_check_still_needs_it_while_its_job_waits_again(client, db_session, betrieb, worked):
    """S2 of the full review (check 32 as worded: «no position has check needed»): job A's done
    work needs the check; its amount moves and it waits — the car is not «checked» unchecked."""

    order, tech = worked
    order, _job_b = _second_job_worked(client, betrieb, order, tech)
    assert _status(db_session, order) is WorkshopStatus.WORK_DONE
    job_a = order["jobs"][0]["id"]
    order = _read(client, betrieb, order)
    # It waits again (slice 1's reset, still in older orders), and gets a priced labour position, never worked.
    waits_again(db_session, job_a)
    order = _read(client, betrieb, order)
    order = _ok(add_position(client, betrieb, order, job_a, **labour_by_time(betrieb, "0.2", text="Nachziehen")), 201)
    assert order["jobs"][0]["answerState"] == "waiting"
    assert _status(db_session, order) is WorkshopStatus.WORK_DONE
    assert order["qualityCheckRefusal"] is None
    passed = _ok(_check(client, betrieb, order, passed=True), 201)
    assert _status(db_session, passed) is WorkshopStatus.CHECKED


def test_no_check_while_a_clock_runs_on_the_order(client, db_session, betrieb, worked):
    """S3 of the full review: «all work is done» — not while somebody is clocked on the order."""

    order, tech = worked
    order = add_job(client, betrieb, order, name="Licht")
    job_id = order["jobs"][1]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "0.5", text="Licht")), 201)
    order = _accept(client, betrieb, order, job_id)
    position = next(p["id"] for p in order["jobs"][1]["positions"] if p["kind"] == "labour_time")
    _ok(client.post(f"/v1/technician/positions/{position}/clock", json={}, headers=_tech(betrieb, tech)), 201)
    # A confirmed change opens the job's «Ergänzung», which waits; the work goes on (check 6, check 136).
    order = _read(client, betrieb, order)
    order = _ok(add_position(client, betrieb, order, job_id, confirmWhileClocked=True,
                             **labour_by_time(betrieb, "0.2", text="Birne")), 201)
    assert order["jobs"][1]["answerState"] == "accepted"
    assert [job["answerState"] for job in order["jobs"] if job["additionOfJobId"] == job_id] == ["waiting"]
    assert order["qualityCheckRefusal"] == "service_order_check_work_not_done"
    refused = _check(client, betrieb, order, passed=True)
    assert refused.status_code == 409 and _reason(refused) == "service_order_check_work_not_done"


def test_labour_done_again_after_a_pass_sends_the_car_back_to_the_check(client, db_session, betrieb, worked):
    order, tech = worked
    order = _ok(_check(client, betrieb, order, passed=True), 201)
    position = _labour(order)[0]["id"]
    reopened = _ok(client.post(f"/v1/technician/positions/{position}/reopen", json={},
                               headers=_tech(betrieb, tech, if_match=order["version"])))
    assert reopened["positions"][0]["state"] == "open"
    assert _status(db_session, order) is WorkshopStatus.CAR_HERE
    order = _work(client, betrieb, order, tech, position)
    assert _status(db_session, order) is WorkshopStatus.WORK_DONE


# --- criterion 6: nothing stores «checked» -------------------------------------------------------


def test_checked_is_worked_out_never_stored(client, db_session, betrieb, worked):
    order, _tech_id = worked
    _ok(_check(client, betrieb, order, passed=True), 201)
    # Remove the check behind the service's back: the status worked out again is «work done».
    db_session.execute(
        ServiceOrderQualityCheck.__table__.delete().where(
            ServiceOrderQualityCheck.service_order_id == uuid.UUID(order["id"])
        )
    )
    db_session.commit()
    from app.aftersales.services import workshop_status

    row = db_session.get(ServiceOrder, uuid.UUID(order["id"]))
    assert workshop_status.refresh(db_session, row) is WorkshopStatus.WORK_DONE
    db_session.rollback()


# --- frozen; who may ----------------------------------------------------------------------------


@pytest.mark.parametrize("state", [ServiceOrderState.READY_FOR_BILLING, ServiceOrderState.CANCELLED])
def test_a_frozen_order_cannot_be_checked(client, db_session, betrieb, worked, state):
    order, _tech_id = worked
    db_session.execute(update(ServiceOrder).where(ServiceOrder.id == uuid.UUID(order["id"])).values(state=state))
    db_session.commit()
    order = _read(client, betrieb, order)
    assert order["qualityCheckRefusal"] == "service_order_frozen"
    refused = _check(client, betrieb, order, passed=True)
    assert refused.status_code == 409
    assert _reason(refused) == "service_order_frozen"


def test_a_technician_cannot_check_and_another_business_gets_not_found(client, db_session, betrieb, worked):
    order, _tech_id = worked
    colleague = _technician(client, betrieb, "Lea", "Meier")
    as_technician = _check(client, betrieb, order, passed=True,
                           request_headers=_tech(betrieb, colleague, if_match=order["version"]))
    assert as_technician.status_code == 403
    other = make_betrieb(client, db_session)
    elsewhere = _check(client, other, order, passed=True, request_headers=headers(other, if_match=order["version"]))
    assert elsewhere.status_code == 404


def test_a_business_without_the_module_gets_not_found(client, db_session):
    betrieb = make_betrieb(client, db_session, module=False)
    response = client.post(f"/v1/service-orders/{uuid.uuid4()}/quality-checks", json={"passed": True},
                           headers=headers(betrieb, if_match=1))
    assert response.status_code == 404


# --- KAN-891 Q3 (Anto, 2026-12-01, option A): the mark always means a fail is still open ----------


@pytest.mark.parametrize("hours_billed", [True, False])
def test_kan891_the_customer_refusing_the_failed_work_ends_the_mark_when_no_check_is_needed_any_more(
    client, db_session, betrieb, worked, hours_billed
):
    """The failed job is the only one needing the check: the customer's no (or stop) to it leaves
    nothing that needs a check, so the fail is no longer open — the mark ends beside «Kontrolliert»."""

    order, tech = worked
    order, _second = _second_job_worked(client, betrieb, order, tech)
    failed = _ok(_check(client, betrieb, _read(client, betrieb, order), passed=False, note="Bremse zieht schief"), 201)
    assert failed["qualityCheckFailed"] is True
    order = _answer(client, betrieb, failed, {"jobId": failed["jobs"][0]["id"], "result": "declined",
                                              "note": "Kunde verzichtet", "hoursBilled": hours_billed})
    assert _status(db_session, order) is WorkshopStatus.CHECKED
    assert order["qualityCheckFailed"] is False
    assert order["qualityCheckRefusal"] == "service_order_check_not_needed"
    listed = _ok(client.get("/v1/service-orders", params={"filter": "qualityCheckFailed:is:true"},
                            headers=headers(betrieb)))
    assert listed["items"] == []
    # The record keeps the fail (check 34).
    assert [c["passed"] for c in order["qualityChecks"]] == [False]


def test_kan891_a_no_to_other_work_keeps_the_mark_while_the_failed_work_still_needs_the_check(
    client, db_session, betrieb, worked
):
    """Q2 option A: the mark stays until a check passes while a check is still needed."""

    order, tech = worked
    order, second = _second_job_worked(client, betrieb, order, tech)
    failed = _ok(_check(client, betrieb, _read(client, betrieb, order), passed=False, note="Licht zu hoch"), 201)
    order = _answer(client, betrieb, failed, {"jobId": second, "result": "declined", "note": "Kunde verzichtet",
                                              "hoursBilled": True})
    assert order["qualityCheckFailed"] is True


def test_kan891_check_needed_cannot_be_unticked_while_a_fail_is_open(client, db_session, betrieb, worked):
    order, tech = worked
    failed = _ok(_check(client, betrieb, order, passed=False, note="Pedal weich"), 201)
    position = _labour(failed)[0]["id"]
    _ok(client.post(f"/v1/technician/positions/{position}/reopen", json={},
                    headers=_tech(betrieb, tech, if_match=failed["version"])))
    order = _read(client, betrieb, failed)
    refused = client.patch(f"/v1/service-orders/{order['id']}/positions/{position}", json={"checkNeeded": False},
                           headers=headers(betrieb, if_match=order["version"]))
    assert refused.status_code == 409
    assert _reason(refused) == "service_order_check_failed_open"
    order = _read(client, betrieb, order)
    assert _labour(order)[0]["checkNeeded"] is True
    assert order["qualityCheckFailed"] is True
    # Other changes to the position stay open.
    _ok(client.patch(f"/v1/service-orders/{order['id']}/positions/{position}", json={"text": "Bremsen entlüften"},
                     headers=headers(betrieb, if_match=order["version"])))


def test_kan891_a_position_needing_the_check_cannot_be_deleted_while_a_fail_is_open(
    client, db_session, betrieb, worked
):
    order, _tech_id = worked
    failed = _ok(_check(client, betrieb, order, passed=False, note="Pedal weich"), 201)
    job_id = failed["jobs"][0]["id"]
    # On the judged job itself: it waits again (slice 1's reset, still in older orders). On an
    # accepted job the rework would be an «Ergänzung», which the check did not judge.
    waits_again(db_session, job_id)
    order = _ok(add_position(client, betrieb, _read(client, betrieb, failed), job_id,
                             **labour_by_time(betrieb, "0.5", text="Nacharbeit", checkNeeded=True)), 201)
    rework = next(p["id"] for p in _labour(order) if p["text"] == "Nacharbeit")
    refused = client.delete(f"/v1/service-orders/{order['id']}/positions/{rework}",
                            headers=headers(betrieb, if_match=order["version"]))
    assert refused.status_code == 409
    assert _reason(refused) == "service_order_check_failed_open"


def test_kan891_check_needed_can_be_unticked_after_a_pass(client, db_session, betrieb, worked):
    order, tech = worked
    passed = _ok(_check(client, betrieb, order, passed=True), 201)
    position = _labour(passed)[0]["id"]
    _ok(client.post(f"/v1/technician/positions/{position}/reopen", json={},
                    headers=_tech(betrieb, tech, if_match=passed["version"])))
    order = _read(client, betrieb, passed)
    changed = _ok(client.patch(f"/v1/service-orders/{order['id']}/positions/{position}",
                               json={"checkNeeded": False}, headers=headers(betrieb, if_match=order["version"])))
    assert _labour(changed)[0]["checkNeeded"] is False
    assert changed["qualityCheckFailed"] is False


def test_kan891_the_mark_is_the_projections_and_its_one_writer_is_refresh(client, db_session, betrieb, worked):
    order, _tech_id = worked
    _ok(_check(client, betrieb, order, passed=False, note="Pedal weich"), 201)
    db_session.expire_all()
    row = db_session.scalar(select(ServiceOrderWorkshopStatus).where(
        ServiceOrderWorkshopStatus.service_order_id == uuid.UUID(order["id"])))
    assert row.quality_check_failed is True


def test_kan891_a_rework_re_priced_keeps_the_mark_and_the_tick_until_a_pass(client, db_session, betrieb, worked):
    """Reopening the failed work and pricing a rework (an «Ergänzung» since KAN-1005 PR-6, or the
    job waiting again in an older order): the fail stays open — the mark, and «Prüfung nötig» on
    the judged work (KAN-891 review)."""

    order, tech = worked
    failed = _ok(_check(client, betrieb, order, passed=False, note="Pedal weich"), 201)
    position = _labour(failed)[0]["id"]
    _ok(client.post(f"/v1/technician/positions/{position}/reopen", json={},
                    headers=_tech(betrieb, tech, if_match=failed["version"])))
    order = _read(client, betrieb, failed)
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "0.5", text="Nacharbeit")), 201)
    # KAN-1005 PR-6: the rework is an «Ergänzung»; the judged job stays accepted, the fail open.
    assert order["jobs"][0]["answerState"] == "accepted"
    assert order["qualityCheckFailed"] is True
    assert _labour(order)[0]["holdsFailedCheck"] is True
    # The same on the judged job waiting again (slice 1's reset, still in older orders).
    waits_again(db_session, job_id)
    order = _read(client, betrieb, order)
    assert order["qualityCheckFailed"] is True
    assert _labour(order)[0]["holdsFailedCheck"] is True
    refused = client.patch(f"/v1/service-orders/{order['id']}/positions/{position}", json={"checkNeeded": False},
                           headers=headers(betrieb, if_match=order["version"]))
    assert refused.status_code == 409
    assert _reason(refused) == "service_order_check_failed_open"
    order = _accept(client, betrieb, order, job_id)
    assert order["qualityCheckFailed"] is True


def test_kan891_a_job_holding_the_fail_cannot_be_deleted(client, db_session, betrieb):
    """Labour reported done without a clock, a fail, a rework that makes the job wait: deleting the
    job would end the fail without a pass or the customer's answer (KAN-891 review)."""

    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    position = _labour(order)[0]["id"]
    _ok(client.post(f"/v1/technician/positions/{position}/done", json={},
                    headers=_tech(betrieb, tech, if_match=_read(client, betrieb, order)["version"])))
    failed = _ok(_check(client, betrieb, _read(client, betrieb, order), passed=False, note="Pedal weich"), 201)
    job_id = failed["jobs"][0]["id"]
    # It waits again (slice 1's reset, still in older orders): a waiting job could be deleted.
    waits_again(db_session, job_id)
    order = _ok(add_position(client, betrieb, _read(client, betrieb, failed), job_id,
                             **labour_by_time(betrieb, "0.5", text="Nacharbeit")), 201)
    assert order["jobs"][0]["answerState"] == "waiting"
    refused = client.delete(f"/v1/service-orders/{order['id']}/jobs/{job_id}",
                            headers=headers(betrieb, if_match=order["version"]))
    assert refused.status_code == 409
    assert _reason(refused) == "service_order_check_failed_open"
    assert _read(client, betrieb, order)["qualityCheckFailed"] is True


def test_kan891_work_the_fail_did_not_judge_stays_free(client, db_session, betrieb, worked):
    """Only the work the failed check judged holds it open: a job added after the fail keeps its
    «Prüfung nötig» free, and its positions can be deleted."""

    order, _tech_id = worked
    failed = _ok(_check(client, betrieb, order, passed=False, note="Pedal weich"), 201)
    order = add_job(client, betrieb, failed, name="Licht")
    job_id = order["jobs"][1]["id"]
    order = _ok(add_position(client, betrieb, order, job_id,
                             **labour_by_time(betrieb, "0.5", text="Licht", checkNeeded=True)), 201)
    added = next(p for p in order["jobs"][1]["positions"] if p["kind"] == "labour_time")
    assert added["holdsFailedCheck"] is False
    changed = _ok(client.patch(f"/v1/service-orders/{order['id']}/positions/{added['id']}",
                               json={"checkNeeded": False}, headers=headers(betrieb, if_match=order["version"])))
    assert changed["qualityCheckFailed"] is True
    _ok(client.delete(f"/v1/service-orders/{order['id']}/positions/{added['id']}",
                      headers=headers(betrieb, if_match=changed["version"])))


@POSTGRES_SQL  # KAN-904: the migration's backfill runs DISTINCT ON
def test_kan891_the_migrations_backfill_agrees_with_the_rule(client, db_session, betrieb, worked):
    """The one-time backfill of `170c05a055ee` writes the mark as `workshop_status.fail_positions`
    does: a fail held open, a fail the customer's stop ended, one a plain no ended, a pass, an order
    never checked."""

    import importlib.util
    from pathlib import Path

    from sqlalchemy import text

    from app.aftersales.services import workshop_status

    order, tech = worked
    held = _ok(_check(client, betrieb, order, passed=False, note="Pedal weich"), 201)
    ended = _order(client, db_session, betrieb)
    ended = _work(client, betrieb, ended, tech, _labour(ended)[0]["id"])
    ended, _second = _second_job_worked(client, betrieb, ended, tech)
    ended = _ok(_check(client, betrieb, _read(client, betrieb, ended), passed=False, note="Bremse"), 201)
    ended = _answer(client, betrieb, ended, {"jobId": ended["jobs"][0]["id"], "result": "declined",
                                             "note": "Kunde verzichtet", "hoursBilled": True})
    # A plain no (no clock on the job, so no stop): labour reported done without a clock, a fail, a
    # rework re-priced so the job waits again, then the customer declines it.
    declined = _order(client, db_session, betrieb)
    _ok(client.post(f"/v1/technician/positions/{_labour(declined)[0]['id']}/done", json={},
                    headers=_tech(betrieb, tech, if_match=_read(client, betrieb, declined)["version"])))
    declined = _ok(_check(client, betrieb, _read(client, betrieb, declined), passed=False, note="Licht"), 201)
    declined = _ok(add_position(client, betrieb, declined, declined["jobs"][0]["id"],
                                **labour_by_time(betrieb, "0.5", text="Nacharbeit")), 201)
    declined = _answer(client, betrieb, declined, {"jobId": declined["jobs"][0]["id"], "result": "declined",
                                                   "note": "Kunde verzichtet"})
    other = _order(client, db_session, betrieb)
    passed = _work(client, betrieb, other, tech, _labour(other)[0]["id"])
    passed = _ok(_check(client, betrieb, passed, passed=True), 201)
    unchecked = _order(client, db_session, betrieb)
    assert declined["jobs"][0]["answerState"] == "declined"
    assert [held["qualityCheckFailed"], ended["qualityCheckFailed"], declined["qualityCheckFailed"],
            passed["qualityCheckFailed"]] == [True, False, False, False]

    path = Path(__file__).resolve().parents[2] / "alembic/versions/aftersales/170c05a055ee_kan891_quality_check_mark_in_workshop_.py"
    spec = importlib.util.spec_from_file_location("kan891_migration", path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    db_session.execute(text("UPDATE service_order_workshop_status SET quality_check_failed = false"))
    db_session.execute(text(migration._BACKFILL))
    db_session.commit()
    for each in (held, ended, declined, passed, unchecked):
        db_session.expire_all()
        row = db_session.scalar(select(ServiceOrderWorkshopStatus).where(
            ServiceOrderWorkshopStatus.service_order_id == uuid.UUID(each["id"])))
        current = db_session.get(ServiceOrder, uuid.UUID(each["id"]))
        assert row.quality_check_failed is workshop_status.quality_check_failed(db_session, current), each["orderNumber"]
