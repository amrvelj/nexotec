"""KAN-1252: «Position erledigt» and «Wieder geöffnet» are no change of the position's text.

The audit of «done» wrote the text into `after` only, so D3 «Verlauf» read it as
«Bezeichnung: — → …». The text now stands on both sides of both entries."""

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


def _history(client, betrieb, order_id: str, action: str) -> dict:
    items = _ok(client.get(f"/v1/service-orders/{order_id}/history", headers=headers(betrieb)))["items"]
    return next(entry for entry in items if entry["action"] == action)


def test_done_and_reopened_keep_the_text_on_both_sides(client, db_session, betrieb):
    tech = uuid.UUID(
        create_user(
            client,
            str(betrieb.id),
            firstName="Marco",
            lastName="Mechaniker",
            role="technician",
            accessRoles=["technician"],
            isDealerManager=False,
        )["id"]
    )
    order = add_job(client, betrieb, new_order(client, db_session, betrieb))
    job_id = order["jobs"][0]["id"]
    order = _ok(
        add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1.5", text="Bremsen vorne")), 201
    )
    order = _ok(
        client.post(
            f"/v1/service-orders/{order['id']}/answers",
            json={"channel": "desk", "jobs": [{"jobId": job_id, "result": "accepted"}]},
            headers=headers(betrieb, if_match=order["version"]),
        ),
        201,
    )
    order = _ok(
        client.post(
            f"/v1/service-orders/{order['id']}/arrival",
            json={"mileage": 42_000},
            headers=headers(betrieb, if_match=order["version"]),
        ),
        201,
    )
    position = next(p for p in order["jobs"][0]["positions"] if p["kind"] == "labour_time")["id"]

    def tech_headers(version: int) -> dict[str, str]:
        return headers(betrieb, AccessRole.TECHNICIAN, user_id=tech, if_match=version)

    done = _ok(
        client.post(f"/v1/technician/positions/{position}/done", json={}, headers=tech_headers(order["version"]))
    )
    entry = _history(client, betrieb, order["id"], "service_order_position_done")
    assert entry["before"]["text"] == entry["after"]["text"] == "Bremsen vorne"
    assert entry["before"]["jobId"] == entry["after"]["jobId"] == job_id

    _ok(
        client.post(
            f"/v1/technician/positions/{position}/reopen", json={}, headers=tech_headers(done["job"]["orderVersion"])
        )
    )
    entry = _history(client, betrieb, order["id"], "service_order_position_reopened")
    assert entry["before"]["text"] == entry["after"]["text"] == "Bremsen vorne"
    assert entry["before"]["jobId"] == entry["after"]["jobId"] == job_id
