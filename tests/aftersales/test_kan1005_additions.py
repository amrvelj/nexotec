"""KAN-1005 PR-6 (AS2-11, criteria 4 to 7): the addition to an accepted job replaces slice 1's reset —
slice 2, section 3.7; ruling 188, D3 = A; Anto's D4 = B (the line's total in CHF decides) and its
follow-up A (a line costing more is asked as a whole on the «Ergänzung»); checks 136, 142, 143 and
150; slice 1's check 6 with a real clock.

Slice 1's check 5 («a changed amount makes the job wait») is replaced by these checks: its tests
in `test_kan811_answers.py` were rewritten here, none deleted before its replacement existed.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.aftersales.models.service_clock import ServiceOrderClock
from app.aftersales.models.service_order import (
    AnswerChannel,
    AnswerResult,
    JobAnswerState,
    ServiceOrderJob,
    ServiceOrderJobAnswer,
)
from app.core.auth import AccessRole
from app.core.base import utcnow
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


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _ok(response, status: int | None = None) -> dict:
    assert response.status_code in ((status,) if status else (200, 201)), response.text
    return response.json()


def _reason(response) -> str:
    return response.json()["error"]["details"]["reason"]


def _answer(client, betrieb, order: dict, *entries: dict, channel: str = "phone"):
    return client.post(
        f"/v1/service-orders/{order['id']}/answers", json={"channel": channel, "jobs": list(entries)},
        headers=headers(betrieb, if_match=order["version"]),
    )


def _patch(client, betrieb, order: dict, position_id: str, **body):
    return client.patch(f"/v1/service-orders/{order['id']}/positions/{position_id}", json=body,
                        headers=headers(betrieb, if_match=order["version"]))


def _job(order: dict, job_id: str) -> dict:
    return next(job for job in order["jobs"] if job["id"] == job_id)


def _additions(order: dict, job_id: str) -> list[dict]:
    return [job for job in order["jobs"] if job["additionOfJobId"] == job_id]


def _accepted(client, db_session, betrieb, time: str = "1") -> tuple[dict, str, str]:
    """An order with one job of one labour line (`time` h at CHF 150.00 net), accepted at its price."""

    order = add_job(client, betrieb, new_order(client, db_session, betrieb), "Bremsen vorne")
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, time)))
    order = _ok(_answer(client, betrieb, order, {"jobId": job_id, "result": "accepted"}))
    return order, job_id, order["jobs"][0]["positions"][0]["id"]


def _accepted_total(order: dict) -> str | None:
    accepted = order["totals"]["accepted"]
    return accepted[0]["net"] if accepted else None


def _billing_stops(client, betrieb, order: dict) -> dict[str, dict]:
    billing = _ok(client.get(f"/v1/service-orders/{order['id']}/billing", headers=headers(betrieb)))
    return {stop["reason"]: stop for stop in billing["stops"]}


# --- check 136: an asked addition is its own job ---------------------------------------------------


def _copy(order: dict, job_id: str) -> dict:
    """The one line on the job's open «Ergänzung» asking a change of an accepted line."""

    (addition,) = [job for job in _additions(order, job_id) if job["answerState"] == "waiting"]
    (copy,) = addition["positions"]
    return copy


def test_check_136_a_line_costing_more_than_accepted_is_asked_as_a_whole_and_only_its_addition_waits(
    client, db_session, betrieb
):
    order, job_id, position_id = _accepted(client, db_session, betrieb)

    order = _ok(_patch(client, betrieb, order, position_id, time="3"))

    job = _job(order, job_id)
    # The accepted job stays accepted; its line stays as accepted, and so does its amount.
    assert job["answerState"] == "accepted"
    assert (job["positions"][0]["time"]["quantity"], job["positions"][0]["lineNet"]) == ("1.00", "150.00")
    # The changed line is asked as a whole on «Ergänzung 1», naming the line and what it costs more.
    (addition,) = _additions(order, job_id)
    assert (addition["additionNumber"], addition["name"], addition["answerState"]) == (1, "Bremsen vorne", "waiting")
    copy = _copy(order, job_id)
    assert (copy["time"]["quantity"], copy["lineNet"], copy["replacesPositionId"]) == ("3.00", "450.00", position_id)
    assert (copy["replacesLineGross"], copy["replacesMoreGross"]) == ("162.15", "324.30")
    assert order["waitingForAnswer"] is True
    assert _accepted_total(order) == "150.00"
    assert "service_order_billing_job_waits_for_answer" in _billing_stops(client, betrieb, order)


