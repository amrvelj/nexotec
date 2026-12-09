"""KAN-816 (AS1-13): «Rechnungsbereit» — section 3.7, table 3.3, D11; checks 14, 35, 36, 37,
38 (the terms part), 43; rulings 179, 185, 186; decisions 72, 74, 81.

One review returns every stop and every warning; the POST refuses with every open stop named.
The time to bill is chosen per labour position by time and locks its time until reopened; a
clock corrected on it reopens it. The package is stored once, with the payment terms, and the
order is frozen; the fact carries the package. The eighth stop, «the VIN is missing», comes
with KAN-862 (ruling 185): no order exists without its car's VIN until then."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.aftersales import reconciliation
from app.aftersales.models.service_billing import ServiceOrderBillingPackage, ServiceOrderTimeToBill
from app.aftersales.models.service_clock import ServiceOrderClock
from app.aftersales.models.service_order import ServiceOrder, ServiceOrderJob
from app.aftersales.models.service_stay import ServiceOrderWorkshopStatus, ServiceStay, WorkshopStatus
from app.aftersales.services.billing_settings import BILLING_STEP_KEY
from app.contact.models.contact import Contact, PaymentTerms
from app.core.auth import AccessRole
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import ReferenceCheck, find_orphans
from tests.aftersales.service_order_support import (
    add_job,
    add_position,
    create_order,
    headers,
    labour_by_time,
    make_betrieb,
    make_contact,
    make_vehicle,
    new_order,
    set_setting,
)
from tests.identity_support import create_user


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


@pytest.fixture()
def tech(client, betrieb) -> uuid.UUID:
    user = create_user(client, str(betrieb.id), firstName="Marco", lastName="Mechaniker", role="technician",
                       accessRoles=["technician"], isDealerManager=False)
    return uuid.UUID(user["id"])


def _ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _reason(response) -> str:
    return response.json()["error"]["details"]["reason"]


def _tech(betrieb, user_id: uuid.UUID, if_match: int | None = None) -> dict[str, str]:
    return headers(betrieb, AccessRole.TECHNICIAN, user_id=user_id, if_match=if_match)


def _order_read(client, betrieb, order_id: str) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order_id}", headers=headers(betrieb)))


def _billing(client, betrieb, order_id: str) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order_id}/billing", headers=headers(betrieb)))


def _labour(order: dict, job: int = 0) -> list[dict]:
    return [p for p in order["jobs"][job]["positions"] if p["kind"] == "labour_time"]


def _accept(client, betrieb, order: dict, *job_ids: str) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                           json={"channel": "desk", "jobs": [{"jobId": j, "result": "accepted"} for j in job_ids]},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _arrive(client, betrieb, order: dict) -> dict:
    return _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                           headers=headers(betrieb, if_match=order["version"])), 201)


def _clock(client, betrieb, tech, position_id: str) -> None:
    _ok(client.post(f"/v1/technician/positions/{position_id}/clock", json={}, headers=_tech(betrieb, tech)), 201)


def _done(client, betrieb, tech, order_id: str, position_id: str) -> dict:
    version = _order_read(client, betrieb, order_id)["version"]
    _ok(client.post(f"/v1/technician/positions/{position_id}/done", json={},
                    headers=_tech(betrieb, tech, if_match=version)))
    return _order_read(client, betrieb, order_id)


def _set_clocks(db, position_id: str, *spans: tuple[dt.datetime, dt.datetime]) -> None:
    """The position's clocks, oldest first, given the spans (the API ran them for a moment)."""

    db.expire_all()
    clocks = list(db.scalars(select(ServiceOrderClock).where(ServiceOrderClock.position_id == uuid.UUID(position_id))
                             .order_by(ServiceOrderClock.started_at)))
    assert len(clocks) == len(spans)
    for clock, (start, stop) in zip(clocks, spans, strict=True):
        clock.started_at, clock.stopped_at = start, stop
    db.commit()


T0 = dt.datetime(2026, 11, 30, 8, 0, tzinfo=dt.UTC)


