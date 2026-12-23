"""KAN-1263 (1/4; Anto, 22.12.2026) — the used car's facts are stored: «Letzte MFK»
(`lastMfkDate`), «Vorbesitzer» (`previousOwnerCount`), «Serviceheft lückenlos»
(`serviceBookComplete`, null = unknown) and «Interne Bemerkung» (`internalNote`) on the stock
item — written on create and by the PATCH (If-Match as ever), read back by the Betrieb, absent
from the group read (ADR-055) and from every other Betrieb (404). Over HTTP, on Postgres."""

import datetime as dt
import uuid

import pytest

from app.core.relative_dates import today_in_session_zone
from app.inventory.schemas.group_listing import StockItemGroupRead
from app.inventory.schemas.stock_item import INTERNAL_NOTE_LENGTH
from tests.inventory.test_inventory_purchase_promotes import _auth, _create, _token

FACTS = ("lastMfkDate", "previousOwnerCount", "serviceBookComplete", "internalNote")


def _patch(client, token: str, item: dict, body: dict):
    return client.patch(
        f"/v1/inventory/stock-items/{item['id']}", json=body, headers=_auth(token, **{"If-Match": str(item["version"])})
    )


def _get(client, token: str, item_id: str) -> dict:
    response = client.get(f"/v1/inventory/stock-items/{item_id}", headers=_auth(token))
    assert response.status_code == 200, response.text
    return response.json()


def test_a_car_without_the_facts_reads_them_as_null(client, db_session):
    token = _token(client)

    item = _create(client, db_session, token)

    assert {fact: item[fact] for fact in FACTS} == dict.fromkeys(FACTS)


def test_a_create_stores_the_facts_and_the_read_returns_them(client, db_session):
    token = _token(client)
    facts = {
        "lastMfkDate": "2025-03-14",
        "previousOwnerCount": 2,
        "serviceBookComplete": True,
        "internalNote": "Zweiter Schlüssel fehlt; Winterräder im Lager.",
    }

    created = _create(client, db_session, token, **facts)

    assert {fact: created[fact] for fact in FACTS} == facts
    assert {fact: _get(client, token, created["id"])[fact] for fact in FACTS} == facts


@pytest.mark.parametrize(
    ("fact", "value"),
    [
        ("lastMfkDate", "2024-11-02"),
        ("previousOwnerCount", 0),
        ("previousOwnerCount", 99),
        ("serviceBookComplete", False),
        ("serviceBookComplete", True),
        ("internalNote", "Kratzer hinten links, mit dem Kunden besprochen."),
    ],
)
def test_a_patch_sets_one_fact_and_leaves_the_others(client, db_session, fact, value):
    token = _token(client)
    item = _create(client, db_session, token)

    response = _patch(client, token, item, {fact: value})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["version"] == item["version"] + 1
    assert {name: body[name] for name in FACTS} == {**dict.fromkeys(FACTS), fact: value}
    assert _get(client, token, item["id"])[fact] == value


def test_a_patch_clears_each_fact_with_null(client, db_session):
    token = _token(client)
    item = _create(
        client, db_session, token,
        lastMfkDate="2025-03-14", previousOwnerCount=1, serviceBookComplete=False, internalNote="Notiz",
    )

    response = _patch(client, token, item, dict.fromkeys(FACTS))

    assert response.status_code == 200, response.text
    assert {fact: _get(client, token, item["id"])[fact] for fact in FACTS} == dict.fromkeys(FACTS)


def test_the_patch_keeps_its_if_match_rules(client, db_session):
    token = _token(client)
    item = _create(client, db_session, token)
    url = f"/v1/inventory/stock-items/{item['id']}"

    missing = client.patch(url, json={"previousOwnerCount": 1}, headers=_auth(token))
    stale = client.patch(
        url, json={"previousOwnerCount": 1}, headers=_auth(token, **{"If-Match": str(item["version"] + 1)})
    )

    assert missing.status_code == 400, missing.text
    assert stale.status_code == 409, stale.text
    after = _get(client, token, item["id"])
    assert (after["previousOwnerCount"], after["version"]) == (None, item["version"])


