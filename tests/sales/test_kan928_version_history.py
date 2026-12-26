"""KAN-928 PR-3 (FR-S-13) — an offer's and a contract's versions.

A version is written on generation, never on edit: each generated document
writes one immutable row (snapshot, pricing, trade-in, the actor and his name
as it stood) in the document's transaction, numbered per offer or contract;
signing a contract writes its final one. The database refuses UPDATE and
DELETE (ADR-276). The list is newest first and tenant-scoped (404)."""

import uuid

import pytest

from app.core.append_only import REFUSING_TABLES
from app.sales.models.contract import SalesContract
from app.sales.models.version import SalesContractVersion, SalesOfferVersion
from tests.append_only_support import assert_delete_refused, assert_update_refused
from tests.identity_support import create_dealership, create_user
from tests.postgres_only import POSTGRES_SQL
from tests.sales.test_kan943_contract_leasing_figures import _contract_from, _leasing_offer, _sales_token
from tests.sales.test_sales_contract_edit import app_sessions_on_the_test_engine  # noqa: F401 - used by name
from tests.sales.test_sales_offer_contract_api import _bearer
from tests.sales.test_sales_owner import _as
from tests.sales.test_sales_seller_only_write import _open_unassigned_offer


def _generate(client, headers: dict, owner: str, owner_id: str) -> dict:
    response = client.post(f"/v1/sales/{owner}/{owner_id}/documents", headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _versions(client, headers: dict, owner: str, owner_id: str) -> list[dict]:
    response = client.get(f"/v1/sales/{owner}/{owner_id}/versions", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["items"]


def test_each_generation_writes_a_version_with_snapshot_pricing_and_actor(client, db_session):
    seller = create_user(client, create_dealership(client))
    offer = _open_unassigned_offer(client, db_session, seller)
    assert _versions(client, _as(seller), "offers", offer["id"]) == []

    first = _generate(client, _as(seller), "offers", offer["id"])
    second = _generate(client, _as(seller), "offers", offer["id"])

    versions = _versions(client, _as(seller), "offers", offer["id"])
    assert [v["versionNumber"] for v in versions] == [2, 1]
    assert [v["documentId"] for v in versions] == [second["id"], first["id"]]
    assert [v["versionNumber"] for v in versions] == [second["version"], first["version"]]
    newest = versions[0]
    assert newest["kind"] == "generated"
    assert newest["pricing"]["grossPrice"] == "35500.00"
    assert newest["pricing"]["discountAmount"] == "500.00"
    assert newest["tradeIn"] is None
    assert newest["createdBy"] == seller["id"]
    assert newest["createdByLabel"] == f"{seller['firstName']} {seller['lastName']}"


def test_editing_writes_no_version_and_a_version_keeps_what_it_said(client, db_session):
    seller = create_user(client, create_dealership(client))
    draft = client.post("/v1/sales/offers", headers=_as(seller)).json()
    priced = client.patch(
        f"/v1/sales/offers/{draft['id']}",
        json={"vehicleSource": "manual", "vehicleLabel": "Skoda Octavia", "manualVehicleCondition": "new",
              "manualBasePrice": "30000.00"},
        headers={**_as(seller), "If-Match": str(draft["version"])},
    )
    assert priced.status_code == 200, priced.text
    assert _versions(client, _as(seller), "offers", draft["id"]) == []

    _generate(client, _as(seller), "offers", draft["id"])
    repriced = client.patch(
        f"/v1/sales/offers/{draft['id']}",
        json={"manualBasePrice": "28000.00"},
        headers={**_as(seller), "If-Match": str(priced.json()["version"])},
    )
    assert repriced.status_code == 200, repriced.text

    [only] = _versions(client, _as(seller), "offers", draft["id"])
    assert only["pricing"]["grossPrice"] == "30000.00"
    assert repriced.json()["grossPrice"] == "28000.00"


@pytest.mark.usefixtures("app_sessions_on_the_test_engine")
def test_a_contract_has_a_version_per_generation_and_its_final_one_at_signing(client, db_session):
    token = _sales_token(client)
    contract = _contract_from(client, token, _leasing_offer(client, token))  # its document comes with it (KAN-955)
    _generate(client, _bearer(token), "contracts", contract["id"])
    current = client.get(f"/v1/sales/contracts/{contract['id']}", headers=_bearer(token)).json()

    confirmed = client.post(
        f"/v1/sales/contracts/{contract['id']}/confirm",
        headers={**_bearer(token), "If-Match": str(current["version"])},
    )
    assert confirmed.status_code == 200, confirmed.text

    versions = _versions(client, _bearer(token), "contracts", contract["id"])
    assert [(v["versionNumber"], v["kind"]) for v in versions] == [(3, "confirmed"), (2, "generated"), (1, "generated")]
    assert versions[0]["documentId"] is None
    assert versions[0]["pricing"]["grossPrice"] == "52000.00"
    assert versions[0]["pricing"]["leasingTermMonths"] == 48
    stored = db_session.get(SalesContract, uuid.UUID(contract["id"]))
    db_session.refresh(stored)
    assert stored.vehicle_snapshot is not None
    assert versions[0]["vehicleSnapshot"] == stored.vehicle_snapshot


def test_another_betriebs_offer_or_contract_versions_are_a_404(client, db_session):
    seller = create_user(client, create_dealership(client))
    offer = _open_unassigned_offer(client, db_session, seller)
    _generate(client, _as(seller), "offers", offer["id"])
    stranger = create_user(client, create_dealership(client))

    assert client.get(f"/v1/sales/offers/{offer['id']}/versions", headers=_as(stranger)).status_code == 404
    assert client.get(f"/v1/sales/contracts/{uuid.uuid4()}/versions", headers=_as(seller)).status_code == 404


@POSTGRES_SQL
def test_the_database_refuses_to_change_or_delete_a_version(client, db_session, engine):
    seller = create_user(client, create_dealership(client))
    offer = _open_unassigned_offer(client, db_session, seller)
    _generate(client, _as(seller), "offers", offer["id"])
    row = db_session.query(SalesOfferVersion).filter_by(offer_id=uuid.UUID(offer["id"])).one()

    assert_update_refused(engine, "sales_offer_version", row.id, "version_number", 7)
    assert_delete_refused(engine, "sales_offer_version", row.id)
    assert {SalesOfferVersion.__tablename__, SalesContractVersion.__tablename__} <= set(REFUSING_TABLES)