def _worked(client, db_session, betrieb, tech, *, minutes: int = 37, check_needed: bool = False,
            hours: str = "1.5") -> dict:
    """An accepted order, its car here: one job of one labour position by time (`hours` offered,
    CHF 150 net per hour, 8.1 % VAT) and a text; Marco clocked `minutes` on it and reported it
    done."""

    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order)
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id,
                             **labour_by_time(betrieb, hours, text="Bremsen", checkNeeded=check_needed)), 201)
    order = _ok(add_position(client, betrieb, order, job_id, kind="text", text="Hinweis"), 201)
    order = _arrive(client, betrieb, _accept(client, betrieb, order, job_id))
    position = _labour(order)[0]["id"]
    _clock(client, betrieb, tech, position)
    order = _done(client, betrieb, tech, order["id"], position)
    _set_clocks(db_session, position, (T0, T0 + dt.timedelta(minutes=minutes)))
    return order


def _choose(client, betrieb, order_id: str, position_id: str, choice: str, minutes: str | None = None):
    body: dict = {"choice": choice}
    if minutes is not None:
        body["minutes"] = minutes
    version = _billing(client, betrieb, order_id)["version"]
    return client.put(f"/v1/service-orders/{order_id}/positions/{position_id}/time-to-bill", json=body,
                      headers=headers(betrieb, if_match=version))


def _ready(client, betrieb, order_id: str, request_headers=None):
    version = _billing(client, betrieb, order_id)["version"]
    return client.post(f"/v1/service-orders/{order_id}/ready-for-billing", json={},
                       headers=request_headers or headers(betrieb, if_match=version))


def _stops(client, betrieb, order_id: str) -> set[str]:
    refused = _ready(client, betrieb, order_id)
    assert refused.status_code == 409, refused.text
    details = refused.json()["error"]["details"]
    assert details["reason"] == "service_order_not_ready_for_billing"
    codes = {stop["reason"] for stop in details["stops"]}
    # The dialog reads the same review: it lists exactly what the refusal lists.
    assert {stop["reason"] for stop in _billing(client, betrieb, order_id)["stops"]} == codes
    assert all(stop["message"] for stop in details["stops"])
    return codes


# --- check 35: one test per reason ---------------------------------------------------------------


def test_refused_while_no_job_is_accepted(client, db_session, betrieb):
    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order)
    _ok(add_position(client, betrieb, order, order["jobs"][0]["id"], **labour_by_time(betrieb, "1")), 201)

    assert "service_order_billing_no_job_accepted" in _stops(client, betrieb, order["id"])


def test_refused_while_a_job_waits_for_the_answer(client, db_session, betrieb, tech):
    order = _worked(client, db_session, betrieb, tech)
    job_id = order["jobs"][0]["id"]
    # A position added to an accepted job with a price is an asked addition: its «Ergänzung» waits (check 136).
    _ok(add_position(client, betrieb, _order_read(client, betrieb, order["id"]), job_id,
                     kind="labour_fixed", text="Zusatz", labourCategoryId=str(betrieb.category_id), unitPrice="50.00",
                     priceEntered="net"), 201)

    assert "service_order_billing_job_waits_for_answer" in _stops(client, betrieb, order["id"])


def test_refused_while_the_hours_of_a_stopped_job_are_not_decided(client, db_session, betrieb, tech):
    """The stop route always asks «hours billed or not» (ruling 48), so this state is written
    directly: the review guards it whatever wrote it."""

    order = _worked(client, db_session, betrieb, tech)
    db_session.execute(update(ServiceOrderJob).where(ServiceOrderJob.id == uuid.UUID(order["jobs"][0]["id"]))
                       .values(stopped_at=T0, hours_billed=None))
    db_session.commit()

    assert "service_order_billing_stopped_hours_not_decided" in _stops(client, betrieb, order["id"])


def test_refused_while_a_clock_runs(client, db_session, betrieb, tech):
    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order)
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1")), 201)
    order = _arrive(client, betrieb, _accept(client, betrieb, order, job_id))
    _clock(client, betrieb, tech, _labour(order)[0]["id"])

    assert "service_order_billing_clock_running" in _stops(client, betrieb, order["id"])


def test_refused_while_the_car_is_not_received(client, db_session, betrieb):
    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order)
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, kind="text", text="Beratung"), 201)
    _accept(client, betrieb, order, job_id)

    assert _stops(client, betrieb, order["id"]) == {"service_order_billing_car_not_received"}


def test_refused_while_work_is_not_done(client, db_session, betrieb):
    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order)
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, kind="labour_fixed", text="Pauschale",
                             labourCategoryId=str(betrieb.category_id), unitPrice="80.00", priceEntered="net"), 201)
    _arrive(client, betrieb, _accept(client, betrieb, order, job_id))

    assert _stops(client, betrieb, order["id"]) == {"service_order_billing_work_not_done"}


