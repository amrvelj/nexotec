"""KAN-1331 — a trade-in entered by hand keeps the final offer the seller gives for it, and any
trade-in can be taken off the deal again.

`finalOffer` on the trade-in POST is stored as the deal's `tradeInValue` when no valuation is
attached, so «Zu bezahlen» drops by it; an attached valuation's own final offer always stands.
Another car starts without the figures of the one before. `DELETE …/trade-in` clears the whole
trade-in of a draft offer or a pending contract, re-prices the deal, frees the valuation a pending
contract carried and writes an audit row. Postgres lane.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.sales.models.contract import SalesContract
from app.sales.models.deal import SalesDeal
from app.sales.models.offer import SalesOffer
from app.sales.services.contract import cancel_contract, create_contract
from app.sales.services.trade_in import attach_trade_in_valuation
from app.valuation.models.contract_carry import ContractCarryState, ValuationContractCarry
from tests.sales.test_sales_contract_edit import (
    _contact_born_contract,
    _manual_car,
    _token,
    _valuation,
)
from tests.sales.test_sales_lifecycle_reservation import _dealership, _session_factory
from tests.sales.test_sales_offer_refinements import _offer_with_vehicle, _stock_item
from tests.sales.test_sales_trade_in_valuation_use import _trade_in_contract
from tests.sales.test_sales_trade_in_valuation_use import _valuation as _use_valuation

VIN = "WVWZZZ1KZAW133100"
OTHER_VIN = "WVWZZZ1KZAW133199"
GROSS = Decimal("18000.00")

_CLEARED = (
    "tradeInVehicleId", "tradeInLabel", "tradeInVin", "tradeInConfigurationId", "tradeInValuationId",
    "tradeInValue", "tradeInPurchasePrice",
)


@pytest.fixture(params=["offers", "contracts"])
def deal(request, db_session):
    """(API path, group, deal) of a draft offer and of a pending contract, each with a priced car."""

    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    if request.param == "contracts":
        row = _manual_car(db_session, _contact_born_contract(db_session, dealership.id, group_id), str(GROSS))
    else:
        row = _offer_with_vehicle(
            db_session, dealership.id, _stock_item(db_session, dealership.id, with_option=False), group_id=group_id
        )
    return request.param, group_id, row


class _Api:
    def __init__(self, client, kind: str, group_id: uuid.UUID, row) -> None:
        self.client, self.path = client, f"/v1/sales/{kind}/{row.id}/trade-in"
        self.headers = _token(row.tenant_id, group_id)

    def save(self, version: int, **body):
        return self.client.post(
            self.path, json={"vin": VIN, "vehicleLabel": "Opel Corsa", **body},
            headers={**self.headers, "If-Match": str(version)},
        )

    def remove(self, version: int | None):
        headers = self.headers if version is None else {**self.headers, "If-Match": str(version)}
        return self.client.delete(self.path, headers=headers)


def _ok(response):
    assert response.status_code == 200, response.text
    return response.json()


# --- the final offer of a trade-in entered by hand -----------------------------


def test_a_manual_final_offer_is_kept_and_reduces_what_the_contact_pays(client, deal):
    kind, group_id, row = deal
    gross = row.gross_price
    api = _Api(client, kind, group_id, row)

    body = _ok(api.save(row.version, finalOffer="6500.00"))

    assert (body["tradeInVin"], body["tradeInLabel"]) == (VIN, "Opel Corsa")
    assert Decimal(body["tradeInValue"]) == Decimal("6500.00")
    assert Decimal(body["payable"]) == gross - Decimal("6500.00")
    # Only the final offer: no valuation, and no purchase price for the Betrieb made out of it.
    assert body["tradeInValuationId"] is None
    assert body["tradeInPurchasePrice"] is None


def test_the_same_car_saved_again_changes_its_name_and_its_figure(client, deal):
    kind, group_id, row = deal
    gross = row.gross_price
    api = _Api(client, kind, group_id, row)
    body = _ok(api.save(row.version, finalOffer="6500.00"))

    # A caller that does not send the field (the contract before KAN-1331) changes nothing about it.
    body = _ok(api.save(body["version"], vehicleLabel="Opel Corsa 1.2"))
    assert body["tradeInLabel"] == "Opel Corsa 1.2"
    assert Decimal(body["tradeInValue"]) == Decimal("6500.00")

    body = _ok(api.save(body["version"], finalOffer="7000.00"))
    assert Decimal(body["payable"]) == gross - Decimal("7000.00")

    body = _ok(api.save(body["version"], finalOffer=None))
    assert body["tradeInValue"] is None
    assert Decimal(body["payable"]) == gross


def test_a_final_offer_of_zero_is_a_figure_and_a_negative_one_is_refused(client, deal):
    kind, group_id, row = deal
    gross = row.gross_price
    api = _Api(client, kind, group_id, row)

    assert api.save(row.version, finalOffer="-1.00").status_code == 422
    body = _ok(api.save(row.version, finalOffer="0.00"))

    assert Decimal(body["tradeInValue"]) == Decimal("0.00")
    assert Decimal(body["payable"]) == gross


def test_an_attached_valuations_final_offer_stands_over_the_typed_one(client, db_session, deal):
    kind, group_id, row = deal
    gross = row.gross_price
    valuation = _valuation(db_session, row.tenant_id, group_id, VIN, Decimal("6000.00"))
    api = _Api(client, kind, group_id, row)

    body = _ok(api.save(row.version, finalOffer="9000.00"))
    assert body["tradeInValuationId"] == str(valuation.id)
    assert Decimal(body["tradeInValue"]) == Decimal("6000.00")

    body = _ok(api.save(body["version"], finalOffer="9000.00"))
    assert Decimal(body["tradeInValue"]) == Decimal("6000.00")
    assert Decimal(body["payable"]) == gross - Decimal("6000.00")


# --- another car ----------------------------------------------------------------


def test_another_car_starts_without_the_figures_of_the_one_before(client, db_session, deal):
    kind, group_id, row = deal
    gross = row.gross_price
    _valuation(db_session, row.tenant_id, group_id, VIN, Decimal("6000.00"))
    api = _Api(client, kind, group_id, row)
    body = _ok(api.save(row.version))
    assert Decimal(body["tradeInValue"]) == Decimal("6000.00")

    body = _ok(api.save(body["version"], vin=OTHER_VIN, vehicleLabel="Fiat Panda"))

    assert (body["tradeInVin"], body["tradeInLabel"]) == (OTHER_VIN, "Fiat Panda")
    assert body["tradeInValuationId"] is None
    assert body["tradeInValue"] is None
    assert body["tradeInPurchasePrice"] is None
    assert Decimal(body["payable"]) == gross


def test_another_car_takes_the_final_offer_typed_for_it(client, deal):
    kind, group_id, row = deal
    gross = row.gross_price
    api = _Api(client, kind, group_id, row)
    body = _ok(api.save(row.version, finalOffer="6500.00"))

    body = _ok(api.save(body["version"], vin=OTHER_VIN, vehicleLabel="Fiat Panda", finalOffer="3000.00"))

    assert Decimal(body["tradeInValue"]) == Decimal("3000.00")
    assert Decimal(body["payable"]) == gross - Decimal("3000.00")


def test_a_pending_contracts_other_car_frees_the_valuation_of_the_one_before(client, db_session):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _use_valuation(db_session, dealership.id, group_id)
    contract, _item = _trade_in_contract(db_session, dealership.id, group_id, valuation)

    body = _ok(_Api(client, "contracts", group_id, contract).save(contract.version, vin=OTHER_VIN))

    assert body["tradeInValuationId"] is None
    assert _carry_states(db_session, valuation.id) == [ContractCarryState.RELEASED]


# --- taking the trade-in off ----------------------------------------------------


def _carry_states(db_session, valuation_id) -> list[ContractCarryState]:
    db_session.expire_all()
    return list(
        db_session.scalars(
            select(ValuationContractCarry.state).where(ValuationContractCarry.valuation_id == valuation_id)
        )
    )


def test_removing_a_manual_trade_in_clears_it_and_the_contact_pays_the_full_price(client, db_session, deal):
    kind, group_id, row = deal
    gross = row.gross_price
    api = _Api(client, kind, group_id, row)
    saved = _ok(api.save(row.version, finalOffer="6500.00"))

    body = _ok(api.remove(saved["version"]))

    assert {field: body[field] for field in _CLEARED} == dict.fromkeys(_CLEARED)
    assert Decimal(body["payable"]) == gross
    assert body["version"] == saved["version"] + 1
    assert {c["id"]: c["status"] for c in body["containers"]}["trade_in"] == "not_started"
    db_session.expire_all()
    [audit] = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == row.id, AuditEvent.action == "trade_in_removed")
    )
    assert audit.before == {
        "tradeInVin": VIN, "tradeInLabel": "Opel Corsa", "tradeInValue": "6500.00", "tradeInValuationId": None,
    }
    # The Sales list follows the deal's own version (the row is written by the same commit).
    projection = db_session.scalar(
        select(SalesDeal).where(SalesDeal.offer_id == row.id if kind == "offers" else SalesDeal.contract_id == row.id)
    )
    assert projection is not None


def test_removing_a_valued_trade_in_from_an_offer_leaves_the_valuation_itself(client, db_session):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    offer = _offer_with_vehicle(
        db_session, dealership.id, _stock_item(db_session, dealership.id, with_option=False), group_id=group_id
    )
    valuation = _valuation(db_session, dealership.id, group_id, VIN, Decimal("6000.00"))
    offer = attach_trade_in_valuation(db_session, deal=offer, valuation_id=valuation.id, actor_id=uuid.uuid4())
    assert offer.trade_in_value == Decimal("6000.00")
    api = _Api(client, "offers", group_id, offer)

    body = _ok(api.remove(offer.version))

    assert {field: body[field] for field in _CLEARED} == dict.fromkeys(_CLEARED)
    db_session.expire_all()
    assert (valuation.used_at, valuation.final_offer) == (None, Decimal("6000.00"))


def test_removing_the_trade_in_of_a_pending_contract_frees_its_valuation(client, db_session):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _use_valuation(db_session, dealership.id, group_id)
    contract, _item = _trade_in_contract(db_session, dealership.id, group_id, valuation)
    assert _carry_states(db_session, valuation.id) == [ContractCarryState.PENDING]

    body = _ok(_Api(client, "contracts", group_id, contract).remove(contract.version))

    assert {field: body[field] for field in _CLEARED} == dict.fromkeys(_CLEARED)
    assert _carry_states(db_session, valuation.id) == [ContractCarryState.RELEASED]


def test_removing_where_there_is_no_trade_in_changes_nothing(client, deal):
    kind, group_id, row = deal
    body = _ok(_Api(client, kind, group_id, row).remove(row.version))
    assert body["version"] == row.version


def test_a_removal_needs_the_version_and_refuses_a_stale_one(client, db_session, deal):
    kind, group_id, row = deal
    api = _Api(client, kind, group_id, row)
    before = row.version
    saved = _ok(api.save(before, finalOffer="6500.00"))

    assert api.remove(None).status_code == 400
    assert api.remove(before).status_code == 409

    db_session.expire_all()
    assert row.trade_in_vin == VIN and row.version == saved["version"]


def test_another_betrieb_finds_no_deal_to_remove_a_trade_in_from(client, db_session, deal):
    kind, group_id, row = deal
    saved = _ok(_Api(client, kind, group_id, row).save(row.version, finalOffer="6500.00"))
    other = _dealership(db_session)

    response = client.delete(
        f"/v1/sales/{kind}/{row.id}/trade-in",
        headers={**_token(other.id, uuid.uuid4()), "If-Match": str(saved["version"])},
    )

    assert response.status_code == 404


def test_an_offer_with_a_live_contract_keeps_its_trade_in(client, db_session):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _use_valuation(db_session, dealership.id, group_id)
    contract, _item = _trade_in_contract(db_session, dealership.id, group_id, valuation)
    offer = db_session.get(SalesOffer, contract.offer_id)

    response = _Api(client, "offers", group_id, offer).remove(offer.version)

    assert response.status_code == 409
    assert response.json()["error"]["details"]["reason"] == "offer_has_contract"
    db_session.expire_all()
    assert offer.trade_in_valuation_id == valuation.id


def test_a_contract_no_longer_pending_keeps_its_trade_in(client, db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    valuation = _use_valuation(db_session, dealership.id, group_id)
    contract, _item = _trade_in_contract(db_session, dealership.id, group_id, valuation)
    contract = cancel_contract(
        db_session, contract=contract, reason="Kunde tritt zurück", actor_id=uuid.uuid4(),
        session_factory=_session_factory(engine),
    )

    response = _Api(client, "contracts", group_id, contract).remove(contract.version)

    assert response.status_code == 409
    assert response.json()["error"]["details"]["reason"] == "contract_not_pending"
    db_session.expire_all()
    assert db_session.get(SalesContract, contract.id).trade_in_valuation_id == valuation.id


def test_a_contract_made_from_the_offer_carries_the_manual_final_offer(client, db_session):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    offer = _offer_with_vehicle(
        db_session, dealership.id, _stock_item(db_session, dealership.id, with_option=False), group_id=group_id
    )
    _ok(_Api(client, "offers", group_id, offer).save(offer.version, finalOffer="6500.00"))
    db_session.expire_all()

    contract = create_contract(db_session, tenant_id=dealership.id, offer=offer, actor_id=uuid.uuid4())

    assert (contract.trade_in_vin, contract.trade_in_value) == (VIN, Decimal("6500.00"))
    assert contract.payable == contract.gross_price - Decimal("6500.00")