def test_an_mfk_date_in_the_future_is_refused_and_today_is_accepted(client, db_session):
    token = _token(client)
    item = _create(client, db_session, token)
    today = today_in_session_zone()[0]
    # Two days ahead: still in the future should the Swiss day turn between this line and the request.
    ahead = (today + dt.timedelta(days=2)).isoformat()

    on_patch = _patch(client, token, item, {"lastMfkDate": ahead})
    on_create = client.post(
        "/v1/inventory/stock-items",
        json={"condition": "used", "configurationId": _new_configuration(db_session, token), "lastMfkDate": ahead},
        headers=_auth(token),
    )
    accepted = _patch(client, token, item, {"lastMfkDate": today.isoformat()})

    for refused in (on_patch, on_create):
        assert refused.status_code == 422, refused.text
        assert refused.json()["error"]["details"] == {"reason": "last_mfk_date_in_future", "field": "lastMfkDate"}
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["lastMfkDate"] == today.isoformat()
    assert accepted.json()["version"] == item["version"] + 1  # the refused PATCH wrote nothing


def _new_configuration(db_session, token: str) -> str:
    from tests.configuration_test_support import stock_configuration_id

    return stock_configuration_id(db_session, token)


@pytest.mark.parametrize("count", [-1, 100])
def test_an_owner_count_outside_0_to_99_is_refused(client, db_session, count):
    token = _token(client)
    item = _create(client, db_session, token)

    on_patch = _patch(client, token, item, {"previousOwnerCount": count})
    on_create = client.post(
        "/v1/inventory/stock-items",
        json={"condition": "used", "configurationId": _new_configuration(db_session, token), "previousOwnerCount": count},
        headers=_auth(token),
    )

    for refused in (on_patch, on_create):
        assert refused.status_code == 422, refused.text
        assert [e["loc"] for e in refused.json()["error"]["details"]["errors"]] == [["body", "previousOwnerCount"]]
    assert _get(client, token, item["id"])["version"] == item["version"]


@pytest.mark.parametrize("blank", ["", "   ", "\n\t "])
def test_a_blank_note_is_stored_as_null(client, db_session, blank):
    token = _token(client)
    item = _create(client, db_session, token, internalNote="Notiz")

    response = _patch(client, token, item, {"internalNote": blank})
    created = _create(client, db_session, token, internalNote=blank)

    assert response.status_code == 200, response.text
    assert response.json()["internalNote"] is None
    assert created["internalNote"] is None


def test_a_note_is_trimmed_and_capped(client, db_session):
    token = _token(client)
    item = _create(client, db_session, token)

    trimmed = _patch(client, token, item, {"internalNote": "  Serviceheft beim Vorbesitzer angefragt.\n"})
    too_long = _patch(client, token, trimmed.json(), {"internalNote": "x" * (INTERNAL_NOTE_LENGTH + 1)})
    at_the_cap = _patch(client, token, trimmed.json(), {"internalNote": "x" * INTERNAL_NOTE_LENGTH})

    assert trimmed.json()["internalNote"] == "Serviceheft beim Vorbesitzer angefragt."
    assert too_long.status_code == 422, too_long.text
    assert [e["loc"] for e in too_long.json()["error"]["details"]["errors"]] == [["body", "internalNote"]]
    assert at_the_cap.status_code == 200, at_the_cap.text


def test_the_group_read_does_not_carry_the_facts():
    """ADR-055: the group projection is enumerated; a Betrieb's facts and note stay with it."""

    group_fields = set(StockItemGroupRead.model_fields)

    assert not group_fields & {"last_mfk_date", "previous_owner_count", "service_book_complete", "internal_note"}


def test_another_betrieb_cannot_read_or_write_the_facts(client, db_session):
    token = _token(client)
    item = _create(client, db_session, token, internalNote="Nur für uns.", previousOwnerCount=3)
    other = _token(client)

    read = client.get(f"/v1/inventory/stock-items/{item['id']}", headers=_auth(other))
    write = _patch(client, other, item, {"internalNote": "fremd"})
    listed = client.get("/v1/inventory/stock-items", headers=_auth(other)).json()["items"]

    assert (read.status_code, write.status_code) == (404, 404)
    assert uuid.UUID(item["id"]) not in {uuid.UUID(row["id"]) for row in listed}
    assert _get(client, token, item["id"])["internalNote"] == "Nur für uns."


def test_a_fact_change_publishes_no_event(client, db_session):
    """The facts go nowhere outside the Betrieb: no outbox row for a change to them."""

    from tests.inventory.test_inventory_purchase_promotes import _events

    token = _token(client)
    item = _create(client, db_session, token)
    before = _events(db_session, item["id"])

    response = _patch(
        client, token, item,
        {"lastMfkDate": "2025-03-14", "previousOwnerCount": 1, "serviceBookComplete": True, "internalNote": "Notiz"},
    )

    assert response.status_code == 200, response.text
    assert _events(db_session, item["id"]) == before
