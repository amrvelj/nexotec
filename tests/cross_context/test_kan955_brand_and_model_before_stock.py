"""KAN-955 (Anto, 2026-12-15) — a stock car needs at least brand and model, on every way a
configuration reaches stock.

Beside Stock's own two doors (`tests/inventory/test_kan955_stock_car_names_its_model.py`):

- **A signed contract** puts its configured car, and a trade-in taken in through a valuation, into
  the pipeline. Stock's consumer cannot refuse a fact, so «Vertrag bestätigen» refuses first,
  before anything is reserved or consumed, by the configuration as it stands then. It judges and
  renames nothing: the contract is signed under the names it has, whatever its configuration names
  by then, and Stock names its cars by their configurations.
- **«Konfiguration bearbeiten»** on a car in stock: its name follows its configuration (ADR-117
  (2)), so the PATCH does not empty the brand or the model of one a stock car holds.
"""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.auth import AccessRole
from app.core.errors import UnprocessableEntityError
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.stock_item import create_stock_item
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.deal import SalesDeal
from app.sales.models.document import SalesDocument
from app.sales.models.offer import SalesOffer
from app.sales.models.version import SalesContractVersion, VersionKind
from app.sales.schemas.contract import ContractUpdate
from app.sales.schemas.offer import OfferUpdate
from app.sales.services.contract import cancel_contract, confirm_contract, create_contract, update_contract
from app.sales.services.contract_reopen import reopen_contract
from app.sales.services.offer import create_offer, update_offer
from app.sales.services.trade_in import attach_trade_in_valuation
from app.valuation.models.valuation import Valuation
from app.valuation.schemas.valuation import ValuationCreate
from app.valuation.services.valuation import create_valuation, derive_status
from app.vehicle.models.configuration import (
    ConfigurationMatchMethod,
    ConfigurationMode,
    ConfigurationSource,
    VehicleConfiguration,
)
from app.vehicle.schemas.configuration import ConfigurationCreate
from app.vehicle.services import configuration as configuration_service
from tests.configuration_test_support import MANUAL_CODED, listing_configuration_id, seed_manual_coded_lists
from tests.cross_context.test_configurator_hosts import _stock_consumes_the_confirmation
from tests.inventory.test_inventory_configuration_intake import _headers
from tests.sales.test_sales_lifecycle_reservation import _contact, _dealership, _session_factory

VIN = "WAUZZZ8K9BA000955"
ANOTHER_VIN = "WAUZZZ4M0LD000002"


def _configuration(db_session, tenant_id, mode: ConfigurationMode, *, model: str | None, vin: str | None = None):
    seed_manual_coded_lists(db_session)
    configuration = configuration_service.create_configuration(
        db_session, tenant_id=tenant_id, actor_id=uuid.uuid4(),
        data=ConfigurationCreate(
            source=ConfigurationSource.MANUAL, mode=mode, match_method=ConfigurationMatchMethod.MANUAL,
            brand_display_name="Audi", model_group_name=model, vin=vin, **MANUAL_CODED,
        ),
    )
    db_session.commit()
    return configuration


def _name_the_model(db_session, configuration: VehicleConfiguration) -> None:
    configuration.model_group_name = "A4"
    db_session.commit()


def _contract(db_session, tenant_id, group_id, *, configuration, valuation=None) -> SalesContract:
    offer = create_offer(db_session, tenant_id=tenant_id, actor_id=uuid.uuid4())
    offer = update_offer(
        db_session, offer=offer, group_id=group_id, actor_id=uuid.uuid4(),
        data=OfferUpdate(
            contact_id=_contact(db_session, group_id).id, configuration_id=configuration.id,
            manual_base_price=Decimal("52000.00"),
        ),
    )
    if valuation is not None:
        offer = attach_trade_in_valuation(db_session, deal=offer, valuation_id=valuation.id, actor_id=uuid.uuid4())
    return create_contract(db_session, tenant_id=tenant_id, offer=offer, actor_id=uuid.uuid4())


def _confirm(db_session, engine, contract, group_id):
    return confirm_contract(
        db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine)
    )


def _confirmed_events(db_session, contract) -> list[OutboxMessage]:
    return list(
        db_session.scalars(
            select(OutboxMessage).where(
                OutboxMessage.aggregate_id == contract.id, OutboxMessage.event_type == "sales.contract.confirmed"
            )
        )
    )


