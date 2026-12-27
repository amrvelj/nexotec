"""KAN-1646: the lines of «Rechnungsbereit» stand group by group, as «Positionen» shows them.

A position's `sort_index` counts inside its group, so sorted by it alone the first line of every
group came before the second line of any: a customer read the «Ergänzung»'s article between the two
lines of the first group. The time to bill and the package follow the groups; the money does not
move, and a package made before is shown as it was stored (ADR-276)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.aftersales.models.service_billing import ServiceOrderBillingPackage
from app.core.auth import AccessRole
from tests.aftersales.service_order_support import (
    add_job,
    add_position,
    headers,
    labour_by_time,
    make_betrieb,
    new_order,
)
from tests.append_only_support import past_the_refusal
from tests.identity_support import create_user

BY_GROUP = ["Bremsen 1", "Bremsen 2", "Service 1", "Service 2"]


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


def _order(client, betrieb, order_id: str) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order_id}", headers=headers(betrieb)))


def _billing(client, betrieb, order_id: str) -> dict:
    return _ok(client.get(f"/v1/service-orders/{order_id}/billing", headers=headers(betrieb)))


@pytest.fixture()
def order_id(client, db_session, betrieb, tech) -> str:
    """Two accepted groups of two labour lines by time each, the work done, no time chosen. At
    CHF 150 net per hour: 2.45 hours, CHF 367.50 net, 8.1 % VAT."""

    order = new_order(client, db_session, betrieb)
    for name, hours in (("Bremsen", ("1", "0.5")), ("Service", ("0.25", "0.7"))):
        order = add_job(client, betrieb, order, name)
        job_id = order["jobs"][-1]["id"]
        for index, time in enumerate(hours, start=1):
            order = _ok(add_position(client, betrieb, order, job_id,
                                     **labour_by_time(betrieb, time, text=f"{name} {index}")), 201)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                            json={"channel": "desk",
                                  "jobs": [{"jobId": job["id"], "result": "accepted"} for job in order["jobs"]]},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    order = _ok(client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                            headers=headers(betrieb, if_match=order["version"])), 201)
    for job in order["jobs"]:
        for position in job["positions"]:
            version = _order(client, betrieb, order["id"])["version"]
            _ok(client.post(f"/v1/technician/positions/{position['id']}/done", json={},
                            headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech, if_match=version)))
    return order["id"]


def _ready(client, betrieb, order_id: str) -> dict:
    """Every time chosen as offered, last line first, then «Rechnungsbereit»."""

    for time in reversed(_billing(client, betrieb, order_id)["times"]):
        version = _billing(client, betrieb, order_id)["version"]
        _ok(client.put(f"/v1/service-orders/{order_id}/positions/{time['positionId']}/time-to-bill",
                       json={"choice": "offered"}, headers=headers(betrieb, if_match=version)))
    version = _billing(client, betrieb, order_id)["version"]
    return _ok(client.post(f"/v1/service-orders/{order_id}/ready-for-billing", json={},
                           headers=headers(betrieb, if_match=version)), 201)


def test_the_times_to_choose_stand_group_by_group(client, betrieb, order_id):
    order = _order(client, betrieb, order_id)
    assert [p["text"] for job in order["jobs"] for p in job["positions"]] == BY_GROUP

    assert [time["text"] for time in _billing(client, betrieb, order_id)["times"]] == BY_GROUP


def test_the_package_stands_group_by_group_and_costs_the_same(client, betrieb, order_id):
    before = _billing(client, betrieb, order_id)["totals"]

    made = _ready(client, betrieb, order_id)

    assert [line["text"] for line in made["package"]["lines"]] == BY_GROUP
    assert [line["jobName"] for line in made["package"]["lines"]] == ["Bremsen", "Bremsen", "Service", "Service"]
    assert [time["text"] for time in made["times"]] == BY_GROUP
    # Criterion 3: the order of the lines moves no figure.
    money = {"net": "367.50", "vat": "29.77", "total": "397.27", "rounding": "-0.02", "roundedTotal": "397.25"}
    assert {key: made["package"][key] for key in money} == money
    assert {key: before[key] for key in money} == money


def test_a_package_stored_in_the_old_order_is_shown_as_stored(client, db_session, betrieb, order_id):
    lines = _ready(client, betrieb, order_id)["package"]["lines"]
    mixed = [lines[0], lines[2], lines[1], lines[3]]
    package = db_session.scalar(select(ServiceOrderBillingPackage))
    with past_the_refusal(db_session, "service_order_billing_package"):
        package.lines = mixed
        db_session.commit()

    assert _billing(client, betrieb, order_id)["package"]["lines"] == mixed