def test_refused_while_the_check_is_open(client, db_session, betrieb, tech):
    order = _worked(client, db_session, betrieb, tech, check_needed=True)
    position = _labour(order)[0]["id"]
    _ok(_choose(client, betrieb, order["id"], position, "offered"))

    assert _stops(client, betrieb, order["id"]) == {"service_order_billing_check_open"}

    _ok(client.post(f"/v1/service-orders/{order['id']}/quality-checks", json={"passed": True},
                    headers=headers(betrieb, if_match=_billing(client, betrieb, order["id"])["version"])), 201)
    _ok(_ready(client, betrieb, order["id"]), 201)


def test_refused_while_a_position_by_time_has_no_chosen_time(client, db_session, betrieb, tech):
    order = _worked(client, db_session, betrieb, tech)

    stops = _stops(client, betrieb, order["id"])

    assert stops == {"service_order_billing_time_not_chosen"}
    refused = _ready(client, betrieb, order["id"]).json()["error"]["details"]["stops"]
    assert refused[0]["positionIds"] == [_labour(order)[0]["id"]]


def test_every_open_stop_is_listed_at_once(client, db_session, betrieb, tech):
    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order)
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1")), 201)
    _accept(client, betrieb, order, job_id)

    assert _stops(client, betrieb, order["id"]) == {
        "service_order_billing_car_not_received",
        "service_order_billing_work_not_done",
        "service_order_billing_time_not_chosen",
    }


# --- check 43, table 3.3: the time to bill --------------------------------------------------------


def test_with_a_step_of_15_minutes_37_counted_minutes_are_proposed_as_45(client, db_session, betrieb, tech):
    set_setting(db_session, betrieb.id, BILLING_STEP_KEY, Decimal(15))
    order = _worked(client, db_session, betrieb, tech, minutes=37)
    position = _labour(order)[0]["id"]

    (time,) = _billing(client, betrieb, order["id"])["times"]
    assert (time["countedMinutes"], time["proposalCountedMinutes"], time["offeredMinutes"]) == ("37.00", "45.00", "90.00")
    chosen = _ok(_choose(client, betrieb, order["id"], position, "counted"))

    assert chosen["times"][0]["chosen"]["minutes"] == "45.00"
    assert chosen["stepMinutes"] == 15
    # 45 minutes at CHF 150 net per hour: CHF 112.50 net, VAT 8.1 % once on the sum.
    assert chosen["totals"]["net"] == "112.50" and chosen["totals"]["vat"] == "9.11"


def test_without_a_step_37_counted_minutes_are_proposed_as_37(client, db_session, betrieb, tech):
    order = _worked(client, db_session, betrieb, tech, minutes=37)

    (time,) = _billing(client, betrieb, order["id"])["times"]

    assert time["proposalCountedMinutes"] == "37.00"
    assert _billing(client, betrieb, order["id"])["stepMinutes"] is None


def test_the_offered_and_a_typed_time_and_a_choice_locks_the_positions_time(client, db_session, betrieb, tech):
    order = _worked(client, db_session, betrieb, tech)
    position = _labour(order)[0]["id"]
    assert _reason(_choose(client, betrieb, order["id"], position, "typed")) == "service_order_time_to_bill_minutes_required"
    chosen = _ok(_choose(client, betrieb, order["id"], position, "typed", "40"))
    assert chosen["times"][0]["chosen"]["choice"] == "typed" and chosen["times"][0]["chosen"]["minutes"] == "40.00"

    again = _choose(client, betrieb, order["id"], position, "offered")
    assert again.status_code == 409 and _reason(again) == "service_order_time_to_bill_chosen"
    # Locked (decisions 68, 73): the position's time cannot change until the choice is reopened —
    # also once the position is open again (a done position is never changed anyway).
    _ok(client.post(f"/v1/technician/positions/{position}/reopen", json={},
                    headers=_tech(betrieb, tech, if_match=_order_read(client, betrieb, order["id"])["version"])))
    current = _order_read(client, betrieb, order["id"])
    changed = client.patch(f"/v1/service-orders/{order['id']}/positions/{position}", json={"time": "2"},
                           headers=headers(betrieb, if_match=current["version"]))
    assert changed.status_code == 409 and _reason(changed) == "service_order_position_time_to_bill_chosen"

    reopened = _ok(client.delete(f"/v1/service-orders/{order['id']}/positions/{position}/time-to-bill",
                                 headers=headers(betrieb, if_match=current["version"])))
    assert reopened["times"][0]["chosen"] is None
    chosen = _ok(_choose(client, betrieb, order["id"], position, "offered"))
    assert chosen["times"][0]["chosen"]["minutes"] == "90.00"
    history = _ok(client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)))["items"]
    actions = [e["action"] for e in history]
    assert {"service_order_bill_time_chosen", "service_order_bill_time_reopened"} <= set(actions)