def _pipeline_item(db_session, contract, role: str) -> StockItem:
    return db_session.scalars(select(StockItem).where(StockItem.pipeline_ref == f"contract:{contract.id}:{role}")).one()


def _signed_version(db_session, contract) -> SalesContractVersion:
    return db_session.scalars(
        select(SalesContractVersion).where(
            SalesContractVersion.contract_id == contract.id, SalesContractVersion.kind == VersionKind.CONFIRMED
        )
    ).one()


def _assert_signed_as(db_session, contract, name: str, *, price: str, vin: str | None = None) -> None:
    """Every place that says which car was signed, and at what price."""

    db_session.refresh(contract)
    assert contract.status == ContractStatus.CONFIRMED
    assert (contract.vehicle_label, contract.configuration_label) == (name, name)
    assert contract.vehicle_snapshot["vehicleLabel"] == name
    assert contract.gross_price == Decimal(price)
    # The history compares the signed version with the contract: a frozen contract shows no change.
    signed = _signed_version(db_session, contract)
    assert (signed.vehicle_snapshot["vehicleLabel"], signed.vehicle_snapshot["vin"]) == (name, vin)
    assert Decimal(signed.pricing["grossPrice"]) == Decimal(price)
    assert db_session.scalars(select(SalesDeal).where(SalesDeal.contract_id == contract.id)).one().vehicle_label == name
    # Its document was written when it was created, and says the same: the signing prints no other.
    [document] = db_session.scalars(select(SalesDocument).where(SalesDocument.owner_id == contract.id))
    vehicle, prices = document.content_definition["blocks"][:2]
    printed = [row["value"] for row in vehicle["rows"]]
    assert name in printed and (vin is None or vin in printed)
    assert Decimal(price) in [Decimal(line["amount"]) for line in prices["lines"]]


# --- «Vertrag bestätigen» ----------------------------------------------------------------------------


def test_a_contract_on_a_configured_car_without_a_model_is_not_signed_until_it_names_one(db_session, engine):
    dealership, group_id = _dealership(db_session), uuid.uuid4()
    configuration = _configuration(db_session, dealership.id, ConfigurationMode.BUILD, model=None)
    # An offer and a contract on it are allowed: neither is a car in stock.
    contract = _contract(db_session, dealership.id, group_id, configuration=configuration)

    with pytest.raises(UnprocessableEntityError) as refused:
        _confirm(db_session, engine, contract, group_id)

    assert refused.value.details == {"reason": "configuration_needs_brand_and_model", "fields": ["modelGroupName"]}
    db_session.refresh(contract)
    assert contract.status == ContractStatus.PENDING
    assert _confirmed_events(db_session, contract) == []

    # The configuration as it stands at the signing decides, not as it was when the deal took it.
    _name_the_model(db_session, configuration)
    contract = _confirm(db_session, engine, contract, group_id)
    assert contract.status == ContractStatus.CONFIRMED
    _stock_consumes_the_confirmation(db_session, contract)
    item = _pipeline_item(db_session, contract, "manual")
    assert item.configuration_id == configuration.id
    # And it names the car in stock (ADR-117 (2)). The contract took it as «Audi» and was never told
    # of the model, so «Audi» is what was signed.
    assert (item.vehicle_label, item.configuration_label) == ("Audi A4", "Audi A4")
    _assert_signed_as(db_session, contract, "Audi", price="52000.00")


def test_a_trade_in_whose_configuration_names_no_model_holds_the_signing_too(db_session, engine):
    """A valuation takes the model typed beside a configuration without one (KAN-574), but the car
    enters stock under its configuration's name. Nothing is consumed by the refusal."""

    dealership, group_id = _dealership(db_session), uuid.uuid4()
    trade_in = _configuration(db_session, dealership.id, ConfigurationMode.RECORD, model=None, vin=VIN)
    valuation = create_valuation(
        db_session, tenant_id=dealership.id, group_id=group_id, actor_id=uuid.uuid4(),
        data=ValuationCreate(
            configuration_id=trade_in.id, vehicle_model="A4", source="manual", final_offer=Decimal("12000.00")
        ),
    )
    ordered = _configuration(db_session, dealership.id, ConfigurationMode.BUILD, model="A6")
    contract = _contract(db_session, dealership.id, group_id, configuration=ordered, valuation=valuation)
    assert contract.trade_in_configuration_id == trade_in.id

    with pytest.raises(UnprocessableEntityError) as refused:
        _confirm(db_session, engine, contract, group_id)

    assert refused.value.details == {"reason": "trade_in_needs_brand_and_model", "fields": ["modelGroupName"]}
    db_session.expire_all()
    assert derive_status(db_session.get(Valuation, valuation.id)) == "valid"
    assert _confirmed_events(db_session, contract) == []

    _name_the_model(db_session, db_session.get(VehicleConfiguration, trade_in.id))
    contract = _confirm(db_session, engine, contract, group_id)
    assert contract.status == ContractStatus.CONFIRMED
    # The trade-in enters stock as «Audi A4»; the contract keeps the «Audi» it took from the valuation.
    _stock_consumes_the_confirmation(db_session, contract)
    item = _pipeline_item(db_session, contract, "trade_in")
    assert (item.vehicle_label, item.configuration_label) == ("Audi A4", "Audi A4")
    _assert_signed_as(db_session, contract, "Audi A6", price="52000.00")
    assert contract.trade_in_label == "Audi"
    assert _signed_version(db_session, contract).trade_in["label"] == "Audi"


