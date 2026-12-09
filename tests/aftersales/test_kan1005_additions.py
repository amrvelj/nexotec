"""KAN-1005 PR-6 (AS2-11, criteria 4 to 7): the addition to an accepted job and the «Preisänderung»
replace slice 1's reset — slice 2, section 3.7; ruling 188, D3 = A; ruling 101, decision 167;
checks 136, 142, 143 and 150; slice 1's check 6 with a real clock.

Slice 1's check 5 («a changed amount makes the job wait») is replaced by these checks: its tests
in `test_kan811_answers.py` were rewritten here, none deleted before its replacement existed.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.aftersales.models.price_change import ServiceOrderPriceChange, ServiceOrderPriceChangeAnswer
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
from tests.append_only_support import assert_delete_refused, assert_update_refused
from tests.identity_support import create_user
from tests.postgres_only import POSTGRES_SQL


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


def test_check_136_more_quantity_on_an_accepted_line_goes_to_its_own_job_and_only_that_waits(
    client, db_session, betrieb
):
    order, job_id, position_id = _accepted(client, db_session, betrieb)

    order = _ok(_patch(client, betrieb, order, position_id, time="3"))

    job = _job(order, job_id)
    # The accepted job stays accepted; its line keeps the answered quantity, and its amount the yes.
    assert job["answerState"] == "accepted"
    assert job["positions"][0]["time"]["quantity"] == "1.00"
    assert job["amount"] == {"net": "150.00", "gross": "162.15"}
    # The extra quantity is its own line on «Ergänzung 1», at the price now typed, and only that waits.
    (addition,) = _additions(order, job_id)
    assert (addition["additionNumber"], addition["name"], addition["answerState"]) == (1, "Bremsen vorne", "waiting")
    (extra,) = addition["positions"]
    assert (extra["text"], extra["time"]["quantity"], extra["lineNet"]) == ("Arbeit", "2.00", "300.00")
    assert order["waitingForAnswer"] is True
    assert _accepted_total(order) == "150.00"

    # Yes: billed as its own accepted job, beside the first.
    order = _ok(_answer(client, betrieb, order, {"jobId": addition["id"], "result": "accepted"}))
    assert _job(order, addition["id"])["answerState"] == "accepted"
    assert _accepted_total(order) == "450.00"


def test_check_136_a_no_to_the_addition_bills_only_the_answered_quantity(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, time="2"))
    (addition,) = _additions(order, job_id)

    order = _ok(_answer(client, betrieb, order, {"jobId": addition["id"], "result": "declined", "note": "Nur 1 h"}))

    assert _job(order, addition["id"])["answerState"] == "declined"
    assert _job(order, job_id)["answerState"] == "accepted"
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


def test_check_142_paying_less_never_resets_and_down_then_up_to_the_answered_figure_is_no_addition(
    client, db_session, betrieb
):
    order, job_id, position_id = _accepted(client, db_session, betrieb, time="2")
    order = _ok(add_position(client, betrieb, order, job_id, kind="text", text="Hinweis"))

    order = _ok(_patch(client, betrieb, order, position_id, time="1"))
    assert _job(order, job_id)["answerState"] == "accepted"
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="120.00", priceEntered="net"))
    assert _job(order, job_id)["positions"][0]["unitPrice"]["amount"] == "120.0000"
    # Back up to the answered 2 h (the measure is the answer, not the last figure): no addition.
    order = _ok(_patch(client, betrieb, order, position_id, time="2"))
    job = _job(order, job_id)
    assert (job["answerState"], job["positions"][0]["time"]["quantity"]) == ("accepted", "2.00")
    assert _additions(order, job_id) == []
    assert order["waitingForAnswer"] is False

    # A removed line is paying less, too.
    order = _ok(client.delete(f"/v1/service-orders/{order['id']}/positions/{position_id}",
                              headers=headers(betrieb, if_match=order["version"])))
    assert _job(order, job_id)["answerState"] == "accepted"
    assert _additions(order, job_id) == []


def test_check_142_above_the_answered_figure_only_the_part_above_is_asked(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb, time="2")
    order = _ok(_patch(client, betrieb, order, position_id, time="1"))

    order = _ok(_patch(client, betrieb, order, position_id, time="2.5"))

    assert _job(order, job_id)["positions"][0]["time"]["quantity"] == "2.00"
    (addition,) = _additions(order, job_id)
    assert addition["positions"][0]["time"]["quantity"] == "0.50"


# --- check 143: a higher price on an accepted line --------------------------------------------------


def test_check_143_a_higher_price_is_its_own_item_and_the_line_is_billed_at_the_old_price_until_the_yes(
    client, db_session, betrieb
):
    order, job_id, position_id = _accepted(client, db_session, betrieb)

    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))

    job = _job(order, job_id)
    line = job["positions"][0]
    assert job["answerState"] == "accepted"
    assert (line["unitPrice"]["amount"], line["lineNet"]) == ("150.0000", "150.00")
    (change,) = line["priceChanges"]
    assert change["state"] == "open"
    assert (change["oldNet"], change["newNet"], change["diffNet"]) == ("150.0000", "180.0000", "30.0000")
    assert change["text"] == "Arbeit"
    assert change["raisedByLabel"] == "Sandra Kundendienst"
    assert _additions(order, job_id) == []
    # An open price change stops «Rechnungsbereit», naming the line.
    stops = _billing_stops(client, betrieb, order)
    assert stops["service_order_billing_price_change_open"]["positionIds"] == [position_id]

    order = _ok(client.post(
        f"/v1/service-orders/{order['id']}/price-changes/{change['id']}/answer",
        json={"result": "accepted", "channel": "phone"}, headers=headers(betrieb, if_match=order["version"]),
    ), 201)

    line = _job(order, job_id)["positions"][0]
    assert (line["unitPrice"]["amount"], line["lineNet"], line["rateSource"]) == ("180.0000", "180.00", "typed")
    (change,) = line["priceChanges"]
    assert (change["state"], change["channel"], change["answeredByLabel"]) == ("accepted", "phone", "Sandra Kundendienst")
    assert "service_order_billing_price_change_open" not in _billing_stops(client, betrieb, order)
    history = client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)).json()["items"]
    assert {"service_order_price_raised", "service_order_price_answered"} <= {item["action"] for item in history}


def test_check_143_after_a_no_the_old_price_stays_and_the_difference_is_kept(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    change_id = _job(order, job_id)["positions"][0]["priceChanges"][0]["id"]
    url = f"/v1/service-orders/{order['id']}/price-changes/{change_id}/answer"

    no_note = client.post(url, json={"result": "declined", "channel": "desk"},
                          headers=headers(betrieb, if_match=order["version"]))
    assert (no_note.status_code, _reason(no_note)) == (422, "service_order_price_change_note_required")
    order = _ok(client.post(url, json={"result": "declined", "channel": "desk", "note": "Zu teuer"},
                            headers=headers(betrieb, if_match=order["version"])), 201)

    line = _job(order, job_id)["positions"][0]
    assert line["unitPrice"]["amount"] == "150.0000"
    (change,) = line["priceChanges"]
    assert (change["state"], change["note"], change["diffNet"]) == ("declined", "Zu teuer", "30.0000")
    assert _accepted_total(order) == "150.00"
    again = client.post(url, json={"result": "accepted", "channel": "desk"},
                        headers=headers(betrieb, if_match=order["version"]))
    assert (again.status_code, _reason(again)) == (409, "service_order_price_change_already_answered")


def test_check_143_a_price_changed_again_before_the_answer_withdraws_the_open_item(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="170.00", priceEntered="net"))

    first, second = _job(order, job_id)["positions"][0]["priceChanges"]
    assert (first["state"], second["state"], second["newNet"]) == ("withdrawn", "open", "170.0000")

    # Back to a lower price: applied as typed, and nothing is asked any more.
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="140.00", priceEntered="net"))
    line = _job(order, job_id)["positions"][0]
    assert line["unitPrice"]["amount"] == "140.0000"
    assert [c["state"] for c in line["priceChanges"]] == ["withdrawn", "withdrawn"]
    assert "service_order_billing_price_change_open" not in _billing_stops(client, betrieb, order)


def test_check_143_the_price_is_measured_against_the_agreed_one_never_the_last_figure(client, db_session, betrieb):
    """The price analogue of check 142: down and back up to the accepted price asks nothing; a
    raise after a lowering asks from the accepted price, and the line goes back to it until the yes."""

    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="120.00", priceEntered="net"))
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="150.00", priceEntered="net"))
    line = _job(order, job_id)["positions"][0]
    assert (line["unitPrice"]["amount"], line["priceChanges"]) == ("150.0000", [])

    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="120.00", priceEntered="net"))
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    line = _job(order, job_id)["positions"][0]
    assert line["unitPrice"]["amount"] == "150.0000"
    (change,) = line["priceChanges"]
    assert (change["oldNet"], change["newNet"], change["diffNet"]) == ("150.0000", "180.0000", "30.0000")

    # Accepted: the agreed price is now 180, and a later raise is measured from it.
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/price-changes/{change['id']}/answer",
                            json={"result": "accepted", "channel": "desk"},
                            headers=headers(betrieb, if_match=order["version"])))
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="190.00", priceEntered="net"))
    latest = _job(order, job_id)["positions"][0]["priceChanges"][-1]
    assert (latest["state"], latest["oldNet"], latest["diffNet"]) == ("open", "180.0000", "10.0000")


def test_check_143_a_raise_that_leaves_the_line_as_it_was_moves_the_orders_version(client, db_session, betrieb):
    """ADR-224: the order is the aggregate — a new item and a new stop are a change of it, so a
    write still holding the version read before is refused."""

    order, _job_id, position_id = _accepted(client, db_session, betrieb)
    before = order["version"]

    raised = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))

    assert raised["version"] > before
    stale = _patch(client, betrieb, order, position_id, text="Arbeit, korrigiert")
    assert stale.status_code == 409
    history = client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)).json()["items"]
    assert "service_order_position_changed" in {item["action"] for item in history}


def test_check_143_typing_the_agreed_price_again_takes_back_a_raise_typed_by_mistake(client, db_session, betrieb):
    """The advisor typed 180 by mistake: typing the agreed 150 again withdraws the open item (the
    line did not move, the order did), and «Rechnungsbereit» is no longer held by it. The accepted
    price was typed, so the retyped one is the very same price, source and all."""

    order = add_job(client, betrieb, new_order(client, db_session, betrieb), "Bremsen vorne")
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id,
                             **labour_by_time(betrieb, "1", unitPrice="150.00", priceEntered="net")))
    position_id = order["jobs"][0]["positions"][0]["id"]
    order = _ok(_answer(client, betrieb, order, {"jobId": job_id, "result": "accepted"}))
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    raised_version = order["version"]

    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="150.00", priceEntered="net"))

    line = _job(order, job_id)["positions"][0]
    assert (line["unitPrice"]["amount"], [c["state"] for c in line["priceChanges"]]) == ("150.0000", ["withdrawn"])
    assert order["version"] > raised_version
    assert "service_order_billing_price_change_open" not in _billing_stops(client, betrieb, order)


def test_check_143_the_raised_price_typed_again_keeps_the_open_item_as_it_is(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))

    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))

    line = _job(order, job_id)["positions"][0]
    assert (line["unitPrice"]["amount"], [c["state"] for c in line["priceChanges"]]) == ("150.0000", ["open"])


def test_check_143_the_raised_price_typed_again_with_more_quantity_asks_the_extra_at_that_price(
    client, db_session, betrieb
):
    """Quantity and price raised together become both, also while the raise is already open: the
    extra hour is asked at the price typed, the open item stays on the answered hour."""

    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))

    order = _ok(_patch(client, betrieb, order, position_id, time="2", unitPrice="180.00", priceEntered="net"))

    line = _job(order, job_id)["positions"][0]
    assert (line["time"]["quantity"], line["unitPrice"]["amount"]) == ("1.00", "150.0000")
    assert [c["state"] for c in line["priceChanges"]] == ["open"]
    (addition,) = _additions(order, job_id)
    (extra,) = addition["positions"]
    assert (extra["time"]["quantity"], extra["unitPrice"]["amount"]) == ("1.00", "180.0000")


def test_check_143_a_gross_price_is_compared_by_its_net_figure(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)

    # CHF 162.15 incl. 8.1 % VAT is CHF 150.00 net: the same price, nothing is asked.
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="162.15", priceEntered="gross"))
    assert _job(order, job_id)["positions"][0]["priceChanges"] == []
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="200.00", priceEntered="gross"))
    (change,) = _job(order, job_id)["positions"][0]["priceChanges"]
    assert (change["oldGross"], change["newGross"]) == ("162.1500", "200.0000")


def test_quantity_and_price_raised_together_become_both(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)

    order = _ok(_patch(client, betrieb, order, position_id, time="2", unitPrice="180.00", priceEntered="net"))

    line = _job(order, job_id)["positions"][0]
    assert (line["time"]["quantity"], line["unitPrice"]["amount"]) == ("1.00", "150.0000")
    assert [c["state"] for c in line["priceChanges"]] == ["open"]
    (addition,) = _additions(order, job_id)
    (extra,) = addition["positions"]
    assert (extra["time"]["quantity"], extra["unitPrice"]["amount"]) == ("1.00", "180.0000")


def test_a_price_change_is_another_betriebs_404_and_needs_if_match(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    change_id = _job(order, job_id)["positions"][0]["priceChanges"][0]["id"]
    url = f"/v1/service-orders/{order['id']}/price-changes/{change_id}/answer"

    other = make_betrieb(client, db_session)
    assert client.post(url, json={"result": "accepted", "channel": "desk"},
                       headers=headers(other, if_match=order["version"])).status_code == 404
    unknown = f"/v1/service-orders/{order['id']}/price-changes/{uuid.uuid4()}/answer"
    assert client.post(unknown, json={"result": "accepted", "channel": "desk"},
                       headers=headers(betrieb, if_match=order["version"])).status_code == 404
    assert client.post(url, json={"result": "accepted", "channel": "desk"}, headers=headers(betrieb)).status_code == 400
    technician = client.post(url, json={"result": "accepted", "channel": "desk"},
                             headers=headers(betrieb, AccessRole.TECHNICIAN, if_match=order["version"]))
    assert technician.status_code == 403


@POSTGRES_SQL
def test_a_price_change_and_its_answer_cannot_be_changed_directly_in_the_database(
    client, db_session, betrieb, engine
):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    change_id = uuid.UUID(_job(order, job_id)["positions"][0]["priceChanges"][0]["id"])
    _ok(client.post(f"/v1/service-orders/{order['id']}/price-changes/{change_id}/answer",
                    json={"result": "accepted", "channel": "desk"}, headers=headers(betrieb, if_match=order["version"])))
    answer_id = db_session.scalar(
        select(ServiceOrderPriceChangeAnswer.id).where(ServiceOrderPriceChangeAnswer.price_change_id == change_id)
    )

    assert_update_refused(engine, ServiceOrderPriceChange.__tablename__, change_id, "diff_net", Decimal(1))
    assert_delete_refused(engine, ServiceOrderPriceChange.__tablename__, change_id)
    assert_update_refused(engine, ServiceOrderPriceChangeAnswer.__tablename__, answer_id, "result", "declined")
    assert_delete_refused(engine, ServiceOrderPriceChangeAnswer.__tablename__, answer_id)


def test_check_143_a_job_stopped_with_the_hours_billed_withdraws_its_open_price_change_and_can_be_billed(
    client, db_session, betrieb
):
    """Decision 54: a stopped job is asked nothing more — its open «Preisänderung» is withdrawn, so it
    never holds «Rechnungsbereit»."""

    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    tech = uuid.UUID(create_user(client, str(betrieb.id), firstName="Marco", lastName="Mechaniker",
                                 role="technician", accessRoles=["technician"], isDealerManager=False)["id"])
    _ok(client.post(f"/v1/technician/positions/{position_id}/clock", json={},
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech)), 201)
    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    assert "service_order_billing_price_change_open" in _billing_stops(client, betrieb, order)

    order = _ok(_answer(client, betrieb, order,
                        {"jobId": job_id, "result": "declined", "note": "Kommt nicht wieder", "hoursBilled": True}))

    job = _job(order, job_id)
    assert (job["answerState"], job["stopped"]) == ("accepted", True)
    assert [c["state"] for c in job["positions"][0]["priceChanges"]] == ["withdrawn"]
    assert "service_order_billing_price_change_open" not in _billing_stops(client, betrieb, order)


def test_check_143_a_declined_job_withdraws_its_open_price_change_and_a_yes_is_refused(client, db_session, betrieb):
    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))
    change_id = _job(order, job_id)["positions"][0]["priceChanges"][0]["id"]

    order = _ok(_answer(client, betrieb, order, {"jobId": job_id, "result": "declined", "note": "Doch nicht"}))

    assert [c["state"] for c in _job(order, job_id)["positions"][0]["priceChanges"]] == ["withdrawn"]
    refused = client.post(f"/v1/service-orders/{order['id']}/price-changes/{change_id}/answer",
                          json={"result": "accepted", "channel": "desk"}, headers=headers(betrieb, if_match=order["version"]))
    assert (refused.status_code, _reason(refused)) == (409, "service_order_price_change_already_answered")


def test_check_143_the_agreed_price_put_back_is_priced_now_by_whoever_raised_it(client, db_session, betrieb):
    """Section 3.2: the line says who entered its price and when — the agreed price put back after a
    lowering is a new pricing, by the user who raised it (not the one who lowered it)."""

    order, job_id, position_id = _accepted(client, db_session, betrieb)
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="120.00", priceEntered="net"))
    lowered_at = _job(order, job_id)["positions"][0]["pricedAt"]
    colleague = uuid.UUID(create_user(client, str(betrieb.id), firstName="Lea", lastName="Leiterin",
                                      role="service_advisor", accessRoles=["aftersales"], isDealerManager=False)["id"])

    raised = client.patch(f"/v1/service-orders/{order['id']}/positions/{position_id}",
                          json={"unitPrice": "180.00", "priceEntered": "net"},
                          headers=headers(betrieb, user_id=colleague, if_match=order["version"]))
    order = _ok(raised)

    line = _job(order, job_id)["positions"][0]
    assert (line["unitPrice"]["amount"], line["rateSource"], line["pricedByLabel"]) == ("150.0000", "typed", "Lea Leiterin")
    assert line["pricedAt"] > lowered_at


def test_check_143_the_agreed_price_put_back_keeps_the_source_of_the_price_change_that_set_it(
    client, db_session, betrieb
):
    """Check 11: a price says where it came from. Accepted at a typed CHF 100, the line takes the
    category rate (CHF 150) as a «Preisänderung» the customer accepts; lowered and raised again, the
    agreed CHF 150 goes back with that source and rate row, never as «typed»."""

    order = add_job(client, betrieb, new_order(client, db_session, betrieb), "Bremsen vorne")
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id,
                             **labour_by_time(betrieb, "1", unitPrice="100.00", priceEntered="net")))
    position_id = order["jobs"][0]["positions"][0]["id"]
    order = _ok(_answer(client, betrieb, order, {"jobId": job_id, "result": "accepted"}))
    # «unitPrice: null» takes the rate which applies here: a raise from 100 to the category's 150.
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice=None))
    (change,) = _job(order, job_id)["positions"][0]["priceChanges"]
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/price-changes/{change['id']}/answer",
                            json={"result": "accepted", "channel": "desk"},
                            headers=headers(betrieb, if_match=order["version"])))
    accepted = _job(order, job_id)["positions"][0]
    assert (accepted["unitPrice"]["amount"], accepted["rateSource"]) == ("150.0000", "category_rate")

    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="120.00", priceEntered="net"))
    order = _ok(_patch(client, betrieb, order, position_id, unitPrice="180.00", priceEntered="net"))

    line = _job(order, job_id)["positions"][0]
    assert (line["unitPrice"]["amount"], line["rateSource"], line["labourRateId"]) == (
        "150.0000", "category_rate", accepted["labourRateId"],
    )
    assert line["priceChanges"][-1]["oldNet"] == "150.0000"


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
    assert job["positions"][0]["priceChanges"] == []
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
    (addition,) = _additions(order, job_id)
    assert addition["positions"][0]["time"]["quantity"] == "0.50"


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

    # «Arbeit ohne Antwort» keeps its rule, with the real clock: a job that waits (slice 1's reset
    # left such jobs in older orders) while somebody is clocked on it.
    waits_again(db_session, job_id)
    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    assert (_job(order, job_id)["workWithoutAnswer"], order["workWithoutAnswer"]) == (True, True)
