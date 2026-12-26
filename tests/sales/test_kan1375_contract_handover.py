"""KAN-1375 (HO-01; slice H-11, A-1; ADR-408 (1)) — «Übergabe am» on a signed contract.

The appointment (a day, an optional time, «voraussichtlich») is set and changed on a signed
contract only, in a row of its own beside the contract with its own version and `If-Match`; the
contract's version does not move, so «Rechnung anfordern» with the contract's version still goes
through. The Sales list's view «Übergaben» lists the signed contracts by the day, undated last,
and the three facts are grid columns that sort and filter on the server. Postgres lane (ADR-011).
"""

import datetime as dt
import uuid

from sqlalchemy import select, update

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, create_access_token
from app.core.reconciliation import find_rows_in_state
from app.sales import reconciliation
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.contract_handover import SalesContractHandover
from app.sales.models.deal import SalesDeal
from tests.sales.test_sales_idempotency import _confirmable_contract, _dealership, _invoiceable_contract


def _headers(tenant_id: uuid.UUID, group_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=group_id, roles=frozenset({AccessRole.SALES})
    )
    return {"Authorization": f"Bearer {token}"}


def _put(client, contract_id, headers, if_match: int, body: dict):
    return client.put(
        f"/v1/sales/contracts/{contract_id}/handover", headers={**headers, "If-Match": str(if_match)}, json=body
    )


def _signed(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract = _invoiceable_contract(db_session, engine, dealership.id, group_id)
    return contract, _headers(dealership.id, group_id)


def test_a_signed_contract_takes_its_handover_without_moving_its_version(client, db_session, engine):
    contract, headers = _signed(db_session, engine)
    before = client.get(f"/v1/sales/contracts/{contract.id}", headers=headers).json()

    empty = client.get(f"/v1/sales/contracts/{contract.id}/handover", headers=headers).json()
    assert empty == {
        "contractId": str(contract.id), "deliveryDate": None, "deliveryTime": None,
        "deliveryTentative": False, "version": 0, "updatedAt": None,
        # KAN-1376 (HO-02): the deposit asked for now; none was agreed here.
        "depositAmount": None, "depositDueDate": None, "depositOverdue": False,
        "depositAgreed": False, "depositAgreedAt": None, "depositAgreedByLabel": None,
    }

    response = _put(
        client, contract.id, headers, 0, {"deliveryDate": "2027-01-15", "deliveryTime": "09:30", "deliveryTentative": True}
    )
    assert response.status_code == 200, response.text
    saved = response.json()
    assert (saved["deliveryDate"], saved["deliveryTime"], saved["deliveryTentative"], saved["version"]) == (
        "2027-01-15", "09:30", True, 1,
    )

    reloaded = client.get(f"/v1/sales/contracts/{contract.id}/handover", headers=headers).json()
    assert reloaded["deliveryDate"] == "2027-01-15" and reloaded["deliveryTime"] == "09:30"
    after = client.get(f"/v1/sales/contracts/{contract.id}", headers=headers).json()
    assert after["version"] == before["version"]
    assert after["updatedAt"] == before["updatedAt"]
    # The contract's own older column stays what it was: the appointment is no validity date (ADR-408 (2)).
    assert after["deliveryDate"] is None

    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == contract.id, AuditEvent.action == "handover_scheduled")
    ).one()
    assert audit.before == {"deliveryDate": None, "deliveryTime": None, "deliveryTentative": False}
    assert audit.after == {"deliveryDate": "2027-01-15", "deliveryTime": "09:30", "deliveryTentative": True}


def test_the_handover_has_its_own_if_match_and_takes_a_past_day(client, db_session, engine):
    contract, headers = _signed(db_session, engine)
    assert _put(client, contract.id, headers, 0, {"deliveryDate": "2027-01-15"}).status_code == 200

    stale = _put(client, contract.id, headers, 0, {"deliveryDate": "2027-01-20"})
    assert stale.status_code == 409
    assert stale.json()["error"]["details"]["currentVersion"] == 1
    # The contract's version is no handover version: sending it is refused as stale too.
    assert _put(client, contract.id, headers, contract.version, {"deliveryDate": "2027-01-20"}).status_code == 409

    past = _put(client, contract.id, headers, 1, {"deliveryDate": "2020-03-02"})
    assert past.status_code == 200, past.text
    assert past.json()["version"] == 2 and past.json()["deliveryTime"] is None

    cleared = _put(client, contract.id, headers, 2, {})
    assert cleared.status_code == 200
    assert cleared.json()["deliveryDate"] is None and cleared.json()["version"] == 3