def test_the_counted_time_before_the_failed_check_leaves_out_the_rework(client, db_session, betrieb, tech):
    order = _worked(client, db_session, betrieb, tech, minutes=30, check_needed=True)
    position = _labour(order)[0]["id"]
    assert _reason(_choose(client, betrieb, order["id"], position, "counted_before_fail")) == (
        "service_order_time_to_bill_no_failed_check"
    )
    _ok(client.post(f"/v1/service-orders/{order['id']}/quality-checks", json={"passed": False, "note": "Quietscht"},
                    headers=headers(betrieb, if_match=_order_read(client, betrieb, order["id"])["version"])), 201)
    failed_at = db_session.scalar(select(ServiceOrder.updated_at).where(ServiceOrder.id == uuid.UUID(order["id"])))
    assert failed_at is not None
    _ok(client.post(f"/v1/technician/positions/{position}/reopen", json={},
                    headers=_tech(betrieb, tech, if_match=_order_read(client, betrieb, order["id"])["version"])))
    _clock(client, betrieb, tech, position)
    _done(client, betrieb, tech, order["id"], position)
    rework = failed_at + dt.timedelta(minutes=1)
    _set_clocks(db_session, position, (T0, T0 + dt.timedelta(minutes=30)), (rework, rework + dt.timedelta(minutes=20)))

    (time,) = _billing(client, betrieb, order["id"])["times"]

    assert (time["countedMinutes"], time["countedBeforeFailMinutes"]) == ("50.00", "30.00")
    chosen = _ok(_choose(client, betrieb, order["id"], position, "counted_before_fail"))
    assert chosen["times"][0]["chosen"]["minutes"] == "30.00"


def test_a_clock_corrected_at_the_desk_reopens_the_choice(client, db_session, betrieb, tech):
    """Decision 81: «the choice of the time to bill opens again»."""

    order = _worked(client, db_session, betrieb, tech, minutes=37)
    position = _labour(order)[0]["id"]
    # The car arrived before the clocks (a correction never starts before the arrival).
    db_session.execute(update(ServiceStay).values(arrived_at=T0 - dt.timedelta(hours=1)))
    db_session.commit()
    _ok(_choose(client, betrieb, order["id"], position, "counted"))
    (clock,) = _ok(client.get(f"/v1/service-orders/{order['id']}/clocks", headers=headers(betrieb)))

    _ok(client.post(f"/v1/service-orders/{order['id']}/clocks/{clock['id']}/corrections",
                    json={"expectedStartedAt": clock["startedAt"], "expectedStoppedAt": clock["stoppedAt"],
                          "startedAt": T0.isoformat(), "stoppedAt": (T0 + dt.timedelta(minutes=50)).isoformat(),
                          "reason": "Vergessen zu stoppen"},
                    headers=headers(betrieb)), 201)

    (time,) = _billing(client, betrieb, order["id"])["times"]
    assert time["chosen"] is None and time["countedMinutes"] == "50.00"
    assert db_session.scalar(select(ServiceOrderTimeToBill)) is None
    assert "service_order_billing_time_not_chosen" in _stops(client, betrieb, order["id"])


# --- check 36: what only warns -------------------------------------------------------------------


def test_counted_time_above_the_offered_time_warns_and_does_not_stop(client, db_session, betrieb, tech):
    order = _worked(client, db_session, betrieb, tech, minutes=120)
    position = _labour(order)[0]["id"]
    _ok(_choose(client, betrieb, order["id"], position, "counted"))

    billing = _billing(client, betrieb, order["id"])

    assert [w["reason"] for w in billing["warnings"]] == ["service_order_billing_counted_above_offered"]
    assert billing["warnings"][0]["positionIds"] == [position]
    _ok(_ready(client, betrieb, order["id"]), 201)


