"""KAN-1054 (PRD-Sales FR-S-18) — `updatedSince` on the Sales lists
(`GET /v1/sales/deals`, `/v1/sales/offers`, `/v1/sales/contracts`): rows whose
`updated_at` is at or after the instant, combined with each list's filters,
sort and cursor; an unparseable or offset-less value is 422; an owner-label
refresh counts as an update. On Postgres.
"""

import datetime as dt
import uuid
from urllib.parse import quote

import pytest

from app.sales.models.contract import SalesContract
from app.sales.models.deal import SalesDeal
from app.sales.public import refresh_owner_labels
from tests.identity_support import create_dealership
from tests.platform.test_user_deactivation import _as, _contact_for, _contract_for
from tests.sales.offer_support import as_sent
from tests.sales.test_sales_owner_label_refresh import _backdate, _rename, _rows, _seller_with_deals

_BASE = dt.datetime(2026, 11, 1, 8, 0, tzinfo=dt.UTC)
_LISTS = ("/v1/sales/deals", "/v1/sales/offers", "/v1/sales/contracts")


def _since(instant: dt.datetime) -> str:
    return "updatedSince=" + quote(instant.isoformat())


def _ids(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [row["id"] for row in response.json()["items"]]


def _set_updated_at(db, rows, when: dt.datetime) -> None:
    for row in rows:
        row.updated_at = when
    db.commit()


def _contracts_with_times(client, db_session):
    """Three pending contracts of one seller (each also a deal row), updated
    one second before, at and three hours after `_BASE`."""

    dealership = create_dealership(client)
    seller, _offer, first = _seller_with_deals(client, dealership, firstName="Lena", lastName="Meier")
    second = _contract_for(client, seller, _contact_for(client, seller))
    third = _contract_for(client, seller, _contact_for(client, seller))
    db_session.expire_all()
    for contract, when in (
        (first, _BASE - dt.timedelta(seconds=1)),
        (second, _BASE),
        (third, _BASE + dt.timedelta(hours=3)),
    ):
        rows = [db_session.get(SalesContract, uuid.UUID(contract["id"]))]
        rows += list(db_session.query(SalesDeal).filter(SalesDeal.contract_id == uuid.UUID(contract["id"])))
        _set_updated_at(db_session, rows, when)
    return seller, first, second, third


def _deal_contract_ids(response) -> list[str]:
    assert response.status_code == 200, response.text
    return [row["contractId"] for row in response.json()["items"]]


def test_contracts_and_deals_list_only_rows_updated_at_or_after_the_instant(client, db_session):
    seller, first, second, third = _contracts_with_times(client, db_session)
    headers = _as(seller)

    contracts = _ids(client.get(f"/v1/sales/contracts?{_since(_BASE)}", headers=headers))
    deals = _deal_contract_ids(client.get(f"/v1/sales/deals?entityType=contract&{_since(_BASE)}", headers=headers))

    assert set(contracts) == {second["id"], third["id"]}
    assert set(deals) == {second["id"], third["id"]}
    # Without the filter: as before.
    assert {first["id"], second["id"], third["id"]} <= set(_ids(client.get("/v1/sales/contracts", headers=headers)))


def test_the_offer_list_filters_too(client, db_session):
    dealership = create_dealership(client)
    seller, offer, _contract = _seller_with_deals(client, dealership, firstName="Rey", lastName="Ortiz")
    headers = _as(seller)
    db_session.expire_all()
    _set_updated_at(db_session, [as_sent(db_session, uuid.UUID(offer["id"]))], _BASE - dt.timedelta(days=1))

    assert offer["id"] not in _ids(client.get(f"/v1/sales/offers?{_since(_BASE)}", headers=headers))
    assert offer["id"] in _ids(
        client.get(f"/v1/sales/offers?{_since(_BASE - dt.timedelta(days=1))}", headers=headers)
    )


def test_it_combines_with_the_sort_and_the_cursor(client, db_session):
    seller, _first, second, third = _contracts_with_times(client, db_session)
    headers = _as(seller)
    query = f"{_since(_BASE)}&sort=updatedAt:asc&limit=1"

    page = client.get(f"/v1/sales/contracts?{query}", headers=headers)
    assert _ids(page) == [second["id"]]
    assert page.json()["total"] == 2
    cursor = page.json()["nextCursor"]
    page = client.get(f"/v1/sales/contracts?{query}&cursor={quote(cursor)}", headers=headers)
    assert _ids(page) == [third["id"]]
    assert page.json()["nextCursor"] is None

    page = client.get(f"/v1/sales/deals?{query}&entityType=contract", headers=headers)
    assert _deal_contract_ids(page) == [second["id"]]
    page = client.get(
        f"/v1/sales/deals?{query}&entityType=contract&cursor={quote(page.json()['nextCursor'])}", headers=headers
    )
    assert _deal_contract_ids(page) == [third["id"]]


@pytest.mark.parametrize("path", _LISTS)
@pytest.mark.parametrize(
    "value", ["yesterday", "2026-11-31T08:00:00Z", "2026-11-01T08:00:00", "1700000000", "2026-11-01T08:00Z"]
)
def test_an_unparseable_or_offsetless_value_is_422(client, path, value):
    dealership = create_dealership(client)
    seller, _offer, _contract = _seller_with_deals(client, dealership, firstName="Ann", lastName="Roth")

    response = client.get(f"{path}?updatedSince={quote(value)}", headers=_as(seller))

    assert response.status_code == 422, response.text


def test_an_owner_label_refresh_counts_as_an_update(client, db_session):
    dealership = create_dealership(client)
    seller, offer, contract = _seller_with_deals(client, dealership, firstName="Lena", lastName="Meier")
    as_sent(db_session, uuid.UUID(offer["id"]))
    db_session.commit()
    then = _backdate(db_session, _rows(db_session, seller["id"]), hours=30)
    instant = then + dt.timedelta(hours=1)
    headers = _as(seller)
    for path in _LISTS:
        assert _ids(client.get(f"{path}?{_since(instant)}", headers=headers)) == [], path

    _rename(client, dealership, seller, {"lastName": "Keller"})
    assert refresh_owner_labels(db_session) > 0

    assert _ids(client.get(f"/v1/sales/offers?{_since(instant)}", headers=headers)) == [offer["id"]]
    assert _ids(client.get(f"/v1/sales/contracts?{_since(instant)}", headers=headers)) == [contract["id"]]
    deals = client.get(f"/v1/sales/deals?entityType=contract&{_since(instant)}", headers=headers)
    assert _deal_contract_ids(deals) == [contract["id"]]