def test_a_handover_needs_if_match(client, db_session, engine):
    contract, headers = _signed(db_session, engine)
    response = client.put(f"/v1/sales/contracts/{contract.id}/handover", headers=headers, json={"deliveryDate": "2027-01-15"})
    assert response.status_code == 400


def test_a_time_or_the_mark_needs_a_day_and_a_time_is_whole_minutes(client, db_session, engine):
    contract, headers = _signed(db_session, engine)
    assert _put(client, contract.id, headers, 0, {"deliveryTime": "09:30"}).status_code == 422
    assert _put(client, contract.id, headers, 0, {"deliveryTentative": True}).status_code == 422
    assert _put(client, contract.id, headers, 0, {"deliveryDate": "2027-01-15", "deliveryTime": "09:30:15"}).status_code == 422
    assert _put(client, contract.id, headers, 0, {"deliveryDate": "2027-01-15", "deliveryTime": "25:00"}).status_code == 422
    assert db_session.scalar(select(SalesContractHandover).where(SalesContractHandover.contract_id == contract.id)) is None


def test_a_pending_or_cancelled_contract_refuses_a_handover(client, db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    pending = _confirmable_contract(db_session, dealership.id, group_id)
    headers = _headers(dealership.id, group_id)

    refused = _put(client, pending.id, headers, 0, {"deliveryDate": "2027-01-15"})
    assert refused.status_code == 409
    assert refused.json()["error"]["details"]["reason"] == "contract_not_signed"

    signed, signed_headers = _signed(db_session, engine)
    db_session.execute(update(SalesContract).where(SalesContract.id == signed.id).values(status=ContractStatus.CANCELLED))
    db_session.commit()
    cancelled = _put(client, signed.id, signed_headers, 0, {"deliveryDate": "2027-01-15"})
    assert cancelled.status_code == 409 and cancelled.json()["error"]["details"]["reason"] == "contract_not_signed"


def test_another_betriebs_contract_is_a_404(client, db_session, engine):
    contract, _ = _signed(db_session, engine)
    stranger = _headers(_dealership(db_session).id, uuid.uuid4())
    assert client.get(f"/v1/sales/contracts/{contract.id}/handover", headers=stranger).status_code == 404
    assert _put(client, contract.id, stranger, 0, {"deliveryDate": "2027-01-15"}).status_code == 404


def test_the_invoice_request_still_goes_through_with_the_contracts_version(client, db_session, engine):
    """A2-1: the handover never collides with «Rechnung anfordern»; and until HO-05 the request
    keeps today's behaviour — it reads the contract's own (empty) delivery date, never the
    appointment."""

    contract, headers = _signed(db_session, engine)
    assert _put(client, contract.id, headers, 0, {"deliveryDate": "2027-01-15"}).status_code == 200
    response = client.post(
        f"/v1/sales/contracts/{contract.id}/request-invoice", headers={**headers, "If-Match": str(contract.version)}
    )
    assert response.status_code == 200, response.text
    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == contract.id, AuditEvent.action == "invoice_requested")
    ).one()
    assert audit.after["deliveryDate"] is None
    # An invoiced contract is still signed: its handover can still be changed.
    assert _put(client, contract.id, headers, 1, {"deliveryDate": "2027-01-16"}).status_code == 200