def test_a_car_the_contract_refused_to_take_is_not_on_the_signed_contract(client, db_session, engine):
    """The configurator saves the configuration, then hands it to the contract. Here the contract
    refuses it, its deposit being above the cheaper car's price: it stays what the buyer agreed to."""

    dealership, group_id = _dealership(db_session), uuid.uuid4()
    configuration = _configuration(db_session, dealership.id, ConfigurationMode.BUILD, model="Q8", vin=VIN)
    red = {"exteriorColour": "Rot", "exteriorColourSurcharge": "5000.00"}
    assert _patch(client, db_session, dealership.id, configuration.id, red).status_code == 200
    contract = _contract(db_session, dealership.id, group_id, configuration=configuration)
    contract = update_contract(
        db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(),
        data=ContractUpdate(deposit_amount=Decimal("55000.00")),
    )

    another_car = {"modelGroupName": "A1", "exteriorColour": None, "exteriorColourSurcharge": None, "vin": ANOTHER_VIN}
    assert _patch(client, db_session, dealership.id, configuration.id, another_car).status_code == 200
    contract_id = contract.id
    with pytest.raises(UnprocessableEntityError) as refused:
        update_contract(
            db_session, contract=db_session.get(SalesContract, contract_id), group_id=group_id, actor_id=uuid.uuid4(),
            data=ContractUpdate(configuration_id=configuration.id),
        )
    assert refused.value.details["reason"] == "deposit_above_payable"
    db_session.rollback()

    contract = _confirm(db_session, engine, db_session.get(SalesContract, contract_id), group_id)
    _assert_signed_as(db_session, contract, "Audi Q8", price="57000.00", vin=VIN)


def test_a_reopened_contract_is_signed_for_its_own_car_not_the_one_its_offer_went_on_to(client, db_session, engine):
    """Cancelled before it was signed, the contract frees its offer; the offer goes on to another car
    under the same configuration. Reopened, the contract has the car and price it had (ADR-347)."""

    dealership, group_id = _dealership(db_session), uuid.uuid4()
    configuration = _configuration(db_session, dealership.id, ConfigurationMode.BUILD, model="A3", vin=VIN)
    contract = _contract(db_session, dealership.id, group_id, configuration=configuration)
    contract = cancel_contract(
        db_session, contract=contract, actor_id=uuid.uuid4(), reason="Kunde überlegt",
        session_factory=_session_factory(engine),
    )
    contract_id, offer_id = contract.id, contract.offer_id
    another_car = {
        "modelGroupName": "Q8", "vin": ANOTHER_VIN, "stammnummer": "123.456.789", "firstRegistrationDate": "2024-05-06"
    }
    assert _patch(client, db_session, dealership.id, configuration.id, another_car).status_code == 200
    offer = update_offer(
        db_session, offer=db_session.get(SalesOffer, offer_id), group_id=group_id, actor_id=uuid.uuid4(),
        data=OfferUpdate(configuration_id=configuration.id, manual_base_price=Decimal("118000.00")),
    )
    assert (offer.vehicle_label, offer.gross_price) == ("Audi Q8", Decimal("118000.00"))

    contract = db_session.get(SalesContract, contract_id)
    contract = reopen_contract(
        db_session, contract=contract, group_id=group_id, version_seen=contract.version, actor_id=uuid.uuid4(),
        session_factory=_session_factory(engine),
    )
    contract = _confirm(db_session, engine, contract, group_id)
    _assert_signed_as(db_session, contract, "Audi A3", price="52000.00", vin=VIN)
    signed = _signed_version(db_session, contract).vehicle_snapshot
    assert (signed["stammnummer"], signed["firstRegistrationDate"]) == (None, None)