def test_a_total_above_the_cost_ceiling_warns(client, db_session, betrieb, tech):
    order = _worked(client, db_session, betrieb, tech, minutes=60)
    _ok(_choose(client, betrieb, order["id"], _labour(order)[0]["id"], "offered"))
    version = _billing(client, betrieb, order["id"])["version"]
    changed = _ok(client.patch(f"/v1/service-orders/{order['id']}/billing-terms", json={"costCeiling": "200.00"},
                               headers=headers(betrieb, if_match=version)))
    # 1.5 h at CHF 150 net: 225.00 + 18.23 VAT = 243.23, rounded to 243.25 — above CHF 200.
    assert changed["costCeiling"] == "200.00" and changed["totals"]["roundedTotal"] == "243.25"
    assert [w["reason"] for w in changed["warnings"]] == ["service_order_billing_above_cost_ceiling"]

    raised = _ok(client.patch(f"/v1/service-orders/{order['id']}/billing-terms", json={"costCeiling": "300.00"},
                              headers=headers(betrieb, if_match=changed["version"])))
    assert raised["warnings"] == []
    history = _ok(client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)))["items"]
    change = [e for e in history if e["action"] == "service_order_billing_terms_set"]
    assert {(e["before"]["costCeiling"], e["after"]["costCeiling"]) for e in change} == {
        (None, "200.00"), ("200.00", "300.00")
    }


def test_an_accepted_job_without_a_position_warns(client, db_session, betrieb, tech):
    order = _worked(client, db_session, betrieb, tech)
    _ok(_choose(client, betrieb, order["id"], _labour(order)[0]["id"], "offered"))
    current = add_job(client, betrieb, _order_read(client, betrieb, order["id"]), "Beratung")
    empty = current["jobs"][1]["id"]
    _accept(client, betrieb, current, empty)

    billing = _billing(client, betrieb, order["id"])

    assert billing["stops"] == []
    assert [(w["reason"], w["jobIds"]) for w in billing["warnings"]] == [
        ("service_order_billing_job_without_position", [empty])
    ]


# --- checks 14 and 37, the package and the fact --------------------------------------------------


def test_ready_for_billing_makes_the_package_freezes_the_order_and_states_the_fact(client, db_session, betrieb, tech):
    order = _worked(client, db_session, betrieb, tech)
    position = _labour(order)[0]["id"]
    before = _ok(_choose(client, betrieb, order["id"], position, "offered"))

    made = _ok(_ready(client, betrieb, order["id"]), 201)

    package = made["package"]
    # Check 14: the tab's total and the package's are one, to the Rappen.
    assert package["roundedTotal"] == before["totals"]["roundedTotal"] == made["totals"]["roundedTotal"] == "243.25"
    assert (package["net"], package["vat"], package["total"], package["rounding"]) == ("225.00", "18.23", "243.23", "0.02")
    assert [line["kind"] for line in package["lines"]] == ["labour_time", "text"]
    assert package["lines"][0]["minutes"] == "90.00" and package["lines"][0]["net"] == "225.00"
    assert package["paymentTermsSource"] == "dealership_default" and package["paymentTermsDays"] == 30
    detail = _order_read(client, betrieb, order["id"])
    assert detail["state"] == "ready_for_billing"
    db_session.expire_all()
    status = db_session.scalar(select(ServiceOrderWorkshopStatus.status)
                               .where(ServiceOrderWorkshopStatus.service_order_id == uuid.UUID(order["id"])))
    assert status is WorkshopStatus.READY_FOR_PICKUP
    message = db_session.scalar(select(OutboxMessage).where(
        OutboxMessage.event_type == "aftersales.service_order.ready_for_billing"))
    assert message is not None and message.payload["serviceOrderId"] == order["id"]
    assert message.payload["state"] == "ready_for_billing"
    assert message.payload["billingPackage"]["roundedTotal"] == "243.25"
    assert message.payload["billingPackage"]["lines"] == package["lines"]

    # Check 37: nothing of the order changes afterwards.
    version = detail["version"]
    frozen = [
        client.patch(f"/v1/service-orders/{order['id']}/positions/{position}", json={"text": "Neu"},
                     headers=headers(betrieb, if_match=version)),
        client.post(f"/v1/service-orders/{order['id']}/answers",
                    json={"channel": "desk", "jobs": [{"jobId": order["jobs"][0]["id"], "result": "declined"}]},
                    headers=headers(betrieb, if_match=version)),
        client.delete(f"/v1/service-orders/{order['id']}/positions/{position}/time-to-bill",
                      headers=headers(betrieb, if_match=version)),
        client.patch(f"/v1/service-orders/{order['id']}/billing-terms", json={"costCeiling": "1.00"},
                     headers=headers(betrieb, if_match=version)),
        _ready(client, betrieb, order["id"]),
    ]
    assert [(r.status_code, _reason(r)) for r in frozen] == [(409, "service_order_frozen")] * len(frozen)
    clock = client.post(f"/v1/technician/positions/{position}/clock", json={}, headers=_tech(betrieb, tech))
    assert clock.status_code == 409
    reopen = client.post(f"/v1/technician/positions/{position}/reopen", json={},
                         headers=_tech(betrieb, tech, if_match=version))
    assert reopen.status_code == 409
    # The package is a record of what was said: one row, unchanged.
    assert len(list(db_session.scalars(select(ServiceOrderBillingPackage)))) == 1