def test_check_136_a_yes_takes_the_change_over_into_the_line_in_place(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, time="3"))
    (addition,) = _additions(order, job_id)

    order = _ok(_answer(client, betrieb, order, {"jobId": addition["id"], "result": "accepted"}))

    line = _job(order, job_id)["positions"][0]
    assert (line["id"], line["time"]["quantity"], line["lineNet"]) == (position_id, "3.00", "450.00")
    taken = _job(order, addition["id"])
    assert (taken["answerState"], taken["positions"]) == ("accepted", [])
    # The answer keeps the line as the customer said yes to it, naming the line it replaced.
    (kept,) = taken["answers"][0]["lines"]
    assert (kept["quantity"], kept["lineNet"]) == ("3.00", "450.00")
    assert _accepted_total(order) == "450.00"
    assert order["waitingForAnswer"] is False
    history = client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)).json()["items"]
    assert {"service_order_change_asked", "service_order_change_taken"} <= {item["action"] for item in history}
    # Billing has nothing to warn about the emptied «Ergänzung».
    billing = _ok(client.get(f"/v1/service-orders/{order['id']}/billing", headers=headers(betrieb)))
    assert "service_order_billing_job_without_position" not in {w["reason"] for w in billing["warnings"]}


def test_check_136_a_no_leaves_the_accepted_line(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, time="2"))
    (addition,) = _additions(order, job_id)

    order = _ok(_answer(client, betrieb, order, {"jobId": addition["id"], "result": "declined", "note": "Nur 1 h"}))

    assert _job(order, addition["id"])["answerState"] == "declined"
    line = _job(order, job_id)["positions"][0]
    assert (line["time"]["quantity"], line["lineNet"]) == ("1.00", "150.00")
    assert _accepted_total(order) == "150.00"
    assert order["waitingForAnswer"] is False


def test_check_136_a_new_line_joins_the_open_addition_and_a_later_one_opens_the_next_number(
    client, db_session, betrieb
):
    order, job_id, _ = _accepted(client, db_session, betrieb)

    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "0.5", text="Scheiben")))
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "0.5", text="Beläge")))
    (first,) = _additions(order, job_id)
    assert [p["text"] for p in first["positions"]] == ["Scheiben", "Beläge"]
    assert [p["text"] for p in _job(order, job_id)["positions"]] == ["Arbeit"]
    # A text moves no amount: it stays on the accepted job (decision 31).
    order = _ok(add_position(client, betrieb, order, job_id, kind="text", text="Kunde wartet"))
    assert [p["text"] for p in _job(order, job_id)["positions"]] == ["Arbeit", "Kunde wartet"]

    order = _ok(_answer(client, betrieb, order, {"jobId": first["id"], "result": "accepted"}))
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "0.25", text="Bremsflüssigkeit")))

    numbers = sorted(job["additionNumber"] for job in _additions(order, job_id))
    assert numbers == [1, 2]
    second = next(job for job in _additions(order, job_id) if job["additionNumber"] == 2)
    assert (second["answerState"], [p["text"] for p in second["positions"]]) == ("waiting", ["Bremsflüssigkeit"])


def test_check_136_a_number_is_never_reused_after_its_job_was_deleted(client, db_session, betrieb):
    order, job_id, _ = _accepted(client, db_session, betrieb)
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "0.5", text="Scheiben")))
    (first,) = _additions(order, job_id)
    order = _ok(client.delete(f"/v1/service-orders/{order['id']}/jobs/{first['id']}",
                              headers=headers(betrieb, if_match=order["version"])))
    assert _additions(order, job_id) == []
    assert [job["additionNumber"] for job in order["removedJobs"]] == [1]

    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "0.5", text="Scheiben")))

    (again,) = _additions(order, job_id)
    assert again["additionNumber"] == 2


def test_check_136_a_package_onto_an_accepted_job_lands_on_its_addition(client, db_session, betrieb):
    order, job_id, _ = _accepted(client, db_session, betrieb)
    package = _ok(client.post(
        f"/v1/dealerships/{betrieb.id}/aftersales/service-packages",
        json={"name": "Bremsflüssigkeit", "positions": [
            {"kind": "labour", "text": "Bremsflüssigkeit wechseln", "labourCategoryId": str(betrieb.category_id),
             "time": "0.50"},
        ]},
        headers=headers(betrieb, manager=True),
    ))

    order = _ok(client.post(f"/v1/service-orders/{order['id']}/jobs/{job_id}/service-packages",
                            json={"servicePackageId": package["id"]},
                            headers=headers(betrieb, if_match=order["version"])))

    assert [p["text"] for p in _job(order, job_id)["positions"]] == ["Arbeit"]
    (addition,) = _additions(order, job_id)
    assert [p["text"] for p in addition["positions"]] == ["Bremsflüssigkeit wechseln"]