def test_the_view_uebergaben_lists_signed_contracts_by_the_day_undated_last(client, db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    headers = _headers(dealership.id, group_id)
    later = _invoiceable_contract(db_session, engine, dealership.id, group_id)
    undated = _invoiceable_contract(db_session, engine, dealership.id, group_id)
    sooner = _invoiceable_contract(db_session, engine, dealership.id, group_id)
    same_day_early = _invoiceable_contract(db_session, engine, dealership.id, group_id)
    pending = _confirmable_contract(db_session, dealership.id, group_id)
    assert _put(client, later.id, headers, 0, {"deliveryDate": "2027-02-01"}).status_code == 200
    assert _put(client, sooner.id, headers, 0, {"deliveryDate": "2027-01-10", "deliveryTime": "14:00"}).status_code == 200
    assert _put(
        client, same_day_early.id, headers, 0, {"deliveryDate": "2027-01-10", "deliveryTime": "08:30", "deliveryTentative": True}
    ).status_code == 200

    page = client.get("/v1/sales/deals?handovers=true", headers=headers).json()
    numbers = [item["contractNumber"] for item in page["items"]]
    assert numbers == [
        same_day_early.contract_number, sooner.contract_number, later.contract_number, undated.contract_number
    ]
    assert pending.contract_number not in numbers
    first = page["items"][0]
    assert (first["deliveryDate"], first["deliveryTime"], first["deliveryTentative"]) == ("2027-01-10", "08:30", True)

    # Server-side filter and sort over the new columns (ADR-060).
    filtered = client.get(
        "/v1/sales/deals", headers=headers, params={"filter": "deliveryDate:before:2027-01-31", "handovers": "true"}
    ).json()
    assert {item["contractNumber"] for item in filtered["items"]} == {same_day_early.contract_number, sooner.contract_number}
    tentative = client.get("/v1/sales/deals", headers=headers, params={"filter": "deliveryTentative:is:true"}).json()
    assert [item["contractNumber"] for item in tentative["items"]] == [same_day_early.contract_number]
    newest_first = client.get(
        "/v1/sales/deals", headers=headers, params={"handovers": "true", "sort": "deliveryDate:desc"}
    ).json()
    assert newest_first["items"][0]["contractNumber"] == later.contract_number

    schema = client.get("/v1/sales/deals/grid-schema", headers=headers).json()
    fields = {field["field"]: field for field in schema["fields"]}
    for name in ("deliveryDate", "deliveryTime", "deliveryTentative"):
        assert fields[name]["sortable"] is True


def test_reconciliation_reports_a_deal_row_that_lost_its_handover(client, db_session, engine):
    contract, headers = _signed(db_session, engine)
    assert _put(client, contract.id, headers, 0, {"deliveryDate": "2027-01-15", "deliveryTime": "10:00"}).status_code == 200
    checks = reconciliation.deal_row_checks()
    assert all((contract.offer_id, contract.offer_id) not in find_rows_in_state(db_session, check) for check in checks)

    deal_id = contract.offer_id
    db_session.execute(update(SalesDeal).where(SalesDeal.id == deal_id).values(delivery_time="11:00"))
    db_session.commit()
    assert any((deal_id, deal_id) in find_rows_in_state(db_session, check) for check in checks)


def test_reconciliation_reports_a_handover_naming_no_contract(db_session):
    dealership = _dealership(db_session)
    stray = SalesContractHandover(tenant_id=dealership.id, contract_id=uuid.uuid4(), delivery_date=dt.date(2027, 1, 1))
    db_session.add(stray)
    db_session.commit()
    check = next(c for c in reconciliation.CHECKS if c.label == "sales_contract_handover names no contract of its dealership")
    assert (stray.id, stray.id) in find_rows_in_state(db_session, check)  # type: ignore[arg-type]


def test_a_cancelled_contract_hands_its_row_back_to_the_offer_without_the_handover(client, db_session, engine):
    contract, headers = _signed(db_session, engine)
    assert _put(client, contract.id, headers, 0, {"deliveryDate": "2027-01-15", "deliveryTentative": True}).status_code == 200
    response = client.post(
        f"/v1/sales/contracts/{contract.id}/cancel",
        headers={**headers, "If-Match": str(contract.version)},
        json={"reason": "Kunde tritt zurück"},
    )
    assert response.status_code == 200, response.text
    db_session.expire_all()
    deal = db_session.get(SalesDeal, contract.offer_id)
    assert deal is not None and deal.entity_type == "offer"
    assert (deal.delivery_date, deal.delivery_time, deal.delivery_tentative) == (None, None, False)
    checks = reconciliation.deal_row_checks()
    assert all((deal.id, deal.id) not in find_rows_in_state(db_session, check) for check in checks)
    # The cancelled contract keeps its handover row, and refuses a new one.
    assert _put(client, contract.id, headers, 1, {"deliveryDate": "2027-01-16"}).status_code == 409