def test_a_technician_cannot_confirm_ready_for_billing(client, db_session, betrieb, tech):
    """Check 42 (ruling 180)."""

    order = _worked(client, db_session, betrieb, tech)
    version = _billing(client, betrieb, order["id"])["version"]

    refused = _ready(client, betrieb, order["id"], request_headers=_tech(betrieb, tech, if_match=version))

    assert refused.status_code == 403


# --- check 38 (the terms part), rulings 1 and 186 ----------------------------------------------


def _ready_order_for(client, db_session, betrieb, tech, contact: Contact) -> dict:
    order = _ok(create_order(client, betrieb, contact.id, make_vehicle(db_session)), 201)
    order = add_job(client, betrieb, order)
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, kind="text", text="Beratung"), 201)
    return _arrive(client, betrieb, _accept(client, betrieb, order, job_id))


def test_the_terms_are_the_recipients_else_the_orders_else_the_betriebs_default(client, db_session, betrieb, tech):
    contact = make_contact(db_session, betrieb)
    order = _ready_order_for(client, db_session, betrieb, tech, contact)
    terms = _billing(client, betrieb, order["id"])["paymentTerms"]
    assert (terms["source"], terms["days"], terms["code"], terms["locked"]) == ("dealership_default", 30, None, False)

    db_session.execute(update(Contact).where(Contact.id == contact.id).values(payment_terms=PaymentTerms.NET_10))
    db_session.commit()
    terms = _billing(client, betrieb, order["id"])["paymentTerms"]
    assert (terms["source"], terms["code"], terms["contactCode"]) == ("contact", "net_10", "net_10")

    version = _billing(client, betrieb, order["id"])["version"]
    changed = _ok(client.patch(f"/v1/service-orders/{order['id']}/billing-terms", json={"paymentTerms": "prepayment"},
                               headers=headers(betrieb, if_match=version)))
    assert (changed["paymentTerms"]["source"], changed["paymentTerms"]["code"]) == ("order", "prepayment")
    history = _ok(client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)))["items"]
    (change,) = [e for e in history if e["action"] == "service_order_billing_terms_set"]
    # A change on the order keeps the name, the time and the value before (decision 74).
    assert (change["before"]["paymentTerms"], change["after"]["paymentTerms"]) == (None, "prepayment")
    assert change["actorId"] == str(betrieb.user_id) and change["createdAt"]

    made = _ok(_ready(client, betrieb, order["id"]), 201)
    assert (made["package"]["paymentTerms"], made["package"]["paymentTermsSource"]) == ("prepayment", "order")