# --- check 142: paying less never resets ---------------------------------------------------------


def test_check_142_paying_less_never_resets_and_back_up_to_the_agreed_total_is_no_addition(
    client, db_session, betrieb
):
    order, job_id, position_id = _accepted(client, db_session, betrieb, time="2")
    order = _ok(add_position(client, betrieb, order, job_id, kind="text", text="Hinweis"))

    order = _ok(_patch(client, betrieb, order, position_id, time="1"))
    assert _job(order, job_id)["answerState"] == "accepted"
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="120.00", priceEntered="net"))
    # Back up to 2 h at 120 (CHF 240, under the agreed CHF 300): applied as typed, nothing asked.
    order = _ok(_patch(client, betrieb, order, position_id, time="2"))
    line = _job(order, job_id)["positions"][0]
    assert (line["time"]["quantity"], line["lineNet"]) == ("2.00", "240.00")
    assert _additions(order, job_id) == []
    assert order["waitingForAnswer"] is False

    # A removed line is paying less, too.
    order = _ok(client.delete(f"/v1/service-orders/{order['id']}/positions/{position_id}",
                              headers=headers(betrieb, if_match=order["version"])))
    assert _job(order, job_id)["answerState"] == "accepted"
    assert _additions(order, job_id) == []


@pytest.mark.parametrize(("accepted_time", "time", "price", "net"), [
    ("1", "2", "70.00", "140.00"),   # more hours at a lower price, CHF 150 → 140
    ("2", "1", "200.00", "200.00"),  # a higher price on fewer hours, CHF 300 → 200
])
def test_check_142_d4_the_lines_total_decides_never_quantity_or_unit_price_alone(
    client, db_session, betrieb, accepted_time, time, price, net
):
    order, job_id, position_id = _accepted(client, db_session, betrieb, time=accepted_time)

    order = _ok(_patch(client, betrieb, order, position_id, time=time, unitPrice=price, priceEntered="net"))

    line = _job(order, job_id)["positions"][0]
    assert line["lineNet"] == net
    assert _additions(order, job_id) == []
    assert order["waitingForAnswer"] is False


# --- check 143: a higher price on an accepted line --------------------------------------------------


def test_check_143_a_higher_price_is_asked_as_a_whole_and_the_line_is_billed_as_accepted_until_the_yes(
    client, db_session, betrieb
):
    order, job_id, position_id = _accepted(client, db_session, betrieb)

    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))

    line = _job(order, job_id)["positions"][0]
    assert (line["unitPrice"]["amount"], line["lineNet"]) == ("150.0000", "150.00")
    copy = _copy(order, job_id)
    assert (copy["unitPrice"]["amount"], copy["replacesMoreGross"]) == ("180.0000", "32.43")
    (addition,) = _additions(order, job_id)

    order = _ok(_answer(client, betrieb, order, {"jobId": addition["id"], "result": "accepted"}))

    line = _job(order, job_id)["positions"][0]
    assert (line["unitPrice"]["amount"], line["lineNet"], line["rateSource"]) == ("180.0000", "180.00", "typed")


def test_check_143_a_second_change_updates_the_open_copy(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    order = _ok(_patch(client, betrieb, order, position_id, time="2", unitPrice="170.00", priceEntered="net"))

    copy = _copy(order, job_id)
    assert (copy["time"]["quantity"], copy["unitPrice"]["amount"], copy["lineNet"]) == ("2.00", "170.0000", "340.00")
    assert _job(order, job_id)["positions"][0]["lineNet"] == "150.00"


def test_check_143_changed_back_the_copy_is_withdrawn_and_the_empty_addition_removed(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))

    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="140.00", priceEntered="net"))

    assert _job(order, job_id)["positions"][0]["unitPrice"]["amount"] == "140.0000"
    assert _additions(order, job_id) == []
    assert [job["additionNumber"] for job in order["removedJobs"]] == [1]
    assert order["waitingForAnswer"] is False
    history = client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)).json()["items"]
    assert "service_order_change_withdrawn" in {item["action"] for item in history}