def test_a_vin_entered_with_the_missing_model_reaches_the_signed_contract(client, db_session, engine):
    """The same car, its name completed: what says which car it is still follows it (KAN-1329)."""

    dealership, group_id = _dealership(db_session), uuid.uuid4()
    configuration = _configuration(db_session, dealership.id, ConfigurationMode.BUILD, model=None)
    contract = _contract(db_session, dealership.id, group_id, configuration=configuration)
    completed = {"modelGroupName": "A4", "vin": VIN}
    assert _patch(client, db_session, dealership.id, configuration.id, completed).status_code == 200

    contract = _confirm(db_session, engine, db_session.get(SalesContract, contract.id), group_id)

    signed = _signed_version(db_session, contract).vehicle_snapshot
    assert (signed["vehicleLabel"], signed["vin"]) == ("Audi", VIN)
    paper = list(
        db_session.scalars(
            select(SalesDocument).where(SalesDocument.owner_id == contract.id).order_by(SalesDocument.version)
        )
    )[-1]
    assert VIN in [row["value"] for row in paper.content_definition["blocks"][0]["rows"]]


# --- «Konfiguration bearbeiten» ----------------------------------------------------------------------


def _patch(client, db_session, tenant_id, configuration_id, body: dict):
    db_session.expire_all()
    version = db_session.get(VehicleConfiguration, configuration_id).version
    response = client.patch(
        f"/v1/configurations/{configuration_id}", json=body,
        headers=_headers(tenant_id, AccessRole.INVENTORY, **{"If-Match": str(version)}),
    )
    db_session.expire_all()  # the request wrote on its own session
    return response


def _stock_car(db_session, tenant_id, configuration_id) -> StockItem:
    return create_stock_item(
        db_session, tenant_id=tenant_id, actor_id=None,
        data=StockItemCreate(vehicle_label="Audi A4", condition=StockItemCondition.USED, configuration_id=configuration_id),
    )


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"modelGroupName": None}, "modelGroupName"),
        ({"modelGroupName": "  "}, "modelGroupName"),
        ({"brandDisplayName": None, "modelGroupName": "A4"}, "brandDisplayName"),
    ],
)
def test_a_stock_cars_configuration_keeps_its_brand_and_model(client, db_session, body, field):
    tenant_id = uuid.uuid4()
    configuration_id = listing_configuration_id(db_session, tenant_id, brand="Audi", model="A4")
    _stock_car(db_session, tenant_id, configuration_id)

    refused = _patch(client, db_session, tenant_id, configuration_id, body)

    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["details"] == {"reason": "configuration_needs_brand_and_model", "fields": [field]}
    db_session.expire_all()
    stored = db_session.get(VehicleConfiguration, configuration_id)
    assert (stored.brand_display_name, stored.model_group_name) == ("Audi", "A4")

    # Another model is a correction, not a loss.
    changed = _patch(client, db_session, tenant_id, configuration_id, {"modelGroupName": "A5"})
    assert changed.status_code == 200, changed.text


def test_a_configuration_no_stock_car_holds_may_lose_its_model(client, db_session):
    tenant_id = uuid.uuid4()
    configuration_id = listing_configuration_id(db_session, tenant_id, brand="Audi", model="A4")

    assert _patch(client, db_session, tenant_id, configuration_id, {"modelGroupName": None}).status_code == 200


def test_an_older_stock_car_without_a_model_can_still_be_edited(client, db_session):
    """S-000001, taken in before this rule: the configurator sends the names it shows with every
    save, so the empty model it already had must not lock the rest of the configuration."""

    tenant_id = uuid.uuid4()
    configuration_id = listing_configuration_id(db_session, tenant_id, brand="Audi", model="A4")
    _stock_car(db_session, tenant_id, configuration_id)
    db_session.get(VehicleConfiguration, configuration_id).model_group_name = None
    db_session.commit()

    kept = _patch(client, db_session, tenant_id, configuration_id, {"modelGroupName": None, "notes": "Winterräder dabei"})
    assert kept.status_code == 200, kept.text
    named = _patch(client, db_session, tenant_id, configuration_id, {"modelGroupName": "A4"})
    assert named.status_code == 200, named.text