def test_with_a_kreditsperre_the_terms_are_at_pick_up_and_locked(client, db_session, betrieb, tech):
    contact = make_contact(db_session, betrieb, credit_block_reason="Mahnung offen")
    db_session.execute(update(Contact).where(Contact.id == contact.id).values(payment_terms=PaymentTerms.NET_30))
    db_session.commit()
    order = _ready_order_for(client, db_session, betrieb, tech, contact)

    terms = _billing(client, betrieb, order["id"])["paymentTerms"]
    assert (terms["code"], terms["source"], terms["locked"]) == ("on_delivery", "credit_block", True)
    version = _billing(client, betrieb, order["id"])["version"]
    refused = client.patch(f"/v1/service-orders/{order['id']}/billing-terms", json={"paymentTerms": "net_60"},
                           headers=headers(betrieb, if_match=version))
    assert refused.status_code == 409 and _reason(refused) == "service_order_payment_terms_locked"

    made = _ok(_ready(client, betrieb, order["id"]), 201)
    assert (made["package"]["paymentTerms"], made["package"]["paymentTermsSource"]) == ("on_delivery", "credit_block")


def test_a_confirmed_order_its_choice_and_its_package_leave_reconciliation_without_a_finding(
    client, db_session, betrieb, tech
):
    """The new references (who chose, who confirmed, who made the package, its invoice recipient)
    name real rows, so the nightly reconciliation finds nothing."""

    order = _worked(client, db_session, betrieb, tech)
    _ok(_choose(client, betrieb, order["id"], _labour(order)[0]["id"], "offered"))
    _ok(_ready(client, betrieb, order["id"]), 201)

    findings = {
        check.label: found
        for check in reconciliation.CHECKS
        if isinstance(check, ReferenceCheck) and (found := find_orphans(db_session, check))
    }

    assert findings == {}


def test_check_14_the_order_and_the_package_show_the_same_total_once_a_time_is_chosen(client, db_session, betrieb, tech):
    """Table 3.3: once chosen, the time to bill is the quantity the order counts — its position
    line and its total follow it, and the job's answer does not move (ruling 30 reads the
    offered amount)."""

    set_setting(db_session, betrieb.id, BILLING_STEP_KEY, Decimal(15))
    order = _worked(client, db_session, betrieb, tech, minutes=37)
    position = _labour(order)[0]["id"]
    _ok(_choose(client, betrieb, order["id"], position, "counted"))

    detail = _order_read(client, betrieb, order["id"])
    (line,) = _labour(detail)
    assert line["timeToBillMinutes"] == "45.00" and line["lineNet"] == "112.50"
    assert detail["jobs"][0]["answerState"] == "accepted"
    made = _ok(_ready(client, betrieb, order["id"]), 201)
    frozen = _order_read(client, betrieb, order["id"])
    (accepted,) = frozen["totals"]["accepted"]
    assert accepted["roundedTotal"] == made["package"]["roundedTotal"] == "121.60"


def test_an_open_position_with_nothing_clocked_has_no_time_to_bill_yet(client, db_session, betrieb):
    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order)
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1")), 201)
    _arrive(client, betrieb, _accept(client, betrieb, order, job_id))

    refused = _choose(client, betrieb, order["id"], _labour(order)[0]["id"], "offered")

    assert refused.status_code == 409 and _reason(refused) == "service_order_time_to_bill_nothing_clocked"


def test_a_stopped_jobs_position_nobody_clocked_can_still_get_its_time_so_the_order_can_be_billed(
    client, db_session, betrieb, tech
):
    """A job stopped «hours billed» stays accepted (decision 54); its open position nobody clocked can
    be neither done nor deleted any more, so its time to bill may still be chosen — else the order
    could never become «Rechnungsbereit»."""

    order = new_order(client, db_session, betrieb)
    order = add_job(client, betrieb, order)
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1", text="Bremsen")), 201)
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1", text="Scheiben")), 201)
    order = _arrive(client, betrieb, _accept(client, betrieb, order, job_id))
    worked, untouched = (p["id"] for p in _labour(order))
    _clock(client, betrieb, tech, worked)
    order = _done(client, betrieb, tech, order["id"], worked)
    _set_clocks(db_session, worked, (T0, T0 + dt.timedelta(minutes=30)))
    _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                    json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "declined", "note": "Abbruch",
                                                        "hoursBilled": True}]},
                    headers=headers(betrieb, if_match=_order_read(client, betrieb, order["id"])["version"])), 201)
    assert _stops(client, betrieb, order["id"]) == {"service_order_billing_time_not_chosen"}

    _ok(_choose(client, betrieb, order["id"], worked, "counted"))
    _ok(_choose(client, betrieb, order["id"], untouched, "typed", "0"))

    made = _ok(_ready(client, betrieb, order["id"]), 201)
    assert [line["minutes"] for line in made["package"]["lines"]] == ["30.00", "0.00"]