def test_check_143_after_a_yes_the_agreed_total_is_the_taken_over_line(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    (first,) = _additions(order, job_id)
    order = _ok(_answer(client, betrieb, order, {"jobId": first["id"], "result": "accepted"}))

    # 180 is agreed now: back to 170 asks nothing; up to 190 asks from 180 (CHF 10.81 incl. VAT).
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="170.00", priceEntered="net"))
    assert [job for job in _additions(order, job_id) if job["answerState"] == "waiting"] == []
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="190.00", priceEntered="net"))
    copy = _copy(order, job_id)
    assert (copy["replacesLineGross"], copy["replacesMoreGross"]) == ("194.58", "10.81")


def test_check_143_a_change_asked_moves_the_orders_version(client, db_session, betrieb):
    """ADR-224: the order is the aggregate — the line stays as it was, but the order changed."""

    order, _job_id, position_id = _accepted(client, db_session, betrieb)
    before = order["version"]

    raised = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))

    assert raised["version"] > before
    stale = _patch(client, betrieb, order, position_id, text="Arbeit, korrigiert")
    assert stale.status_code == 409


def test_check_143_a_gross_price_is_compared_by_its_total(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)

    # CHF 162.15 incl. 8.1 % VAT is CHF 150.00 net: the same total, nothing is asked.
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="162.15", priceEntered="gross"))
    assert _additions(order, job_id) == []


def test_check_143_a_job_stopped_with_the_hours_billed_withdraws_its_open_copy_and_can_be_billed(
    client, db_session, betrieb
):
    """Decision 54: a stopped job is asked nothing more — an open copy is withdrawn, so its
    «Ergänzung» never holds «Rechnungsbereit»."""

    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    tech = uuid.UUID(create_user(client, str(betrieb.id), firstName="Marco", lastName="Mechaniker",
                                 role="technician", accessRoles=["technician"], isDealerManager=False)["id"])
    _ok(client.post(f"/v1/technician/positions/{position_id}/clock", json={},
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech)), 201)
    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    assert "service_order_billing_job_waits_for_answer" in _billing_stops(client, betrieb, order)

    order = _ok(_answer(client, betrieb, order,
                        {"jobId": job_id, "result": "declined", "note": "Kommt nicht wieder", "hoursBilled": True}))

    job = _job(order, job_id)
    assert (job["answerState"], job["stopped"]) == ("accepted", True)
    assert _additions(order, job_id) == []
    assert "service_order_billing_job_waits_for_answer" not in _billing_stops(client, betrieb, order)


def test_check_143_a_declined_job_withdraws_its_open_copy(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))

    order = _ok(_answer(client, betrieb, order, {"jobId": job_id, "result": "declined", "note": "Doch nicht"}))

    assert _additions(order, job_id) == []
    assert order["waitingForAnswer"] is False


# --- check 150: accepted before it had a price --------------------------------------------------


def test_check_150_a_job_accepted_without_a_price_takes_positions_without_a_new_answer(client, db_session, betrieb):
    order = add_job(client, betrieb, new_order(client, db_session, betrieb))
    job_id = order["jobs"][0]["id"]
    order = _ok(_answer(client, betrieb, order, {"jobId": job_id, "result": "accepted"}))

    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1")))
    position_id = _job(order, job_id)["positions"][0]["id"]
    order = _ok(_patch(client, betrieb, order, position_id, time="3", unitPrice="180.00", priceEntered="net"))

    job = _job(order, job_id)
    assert (job["answerState"], len(job["answers"])) == ("accepted", 1)
    assert (job["positions"][0]["time"]["quantity"], job["positions"][0]["unitPrice"]["amount"]) == ("3.00", "180.0000")
    assert _additions(order, job_id) == []


# --- an answer recorded before the lines were kept ----------------------------------------------


def test_a_yes_recorded_before_the_lines_were_kept_measures_from_the_line_as_it_stood(client, db_session, betrieb):
    """ADR-332: such a yes kept only its amount; its lines count as answered as they stood just
    before the change — nothing else is known of them."""

    order = add_job(client, betrieb, new_order(client, db_session, betrieb))
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1")))
    position_id = order["jobs"][0]["positions"][0]["id"]
    job = db_session.get(ServiceOrderJob, uuid.UUID(job_id))
    job.answer_state = JobAnswerState.ACCEPTED
    db_session.add(ServiceOrderJobAnswer(
        tenant_id=betrieb.id, service_order_id=uuid.UUID(order["id"]), job_id=job.id, result=AnswerResult.ACCEPTED,
        channel=AnswerChannel.DESK, amount_net=Decimal("150.00"), amount_gross=Decimal("162.15"),
        recorded_at=utcnow() - dt.timedelta(days=1), recorded_by=betrieb.user_id,
    ))
    db_session.commit()
    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))

    order = _ok(_patch(client, betrieb, order, position_id, time="1.5"))

    assert _job(order, job_id)["positions"][0]["time"]["quantity"] == "1.00"
    copy = _copy(order, job_id)
    assert (copy["time"]["quantity"], copy["replacesPositionId"]) == ("1.50", position_id)


# --- check 6 of slice 1 with a real clock -----------------------------------------------------------


def test_check_6_with_a_real_clock_the_change_asks_first_and_the_work_goes_on_while_the_addition_waits(
    client, db_session, betrieb
):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    tech = uuid.UUID(create_user(client, str(betrieb.id), firstName="Marco", lastName="Mechaniker",
                                 role="technician", accessRoles=["technician"], isDealerManager=False)["id"])
    _ok(client.post(f"/v1/technician/positions/{position_id}/clock", json={},
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech)), 201)
    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))

    asked = _patch(client, betrieb, order, position_id, time="2")
    assert (asked.status_code, _reason(asked)) == (409, "service_order_job_clocked_confirm")
    assert asked.json()["error"]["details"]["people"] == [{"userId": str(tech), "label": "Marco Mechaniker"}]

    order = _ok(_patch(client, betrieb, order, position_id, time="2", confirmWhileClocked=True))

    job = _job(order, job_id)
    assert (job["answerState"], job["workWithoutAnswer"], order["workWithoutAnswer"]) == ("accepted", False, False)
    (addition,) = _additions(order, job_id)
    assert addition["answerState"] == "waiting"
    db_session.expire_all()
    running = db_session.scalars(select(ServiceOrderClock).where(ServiceOrderClock.stopped_at.is_(None))).all()
    assert [clock.position_id for clock in running] == [uuid.UUID(position_id)]

    # A yes takes the change over into the line in place: the running clock stays on it.
    order = _ok(_answer(client, betrieb, order, {"jobId": addition["id"], "result": "accepted"}))
    assert _job(order, job_id)["positions"][0]["time"]["quantity"] == "2.00"
    db_session.expire_all()
    running = db_session.scalars(select(ServiceOrderClock).where(ServiceOrderClock.stopped_at.is_(None))).all()
    assert [clock.position_id for clock in running] == [uuid.UUID(position_id)]

    # «Arbeit ohne Antwort» keeps its rule, with the real clock: a job that waits (slice 1's reset
    # left such jobs in older orders) while somebody is clocked on it.
    waits_again(db_session, job_id)
    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    assert (_job(order, job_id)["workWithoutAnswer"], order["workWithoutAnswer"]) == (True, True)


# --- the review's paths (KAN-1005 PR-6, D4 follow-up A) ---------------------------------------------


def test_check_143_a_text_or_check_edit_of_the_line_keeps_the_open_copy_and_carries_over(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))

    order = _ok(_patch(client, betrieb, order, position_id, text="Bremsen vorne, korrigiert", checkNeeded=True))

    line = _job(order, job_id)["positions"][0]
    assert (line["text"], line["checkNeeded"], line["unitPrice"]["amount"]) == ("Bremsen vorne, korrigiert", True, "150.0000")
    copy = _copy(order, job_id)
    assert (copy["text"], copy["checkNeeded"], copy["unitPrice"]["amount"]) == ("Bremsen vorne, korrigiert", True, "180.0000")


def test_check_143_an_addition_taken_over_cannot_be_declined_afterwards(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    (addition,) = _additions(order, job_id)
    order = _ok(_answer(client, betrieb, order, {"jobId": addition["id"], "result": "accepted"}))

    refused = _answer(client, betrieb, order, {"jobId": addition["id"], "result": "declined", "note": "Doch nicht"})

    assert (refused.status_code, _reason(refused)) == (409, "service_order_addition_taken_over")
    assert _job(_ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb))), job_id)[
        "positions"][0]["unitPrice"]["amount"] == "180.0000"


def test_check_143_a_yes_in_the_same_answer_as_its_jobs_stop_changes_no_line_of_the_stopped_job(
    client, db_session, betrieb
):
    """Decision 54: a stopped job is never changed — also when the yes to its «Ergänzung» comes in the
    very answer that stops it."""

    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    tech = uuid.UUID(create_user(client, str(betrieb.id), firstName="Marco", lastName="Mechaniker",
                                 role="technician", accessRoles=["technician"], isDealerManager=False)["id"])
    _ok(client.post(f"/v1/technician/positions/{position_id}/clock", json={},
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech)), 201)
    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net",
                       confirmWhileClocked=True))
    (addition,) = _additions(order, job_id)

    order = _ok(_answer(client, betrieb, order,
                        {"jobId": job_id, "result": "declined", "note": "Abbruch", "hoursBilled": True},
                        {"jobId": addition["id"], "result": "accepted"}))

    line = _job(order, job_id)["positions"][0]
    assert (_job(order, job_id)["stopped"], line["unitPrice"]["amount"]) == (True, "150.0000")
    assert [p for job in _additions(order, job_id) for p in job["positions"]] == []


def test_check_143_a_yes_reopens_a_chosen_time_to_bill_on_the_line(client, db_session, betrieb):
    """Decision 81's rule for a correction holds for a take-over too: the agreed time changed."""

    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    tech = uuid.UUID(create_user(client, str(betrieb.id), firstName="Marco", lastName="Mechaniker",
                                 role="technician", accessRoles=["technician"], isDealerManager=False)["id"])
    started = _ok(client.post(f"/v1/technician/positions/{position_id}/clock", json={},
                              headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech)), 201)
    _ok(client.post(f"/v1/technician/clocks/{started['clock']['id']}/stop", json={},
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech)))
    billing = _ok(client.get(f"/v1/service-orders/{order['id']}/billing", headers=headers(betrieb)))
    _ok(client.put(f"/v1/service-orders/{order['id']}/positions/{position_id}/time-to-bill",
                   json={"choice": "offered"}, headers=headers(betrieb, if_match=billing["version"])))
    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    assert _job(order, job_id)["positions"][0]["timeToBillMinutes"] is not None
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    (addition,) = _additions(order, job_id)

    order = _ok(_answer(client, betrieb, order, {"jobId": addition["id"], "result": "accepted"}))

    line = _job(order, job_id)["positions"][0]
    assert (line["unitPrice"]["amount"], line["timeToBillMinutes"]) == ("180.0000", None)


def test_check_143_the_addition_is_asked_and_counted_open_for_what_it_costs_more(client, db_session, betrieb):
    """Anto's D4 follow-up A: «+CHF x more than accepted» — in the answer and in «Noch offen»."""

    order, job_id, position_id = _accepted(client, db_session, betrieb)

    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))

    (addition,) = _additions(order, job_id)
    assert addition["additionMore"] == {"net": "30.00", "gross": "32.43"}
    assert order["totals"]["open"][0]["net"] == "30.00"
    assert _accepted_total(order) == "150.00"


def test_check_143_an_addition_with_lines_of_its_own_can_still_be_stopped_after_its_take_over(
    client, db_session, betrieb
):
    """Ruling 48: the customer can always stop work. The take-over stays with its job's line; the stop
    acts on the line the «Ergänzung» still holds."""

    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "0.5")))
    (addition,) = _additions(order, job_id)
    assert len(addition["positions"]) == 2
    order = _ok(_answer(client, betrieb, order, {"jobId": addition["id"], "result": "accepted"}))
    (own_line,) = _job(order, addition["id"])["positions"]
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    tech = uuid.UUID(create_user(client, str(betrieb.id), firstName="Marco", lastName="Mechaniker",
                                 role="technician", accessRoles=["technician"], isDealerManager=False)["id"])
    _ok(client.post(f"/v1/technician/positions/{own_line['id']}/clock", json={},
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech)), 201)
    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))

    order = _ok(_answer(client, betrieb, order,
                        {"jobId": addition["id"], "result": "declined", "note": "Abbruch", "hoursBilled": True}))

    assert _job(order, addition["id"])["stopped"] is True
    assert _job(order, job_id)["positions"][0]["unitPrice"]["amount"] == "180.0000"
    db_session.expire_all()
    assert db_session.scalars(select(ServiceOrderClock).where(ServiceOrderClock.stopped_at.is_(None))).all() == []


def test_check_143_a_copy_edited_on_its_addition_to_no_more_than_its_line_is_refused(client, db_session, betrieb):
    """It would ask «+CHF 0» or less: the accepted line itself is changed back instead."""

    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    copy = _copy(order, job_id)

    refused = _patch(client, betrieb, order, copy["id"], unitPrice="140.00", priceEntered="net")
    assert (refused.status_code, _reason(refused)) == (409, "service_order_addition_not_more")

    order = _ok(_patch(client, betrieb, order, copy["id"], unitPrice="190.00", priceEntered="net"))
    assert _copy(order, job_id)["unitPrice"]["amount"] == "190.0000"
    (addition,) = _additions(order, job_id)
    assert addition["additionMore"]["net"] == "40.00"
    assert order["totals"]["open"][0]["net"] == "40.00"


def test_check_143_lowered_then_raised_the_change_is_measured_against_what_was_agreed(client, db_session, betrieb):
    """D4: the agreed total decides, never the line's last figure. Accepted at CHF 150, lowered to 120
    (applied), raised to 160: asked for CHF 10 more than accepted; «Noch offen» adds what the yes
    changes on the order (CHF 40). The copy taken down to 140 would ask nothing: refused."""

    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="120.00", priceEntered="net"))
    assert _additions(order, job_id) == []

    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="160.00", priceEntered="net"))

    assert _job(order, job_id)["positions"][0]["unitPrice"]["amount"] == "120.0000"
    copy = _copy(order, job_id)
    assert (copy["replacesLineGross"], copy["replacesMoreGross"]) == ("162.15", "10.81")
    (addition,) = _additions(order, job_id)
    assert addition["additionMore"] == {"net": "10.00", "gross": "10.81"}
    assert order["totals"]["open"][0]["net"] == "40.00"

    refused = _patch(client, betrieb, order, copy["id"], unitPrice="140.00", priceEntered="net")
    assert (refused.status_code, _reason(refused)) == (409, "service_order_addition_not_more")


def test_check_143_what_an_addition_costs_more_comes_from_the_one_money_calculation(client, db_session, betrieb):
    """Net summed, VAT once on the sum (aftersales.md, KAN-807) — never the lines' rounded figures
    added up: CHF 160.05 for the agreed 150.00, and two new lines of CHF 10.05, cost CHF 30.15 net
    more, CHF 32.59 with VAT (the lines' own figures would add up to 32.58)."""

    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="160.05", priceEntered="net"))
    for _ in range(2):
        order = _ok(add_position(client, betrieb, order, job_id,
                                 **labour_by_time(betrieb, "1", unitPrice="10.05", priceEntered="net")))

    (addition,) = _additions(order, job_id)
    assert len(addition["positions"]) == 3
    assert addition["additionMore"] == {"net": "30.15", "gross": "32.59"}


def test_check_143_noch_offen_is_what_the_yes_changes_with_a_time_to_bill_chosen_on_the_line(
    client, db_session, betrieb
):
    """The line counts 30 minutes billed (CHF 75); the yes reopens that time and the line becomes the
    copy's 1 h at CHF 180: «Noch offen» is CHF 105 — while the customer is asked CHF 30 more than accepted."""

    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    tech = uuid.UUID(create_user(client, str(betrieb.id), firstName="Marco", lastName="Mechaniker",
                                 role="technician", accessRoles=["technician"], isDealerManager=False)["id"])
    started = _ok(client.post(f"/v1/technician/positions/{position_id}/clock", json={},
                              headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech)), 201)
    _ok(client.post(f"/v1/technician/clocks/{started['clock']['id']}/stop", json={},
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech)))
    billing = _ok(client.get(f"/v1/service-orders/{order['id']}/billing", headers=headers(betrieb)))
    _ok(client.put(f"/v1/service-orders/{order['id']}/positions/{position_id}/time-to-bill",
                   json={"choice": "typed", "minutes": "30"}, headers=headers(betrieb, if_match=billing["version"])))
    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    assert _accepted_total(order) == "75.00"

    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))

    (addition,) = _additions(order, job_id)
    assert addition["additionMore"]["net"] == "30.00"
    assert order["totals"]["open"][0]["net"] == "105.00"
    order = _ok(_answer(client, betrieb, order, {"jobId": addition["id"], "result": "accepted"}))
    assert (_accepted_total(order), order["totals"]["open"]) == ("180.00", [])
