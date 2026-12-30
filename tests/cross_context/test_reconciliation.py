"""Nightly reconciliation (P-10) — the compensating control PR-2 ships
alongside dropping the nine cross-context foreign keys. Two things to
prove: (1) each context's job finds real orphans and leaves clean data
alone, including the nullable-column false-positive trap; (2) the delete
paths those FKs used to protect are still exactly what the audit found
before this PR — none, for the five FK-target entities.
"""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import update

from app.contact import reconciliation as contact_reconciliation
from app.contact.models.contact import Contact
from app.contact.models.vehicle_party import VehicleParty, VehiclePartyRole
from app.core.auth import AccessRole, create_access_token
from app.core.reconciliation import ReconciliationAlarm
from app.core.reconciliation_model import ReconciliationRun
from app.integration import reconciliation as integration_reconciliation
from app.integration.models.provider import IntegrationProvider
from app.inventory import reconciliation as inventory_reconciliation
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.public import reserve_for_contract
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.stock_item import create_stock_item
from app.platform import reconciliation as platform_reconciliation
from app.platform.identity.services.actor_reference import ACTOR_COLUMNS
from app.platform.organisation.models.dealership import Dealership
from app.platform.reconciliation import ACTOR_TABLES
from app.reconciliation_runner import MultiContextReconciliationAlarm, run_all
from app.sales import reconciliation as sales_reconciliation
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.deal import SalesDeal, SalesNumberSequence
from app.sales.models.document import DocumentOwnerType, SalesDocument
from app.sales.models.line_item import LineItemKind, SalesLineItem
from app.sales.models.offer import SalesOffer
from app.sales.models.stock_item_purchase import SalesStockItemPurchase
from app.valuation import reconciliation as valuation_reconciliation
from app.valuation.models.valuation import Valuation, ValuationSource
from app.valuation.public import consume_valuation_for_contract
from app.valuation.schemas.valuation import ValuationCreate
from app.valuation.services.valuation import create_valuation
from app.vehicle import reconciliation as vehicle_reconciliation
from app.vehicle.models.catalogue import Brand
from app.vehicle.models.configuration import ConfigurationMatchMethod, ConfigurationMode, ConfigurationSource
from app.vehicle.models.plate import VehiclePlate
from app.vehicle.models.vehicle_history import CustodyEventType, VehicleCustodyEvent
from app.vehicle.schemas.configuration import ConfigurationCreate
from app.vehicle.services.configuration import create_configuration
from app.vehicle.services.list_values import refresh_list_rows
from tests.configuration_test_support import MANUAL_CODED, seed_manual_coded_lists
from tests.dealership_support import valid_uid
from tests.number_range_support import contract_number, offer_number
from tests.token_support import dealer_group_of
from tests.vin_support import unique_vin

VALID_ADDRESS = {
    "street": "Bahnhofstrasse",
    "houseNumber": "1",
    "postalCode": "8001",
    "locality": "Zürich",
    "canton": "ZH",
}


# This file specifically exercises cross-context FK integrity (P-10), so a
# contact's group_id must point at a REAL dealer_group row — the
# uuid5-derived shadow value other test files use for mere token-to-token
# consistency would itself register as an orphan here. _create_dealer
# populates this cache with the real dealerGroupId every dealer it creates
# actually got; _token() consults it before falling back to the derived
# value for tenant_ids this file never created a dealer for.
_REAL_GROUP_IDS: dict[str, str] = {}


def _token(
    role: AccessRole | None = None,
    tenant_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    *,
    is_dealer_manager: bool = False,
) -> str:
    _tid = tenant_id or uuid.uuid4()
    real_group_id = _REAL_GROUP_IDS.get(str(_tid))
    return create_access_token(
        user_id=user_id or uuid.uuid4(),
        tenant_id=_tid,
        group_id=uuid.UUID(real_group_id) if real_group_id else dealer_group_of(str(_tid)),
        roles=frozenset({role}) if role is not None else frozenset(),
        is_dealer_manager=is_dealer_manager,
    )


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_dealer(client) -> str:
    token = _token(AccessRole.PLATFORM_ADMIN)
    payload = {
        "legalName": "Garage Musterbetrieb AG",
        "franchiseType": "independent",
        "address": VALID_ADDRESS,
        "phone": "+41441234567",
        "uid": valid_uid(),
    }
    response = client.post("/v1/dealerships", json=payload, headers=_bearer(token))
    assert response.status_code == 201, response.text
    body = response.json()
    _REAL_GROUP_IDS[body["id"]] = body["dealerGroupId"]
    return body["id"]


def _create_user(client, dealer_id: str, **overrides) -> dict:
    admin_token = _token(AccessRole.PLATFORM_ADMIN)
    payload = {
        "firstName": "Sam",
        "lastName": "Sales",
        "email": f"sam-{uuid.uuid4().hex[:8]}@example.ch",
        "role": "sales",
        "accessRoles": ["sales"],
        "isDealerManager": False,
        "authIdentityId": f"stub-sub-{uuid.uuid4()}",
    }
    payload.update(overrides)
    response = client.post(f"/v1/dealerships/{dealer_id}/users", json=payload, headers=_bearer(admin_token))
    assert response.status_code == 201, response.text
    return response.json()


def _real_actor(client, dealer_id: str) -> uuid.UUID:
    """KAN-243 — every created_by/updated_by is reconciled against user.id,
    so a row written through the API must be written by a user that exists."""

    return uuid.UUID(_create_user(client, dealer_id)["id"])


def _make_platform_actors_real(db_session, user_id: uuid.UUID) -> None:
    """KAN-318 — platform's own actor columns are reconciled too. The
    platform_admin tokens this file mints carry a random subject (there is
    no staff User row to mint one for), so every dealership and user
    _create_dealer / _create_user write through the API names no user —
    which production never does: every token there is minted for a User
    row. Stamping a real user gives the test data the shape production
    data has, before a test runs the platform job."""

    for model in ACTOR_TABLES:
        # Every actor column the platform job checks (KAN-196 added
        # auth_event.actor_id: creating a user through the API records the
        # invitation with the token's subject as its actor).
        columns = [getattr(model, name) for name in ACTOR_COLUMNS if hasattr(model, name)]
        for column in columns:
            db_session.execute(update(model).where(column.is_not(None)).values({column.key: user_id}))
    db_session.commit()


def _create_contact(client, dealer_id: str, **overrides) -> dict:
    token = _token(is_dealer_manager=True, tenant_id=uuid.UUID(dealer_id), user_id=_real_actor(client, dealer_id))
    payload = {
        "firstName": "Anna",
        "lastName": "Muster",
        "language": "de",
        "emails": [{"emailType": "personal", "emailAddress": f"anna-{uuid.uuid4().hex[:8]}@example.ch"}],
    }
    payload.update(overrides)
    response = client.post("/v1/contacts", json=payload, headers=_bearer(token))
    assert response.status_code == 201, response.text
    return response.json()


def _random_vin() -> str:
    import random

    alphabet = "ABCDEFGHJKLMNPRSTUVWXYZ0123456789"
    return "".join(random.choices(alphabet, k=17))


def _create_vehicle(client, dealer_id: str) -> dict:
    """A vehicle-mdm record (the legacy `POST /v1/vehicles` went with KAN-79)."""

    token = _token(is_dealer_manager=True, tenant_id=uuid.UUID(dealer_id), user_id=_real_actor(client, dealer_id))
    response = client.post("/v1/vehicle-mdm", json={"vin": _random_vin()}, headers=_bearer(token))
    assert response.status_code in (200, 201), response.text
    return response.json()["vehicle"]


# --- clean data: every job finds nothing ------------------------------------------


def _create_vehicle_mdm(db_session) -> uuid.UUID:
    """WP-5 PR-2: a VehicleParty now references vehicle_mdm, not the legacy
    `vehicle` table — seeded via the service on the same db_session the
    reconciliation job runs against."""

    from app.vehicle.services.vehicle_mdm import create_or_get_vehicle_mdm

    vehicle, _ = create_or_get_vehicle_mdm(db_session, vin=_random_vin(), catalogue_variant_id=None)
    db_session.commit()
    return vehicle.id


def test_contact_reconciliation_clean_data_finds_zero_orphans(client, db_session):
    dealer_id = _create_dealer(client)
    contact = _create_contact(client, dealer_id)
    vehicle_mdm_id = _create_vehicle_mdm(db_session)
    db_session.add(
        VehicleParty(
            vehicle_id=vehicle_mdm_id, contact_id=uuid.UUID(contact["id"]), role=VehiclePartyRole.OWNER
        )
    )
    db_session.commit()
    db_session.expire_all()

    run = contact_reconciliation.run(db_session)

    assert run.orphans_found == 0
    assert run.checks_run == len(contact_reconciliation.CHECKS)
    assert run.finished_at is not None


def test_vehicle_reconciliation_clean_data_finds_zero_orphans(client, db_session):
    dealer_id = _create_dealer(client)
    _create_vehicle(client, dealer_id)
    db_session.expire_all()

    run = vehicle_reconciliation.run(db_session)

    assert run.orphans_found == 0
    assert run.checks_run == len(vehicle_reconciliation.CHECKS)


def test_sales_reconciliation_clean_data_finds_zero_orphans(client, db_session):
    dealer_id = _create_dealer(client)
    user = _create_user(client, dealer_id)
    contact = _create_contact(client, dealer_id)
    _create_vehicle(client, dealer_id)
    token = _token(is_dealer_manager=True, tenant_id=uuid.UUID(dealer_id), user_id=uuid.UUID(user["id"]))
    offer = client.post("/v1/sales/offers", headers=_bearer(token))
    assert offer.status_code == 201, offer.text
    patched = client.patch(
        f"/v1/sales/offers/{offer.json()['id']}",
        json={"contactId": contact["id"]},
        headers={**_bearer(token), "If-Match": str(offer.json()["version"])},
    )
    assert patched.status_code == 200, patched.text
    db_session.expire_all()

    run = sales_reconciliation.run(db_session)

    assert run.orphans_found == 0
    assert run.checks_run == len(sales_reconciliation.CHECKS)


# --- seeded orphans: each job catches its own kind of dangling reference ----------


def test_contact_reconciliation_detects_orphaned_vehicle_party(client, db_session):
    dealer_id = _create_dealer(client)
    contact = _create_contact(client, dealer_id)
    dangling_vehicle_id = uuid.uuid4()
    db_session.add(
        VehicleParty(vehicle_id=dangling_vehicle_id, contact_id=uuid.UUID(contact["id"]), role=VehiclePartyRole.OWNER)
    )
    db_session.commit()
    db_session.expire_all()

    with pytest.raises(ReconciliationAlarm) as exc_info:
        contact_reconciliation.run(db_session)

    alarm = exc_info.value
    assert alarm.run.orphans_found == 1
    assert alarm.orphans[0].check_label == "vehicle_party.vehicle_id -> vehicle_mdm.id"
    assert alarm.orphans[0].dangling_value == dangling_vehicle_id

    # The finding survives the raise — persisted before the alarm, not lost with it.
    db_session.expire_all()
    persisted = db_session.get(ReconciliationRun, alarm.run.id)
    assert persisted is not None
    assert persisted.orphans_found == 1


def test_contact_reconciliation_detects_orphaned_group_id(client, db_session):
    dealer_id = _create_dealer(client)
    contact = _create_contact(client, dealer_id)
    db_session.expire_all()

    row = db_session.get(Contact, uuid.UUID(contact["id"]))
    row.group_id = uuid.uuid4()
    db_session.commit()
    db_session.expire_all()

    with pytest.raises(ReconciliationAlarm) as exc_info:
        contact_reconciliation.run(db_session)

    assert exc_info.value.run.orphans_found == 1
    assert exc_info.value.orphans[0].check_label == "contact.group_id -> dealer_group.id"


def test_vehicle_reconciliation_detects_orphaned_custody_event_partner(client, db_session):
    dealer_id = _create_dealer(client)
    vehicle = _create_vehicle(client, dealer_id)
    db_session.add(
        VehicleCustodyEvent(
            vehicle_id=uuid.UUID(vehicle["id"]),
            partner_id=uuid.uuid4(),
            event_type=CustodyEventType.ACQUIRED,
            event_date=dt.datetime.now(dt.UTC),
        )
    )
    db_session.commit()
    db_session.expire_all()

    with pytest.raises(ReconciliationAlarm) as exc_info:
        vehicle_reconciliation.run(db_session)

    assert exc_info.value.run.orphans_found == 1
    assert exc_info.value.orphans[0].check_label == "vehicle_mdm_custody_event.partner_id -> dealership.id"


def _plate_in_the_register(db_session, dealer_id: str):
    """KAN-467: a plate recorded through the register's own service, in the
    group of the Betrieb that recorded it."""

    from app.vehicle.services.plate import record_plate
    from app.vehicle.services.vehicle_mdm import create_vehicle_mdm

    dealership = db_session.get(Dealership, uuid.UUID(dealer_id))
    car = create_vehicle_mdm(db_session, vin=_random_vin(), catalogue_variant_id=None)
    row = record_plate(
        db_session, vehicle_id=car.id, group_id=dealership.dealer_group_id, recording_tenant_id=dealership.id,
        actor_id=None, plate="ZH 123456", canton="ZH", valid_from=dt.date(2024, 1, 1),
    )
    db_session.commit()
    return row


def test_vehicle_reconciliation_accepts_a_plate_in_its_recording_betriebs_group(client, db_session):
    _plate_in_the_register(db_session, _create_dealer(client))
    db_session.expire_all()

    run = vehicle_reconciliation.run(db_session)

    assert run.orphans_found == 0


def test_vehicle_reconciliation_reports_a_plate_in_a_group_that_does_not_exist(client, db_session):
    """KAN-467 (rule 10): the register a plate is kept in is a dealer group;
    a group_id naming none is an orphan, and a group other than the recording
    Betrieb's names the wrong register."""

    row = _plate_in_the_register(db_session, _create_dealer(client))
    db_session.execute(update(VehiclePlate).where(VehiclePlate.id == row.id).values(group_id=uuid.uuid4()))
    refresh_list_rows(db_session, [row.vehicle_id])  # the register alone is wrong, not the list's copy (KAN-1112)
    db_session.commit()
    db_session.expire_all()

    with pytest.raises(ReconciliationAlarm) as exc_info:
        vehicle_reconciliation.run(db_session)

    assert sorted(orphan.check_label for orphan in exc_info.value.orphans) == [
        "vehicle_plate kept in a group that is not its recording business's",
        "vehicle_plate.group_id -> dealer_group.id",
    ]


def test_sales_reconciliation_detects_a_purchase_replica_for_a_stock_item_that_does_not_exist(client, db_session):
    """KAN-100 — Sales' replica of Stock's purchase fact names a stock item
    by plain GUID (rule 2); nothing in the database stops it dangling."""

    dealer_id = _create_dealer(client)
    db_session.add(
        SalesStockItemPurchase(tenant_id=uuid.UUID(dealer_id), stock_item_id=uuid.uuid4(), source_event_id=uuid.uuid4())
    )
    db_session.commit()

    with pytest.raises(ReconciliationAlarm) as exc_info:
        sales_reconciliation.run(db_session)

    assert exc_info.value.run.orphans_found == 1
    assert exc_info.value.orphans[0].check_label == "sales_stock_item_purchase.stock_item_id -> stock_item.id"


def _stock_item(db_session, dealer_id):
    return create_stock_item(
        db_session, tenant_id=uuid.UUID(dealer_id),
        data=StockItemCreate(vehicle_label="Seat Leon", condition=StockItemCondition.USED, vin=_random_vin()),
        actor_id=None,
    )


def _invoiceable_stock_item(db_session, dealer_id, *, hours_ago):
    """A stock item Stock holds as purchased, last touched `hours_ago`."""

    item = _stock_item(db_session, dealer_id)
    db_session.execute(
        update(StockItem)
        .where(StockItem.id == item.id)
        .values(is_invoiceable=True, updated_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=hours_ago))
    )
    db_session.commit()
    return item


def test_sales_reconciliation_detects_a_purchase_sales_never_learned_of(client, db_session):
    """KAN-100 — e.g. a trade-in the (since deleted) legacy import migrated
    before it wrote the replica, or an event never published: Stock says
    purchased, Sales cannot invoice, and only reconciliation can tell."""

    dealer_id = _create_dealer(client)
    item = _invoiceable_stock_item(db_session, dealer_id, hours_ago=2)

    with pytest.raises(ReconciliationAlarm) as exc_info:
        sales_reconciliation.run(db_session)

    assert exc_info.value.run.orphans_found == 1
    orphan = exc_info.value.orphans[0]
    assert orphan.check_label == "stock item purchased in Stock with no purchase replica in its dealership"
    assert (orphan.source_table, orphan.source_row_id) == ("stock_item", item.id)


def test_sales_reconciliation_leaves_a_purchase_still_within_outbox_lag_alone(client, db_session):
    dealer_id = _create_dealer(client)
    _invoiceable_stock_item(db_session, dealer_id, hours_ago=0)

    assert sales_reconciliation.run(db_session).orphans_found == 0


def test_sales_reconciliation_accepts_a_mirrored_purchase(client, db_session):
    dealer_id = _create_dealer(client)
    item = _invoiceable_stock_item(db_session, dealer_id, hours_ago=2)
    db_session.add(SalesStockItemPurchase(tenant_id=uuid.UUID(dealer_id), stock_item_id=item.id, source_event_id=None))
    db_session.commit()

    assert sales_reconciliation.run(db_session).orphans_found == 0


def _manual_contract(db_session, dealer_id, *, signed_hours_ago, stock_item_id=None):
    contract = SalesContract(
        tenant_id=uuid.UUID(dealer_id), vehicle_source="manual",
        contract_number=contract_number(db_session, uuid.UUID(dealer_id)),
        vehicle_label="Volkswagen ID.4 Pro", status=ContractStatus.CONFIRMED, stock_item_id=stock_item_id,
        signed_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=signed_hours_ago),
    )
    db_session.add(contract)
    db_session.commit()
    return contract


def test_sales_reconciliation_detects_a_manual_configuration_never_linked(client, db_session):
    """KAN-144 — the link arrives on inventory.stock_item.added within outbox
    lag; a confirmed manual contract still unlinked after that can never be
    invoiced (a lost event, or one confirmed before KAN-144 — KAN-159)."""

    dealer_id = _create_dealer(client)
    contract = _manual_contract(db_session, dealer_id, signed_hours_ago=2)

    with pytest.raises(ReconciliationAlarm) as exc_info:
        sales_reconciliation.run(db_session)

    assert exc_info.value.run.orphans_found == 1
    orphan = exc_info.value.orphans[0]
    assert orphan.check_label == "confirmed manual configuration with no pipeline stock item"
    assert (orphan.source_table, orphan.source_row_id, orphan.dangling_value) == ("sales_contract", contract.id, contract.id)


def test_sales_reconciliation_leaves_a_fresh_or_linked_manual_contract_alone(client, db_session):
    dealer_id = _create_dealer(client)
    _manual_contract(db_session, dealer_id, signed_hours_ago=0)
    item = _invoiceable_stock_item(db_session, dealer_id, hours_ago=0)
    _manual_contract(db_session, dealer_id, signed_hours_ago=2, stock_item_id=item.id)

    assert sales_reconciliation.run(db_session).orphans_found == 0


def test_sales_reconciliation_detects_a_purchase_recorded_for_another_dealership(client, db_session):
    """KAN-145 — SalesContract.is_invoiceable matches the replica on tenant
    as well as item, so a replica filed under another dealership leaves the
    car un-invoiceable where it was bought, and claims a purchase the other
    dealership never made. Both rows are findings."""

    dealer_id = _create_dealer(client)
    other_dealer_id = _create_dealer(client)
    item = _invoiceable_stock_item(db_session, dealer_id, hours_ago=2)
    replica = SalesStockItemPurchase(tenant_id=uuid.UUID(other_dealer_id), stock_item_id=item.id, source_event_id=None)
    db_session.add(replica)
    db_session.commit()

    with pytest.raises(ReconciliationAlarm) as exc_info:
        sales_reconciliation.run(db_session)

    assert sorted((o.check_label, o.source_table, o.source_row_id) for o in exc_info.value.orphans) == [
        ("purchase replica whose stock item is not purchased in Stock for its dealership",
         "sales_stock_item_purchase", replica.id),
        ("stock item purchased in Stock with no purchase replica in its dealership", "stock_item", item.id),
    ]


def test_sales_reconciliation_detects_a_purchase_stock_never_recorded(client, db_session):
    """KAN-145 — a replica (written by a script, say) for a car Stock does not
    hold as purchased: Sales would let it be invoiced before the dealership
    has bought it."""

    dealer_id = _create_dealer(client)
    item = _stock_item(db_session, dealer_id)
    replica = SalesStockItemPurchase(tenant_id=uuid.UUID(dealer_id), stock_item_id=item.id, source_event_id=None)
    db_session.add(replica)
    db_session.commit()

    with pytest.raises(ReconciliationAlarm) as exc_info:
        sales_reconciliation.run(db_session)

    assert exc_info.value.run.orphans_found == 1
    orphan = exc_info.value.orphans[0]
    assert orphan.check_label == "purchase replica whose stock item is not purchased in Stock for its dealership"
    assert (orphan.source_table, orphan.source_row_id, orphan.dangling_value) == (
        "sales_stock_item_purchase", replica.id, replica.id,
    )


def _offer(db_session, dealer_id, **columns):
    # From the Betrieb's range, as every offer's: the run also checks the number (KAN-1335).
    tenant_id = columns.get("tenant_id", uuid.UUID(dealer_id))
    offer = SalesOffer(tenant_id=tenant_id, offer_number=offer_number(db_session, tenant_id))
    for name, value in columns.items():
        setattr(offer, name, value)
    db_session.add(offer)
    db_session.commit()
    return offer


def _contract(db_session, dealer_id, **columns):
    tenant_id = columns.get("tenant_id", uuid.UUID(dealer_id))
    contract = SalesContract(tenant_id=tenant_id, contract_number=contract_number(db_session, tenant_id))
    for name, value in columns.items():
        setattr(contract, name, value)
    db_session.add(contract)
    db_session.commit()
    return contract


def _deal(db_session, dealer_id, **columns):
    deal = SalesDeal(tenant_id=uuid.UUID(dealer_id), entity_type="offer", number=f"O-{uuid.uuid4().hex[:6]}", status="draft")
    for name, value in columns.items():
        setattr(deal, name, value)
    db_session.add(deal)
    db_session.commit()
    return deal


def _line_item(db_session, dealer_id, **columns):
    # offer_id is Sales' own id (out of KAN-243's scope), so any value does.
    line = SalesLineItem(
        tenant_id=uuid.UUID(dealer_id), offer_id=uuid.uuid4(), kind=LineItemKind.ACCESSORY, code="ACC",
        label="Winterräder", unit_price=Decimal("1200.00"),
    )
    for name, value in columns.items():
        setattr(line, name, value)
    db_session.add(line)
    db_session.commit()
    return line


def _document(db_session, dealer_id, **columns):
    document = SalesDocument(
        tenant_id=uuid.UUID(dealer_id), owner_type=DocumentOwnerType.OFFER, owner_id=uuid.uuid4(), version=1,
        correspondence_language="de", content_definition={}, rendered_at=dt.datetime.now(dt.UTC),
    )
    for name, value in columns.items():
        setattr(document, name, value)
    db_session.add(document)
    db_session.commit()
    return document


@pytest.mark.parametrize(
    ("seed", "column", "label", "extra"),
    [
        (_offer, "tenant_id", "sales_offer.tenant_id -> dealership.id", {}),
        (_offer, "created_by", "sales_offer.created_by -> user.id", {}),
        (_offer, "updated_by", "sales_offer.updated_by -> user.id", {}),
        (_offer, "contact_id", "sales_offer.contact_id -> contact.id", {}),
        (_offer, "stock_item_id", "sales_offer.stock_item_id -> stock_item.id", {}),
        (_offer, "configuration_id", "sales_offer.configuration_id -> vehicle_configuration.id", {}),
        (_offer, "trade_in_vehicle_id", "sales_offer.trade_in_vehicle_id -> vehicle_mdm.id", {}),
        (
            _offer, "trade_in_configuration_id", "sales_offer.trade_in_configuration_id -> vehicle_configuration.id", {},
        ),
        (_offer, "trade_in_valuation_id", "sales_offer.trade_in_valuation_id -> valuation.id", {}),
        (_contract, "tenant_id", "sales_contract.tenant_id -> dealership.id", {}),
        (_contract, "created_by", "sales_contract.created_by -> user.id", {}),
        (_contract, "updated_by", "sales_contract.updated_by -> user.id", {}),
        (_contract, "contact_id", "sales_contract.contact_id -> contact.id", {}),
        (_contract, "stock_item_id", "sales_contract.stock_item_id -> stock_item.id", {}),
        (_contract, "configuration_id", "sales_contract.configuration_id -> vehicle_configuration.id", {}),
        (_contract, "trade_in_vehicle_id", "sales_contract.trade_in_vehicle_id -> vehicle_mdm.id", {}),
        (
            _contract, "trade_in_configuration_id",
            "sales_contract.trade_in_configuration_id -> vehicle_configuration.id", {},
        ),
        (_contract, "trade_in_valuation_id", "sales_contract.trade_in_valuation_id -> valuation.id", {}),
        (
            _contract, "reservation_id", "sales_contract.reservation_id -> stock_item.active_reservation_id",
            {"status": ContractStatus.CONFIRMED, "signed_at": dt.datetime.now(dt.UTC)},
        ),
        # --- KAN-243: the other Sales tables ---
        (_deal, "tenant_id", "sales_deal.tenant_id -> dealership.id", {}),
        (_deal, "contact_id", "sales_deal.contact_id -> contact.id", {}),
        (_deal, "created_by", "sales_deal.created_by -> user.id", {}),
        (_deal, "updated_by", "sales_deal.updated_by -> user.id", {}),
        (_line_item, "tenant_id", "sales_line_item.tenant_id -> dealership.id", {}),
        (_line_item, "created_by", "sales_line_item.created_by -> user.id", {}),
        (_line_item, "updated_by", "sales_line_item.updated_by -> user.id", {}),
        (_document, "tenant_id", "sales_document.tenant_id -> dealership.id", {}),
        (_document, "rendered_by", "sales_document.rendered_by -> user.id", {}),
        (_document, "location_id", "sales_document.location_id -> location.id", {}),
        (_document, "created_by", "sales_document.created_by -> user.id", {}),
        (_document, "updated_by", "sales_document.updated_by -> user.id", {}),
    ],
)
def test_sales_reconciliation_detects_each_dangling_offer_and_contract_reference(
    client, db_session, seed, column, label, extra
):
    """KAN-145 — every cross-context id on sales_offer and sales_contract is
    a plain GUID (rule 2); only reconciliation can tell when one dangles."""

    dealer_id = _create_dealer(client)
    dangling = uuid.uuid4()
    row = seed(db_session, dealer_id, **{column: dangling}, **extra)

    with pytest.raises(ReconciliationAlarm) as exc_info:
        sales_reconciliation.run(db_session)

    assert [(o.check_label, o.source_row_id, o.dangling_value) for o in exc_info.value.orphans] == [
        (label, row.id, dangling)
    ]


def test_sales_reconciliation_accepts_offers_and_contracts_whose_references_resolve(client, db_session):
    """The clean side of KAN-145: real references, absent (null) ones, a
    confirmed contract whose car is still held for it, and a cancelled
    contract that keeps the id of the hold it released."""

    dealer_id = _create_dealer(client)
    user_id = uuid.UUID(_create_user(client, dealer_id)["id"])
    contact_id = uuid.UUID(_create_contact(client, dealer_id)["id"])
    trade_in_vehicle_id = _create_vehicle_mdm(db_session)
    valuation = create_valuation(
        db_session, tenant_id=uuid.UUID(dealer_id), group_id=uuid.UUID(_REAL_GROUP_IDS[dealer_id]), actor_id=None,
        data=ValuationCreate(vin=unique_vin(), vehicle_make="VW", vehicle_model="Golf", source=ValuationSource.MANUAL, final_offer=Decimal("2500.00")),
    )
    db_session.commit()
    held_item = _stock_item(db_session, dealer_id)
    released_item = _stock_item(db_session, dealer_id)
    references = {
        "created_by": user_id, "updated_by": user_id, "contact_id": contact_id,
        "trade_in_vehicle_id": trade_in_vehicle_id, "trade_in_valuation_id": valuation.id,
    }

    _offer(db_session, dealer_id)
    _offer(db_session, dealer_id, stock_item_id=held_item.id, **references)
    confirmed = _contract(
        db_session, dealer_id, status=ContractStatus.CONFIRMED, signed_at=dt.datetime.now(dt.UTC),
        vehicle_source="stock", stock_item_id=held_item.id, **references,
    )
    # What confirmation does: stamp the trade-in valuation used (KAN-101),
    # then hold the car for the contract.
    consume_valuation_for_contract(
        db_session, tenant_id=uuid.UUID(dealer_id), valuation_id=valuation.id,
        contract_id=confirmed.id, contract_label=confirmed.contract_number, actor_id=user_id,
    )
    held = reserve_for_contract(
        db_session, tenant_id=uuid.UUID(dealer_id), stock_item_id=held_item.id, contract_id=confirmed.id,
        idempotency_key=f"test:{confirmed.id}",
    )
    confirmed.reservation_id = uuid.UUID(held["reservationId"])
    db_session.commit()
    _contract(
        db_session, dealer_id, status=ContractStatus.CANCELLED, vehicle_source="stock",
        stock_item_id=released_item.id, reservation_id=uuid.uuid4(),
    )
    # KAN-243's tables, with every cross-context id real or absent.
    actors = {"created_by": user_id, "updated_by": user_id}
    _deal(db_session, dealer_id, contact_id=contact_id, **actors)
    _deal(db_session, dealer_id)
    _line_item(db_session, dealer_id, **actors)
    _document(db_session, dealer_id, rendered_by=user_id, **actors)
    _document(db_session, dealer_id)
    db_session.add(SalesNumberSequence(tenant_id=uuid.UUID(dealer_id), series="contract", next_value=2))
    db_session.commit()

    run = sales_reconciliation.run(db_session)

    assert run.orphans_found == 0


def test_sales_reconciliation_detects_a_number_sequence_of_no_dealership(client, db_session):
    """KAN-243 — sales_number_sequence is keyed by (tenant_id, series); the
    finding names the row by its tenant_id, the one id column it has."""

    dangling = uuid.uuid4()
    db_session.add(SalesNumberSequence(tenant_id=dangling, series="contract", next_value=1))
    db_session.commit()

    with pytest.raises(ReconciliationAlarm) as exc_info:
        sales_reconciliation.run(db_session)

    assert [(o.check_label, o.source_row_id, o.dangling_value) for o in exc_info.value.orphans] == [
        ("sales_number_sequence.tenant_id -> dealership.id", dangling, dangling)
    ]


def test_sales_reconciliation_detects_a_purchase_replica_of_no_dealership(client, db_session):
    """KAN-243 — a replica filed under a dealership that does not exist. Its
    item is purchased in Stock for a real dealership, so KAN-145's tenant
    match reports it as well: two defects, two findings."""

    dealer_id = _create_dealer(client)
    item = _invoiceable_stock_item(db_session, dealer_id, hours_ago=0)
    dangling = uuid.uuid4()
    replica = SalesStockItemPurchase(tenant_id=dangling, stock_item_id=item.id, source_event_id=None)
    db_session.add(replica)
    db_session.commit()

    with pytest.raises(ReconciliationAlarm) as exc_info:
        sales_reconciliation.run(db_session)

    assert sorted((o.check_label, o.source_row_id, o.dangling_value) for o in exc_info.value.orphans) == [
        ("purchase replica whose stock item is not purchased in Stock for its dealership", replica.id, replica.id),
        ("sales_stock_item_purchase.tenant_id -> dealership.id", replica.id, dangling),
    ]


# --- KAN-243: created_by / updated_by name a real user, in every context ----------


def _contact_row(client, db_session, dealer_id):
    contact = _create_contact(client, dealer_id)
    return contact_reconciliation, Contact, uuid.UUID(contact["id"])


def _stock_item_row(client, db_session, dealer_id):
    return inventory_reconciliation, StockItem, _stock_item(db_session, dealer_id).id


def _valuation_row(client, db_session, dealer_id):
    valuation = create_valuation(
        db_session, tenant_id=uuid.UUID(dealer_id), group_id=uuid.UUID(_REAL_GROUP_IDS[dealer_id]), actor_id=None,
        data=ValuationCreate(vin=unique_vin(), vehicle_make="VW", vehicle_model="Golf", source=ValuationSource.MANUAL, final_offer=Decimal("2500.00")),
    )
    db_session.commit()
    return valuation_reconciliation, Valuation, valuation.id


def _brand_row(client, db_session, dealer_id):
    brand = Brand(code=f"b-{uuid.uuid4().hex[:8]}", display_name="Subaru")
    db_session.add(brand)
    db_session.commit()
    return vehicle_reconciliation, Brand, brand.id


def _provider_row(client, db_session, dealer_id):
    provider = IntegrationProvider(
        provider_code=f"p-{uuid.uuid4().hex[:8]}", category="vehicle_data", display_name="Test", auth_type="none",
    )
    db_session.add(provider)
    db_session.commit()
    return integration_reconciliation, IntegrationProvider, provider.id


def _sales_deal_row(client, db_session, dealer_id):
    return sales_reconciliation, SalesDeal, _deal(db_session, dealer_id).id


def _dealership_row(client, db_session, dealer_id):
    # KAN-318: a dealership of its own, so the row under test is not the one
    # every other platform row hangs off; every platform row written so far
    # (by a random-subject token, see _make_platform_actors_real) then
    # names a real user, so the only findings are the ones the test plants.
    new_dealer_id = _create_dealer(client)
    _make_platform_actors_real(db_session, _real_actor(client, new_dealer_id))
    return platform_reconciliation, Dealership, uuid.UUID(new_dealer_id)


_ACTOR_ROW_SEEDS = [
    _contact_row, _stock_item_row, _valuation_row, _brand_row, _provider_row, _sales_deal_row, _dealership_row,
]


@pytest.mark.parametrize("seed", _ACTOR_ROW_SEEDS, ids=lambda seed: seed.__name__)
def test_reconciliation_detects_a_created_by_or_updated_by_naming_no_user(client, db_session, seed):
    """KAN-243 (Anto, 2026-10-12: check created_by/updated_by everywhere) — the
    user who wrote the row is a plain GUID into platform (rule 2)."""

    dealer_id = _create_dealer(client)
    job, model, row_id = seed(client, db_session, dealer_id)
    created_by, updated_by = uuid.uuid4(), uuid.uuid4()
    db_session.execute(update(model).where(model.id == row_id).values(created_by=created_by, updated_by=updated_by))
    db_session.commit()

    with pytest.raises(ReconciliationAlarm) as exc_info:
        job.run(db_session)

    table = model.__tablename__
    assert sorted((o.check_label, o.source_row_id, o.dangling_value) for o in exc_info.value.orphans) == sorted([
        (f"{table}.created_by -> user.id", row_id, created_by),
        (f"{table}.updated_by -> user.id", row_id, updated_by),
    ])


@pytest.mark.parametrize("seed", _ACTOR_ROW_SEEDS, ids=lambda seed: seed.__name__)
def test_reconciliation_accepts_a_real_user_and_a_null_actor(client, db_session, seed):
    """The clean side: a real user, and null — a system write or a legacy
    row — which names nobody and is never an orphan."""

    dealer_id = _create_dealer(client)
    user_id = _real_actor(client, dealer_id)
    job, model, row_id = seed(client, db_session, dealer_id)
    _, _, null_row_id = seed(client, db_session, dealer_id)
    db_session.execute(update(model).where(model.id == row_id).values(created_by=user_id, updated_by=user_id))
    db_session.execute(update(model).where(model.id == null_row_id).values(created_by=None, updated_by=None))
    db_session.commit()

    assert job.run(db_session).orphans_found == 0


# --- KAN-259: a reference resolves in the offer's or contract's own dealership --


def _sister_dealer(client, dealer_id: str) -> str:
    """Another dealership of the same group (ADR-014)."""

    token = _token(AccessRole.PLATFORM_ADMIN)
    payload = {
        "legalName": "Garage Schwesterbetrieb AG",
        "franchiseType": "independent",
        "address": VALID_ADDRESS,
        "phone": "+41441234568",
        "uid": valid_uid(),
        "dealerGroupId": _REAL_GROUP_IDS[dealer_id],
    }
    response = client.post("/v1/dealerships", json=payload, headers=_bearer(token))
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["dealerGroupId"] == _REAL_GROUP_IDS[dealer_id]
    _REAL_GROUP_IDS[body["id"]] = body["dealerGroupId"]
    return body["id"]


def _configuration(db_session, dealer_id):
    seed_manual_coded_lists(db_session)  # a manual configuration names its five coded fields (KAN-247)
    config = create_configuration(
        db_session, tenant_id=uuid.UUID(dealer_id), actor_id=None,
        data=ConfigurationCreate(
            source=ConfigurationSource.MANUAL, mode=ConfigurationMode.RECORD,
            match_method=ConfigurationMatchMethod.MANUAL, brand_display_name="Subaru", model_group_name="Justy",
            variant_name="G3X Limousine", **MANUAL_CODED,
        ),
    )
    db_session.commit()
    return config.id


def _valuation_of(db_session, dealer_id):
    valuation = create_valuation(
        db_session, tenant_id=uuid.UUID(dealer_id), group_id=uuid.UUID(_REAL_GROUP_IDS[dealer_id]), actor_id=None,
        data=ValuationCreate(vin=unique_vin(), vehicle_make="VW", vehicle_model="Golf", source=ValuationSource.MANUAL, final_offer=Decimal("2500.00")),
    )
    db_session.commit()
    return valuation.id


_TENANT_SCOPED_REFERENCES = [
    ("stock_item_id", "stock item", lambda db, dealer_id: _stock_item(db, dealer_id).id),
    ("configuration_id", "configuration", _configuration),
    ("trade_in_configuration_id", "configuration", _configuration),
    ("trade_in_valuation_id", "valuation", _valuation_of),
]


@pytest.mark.parametrize(("seed", "table"), [(_offer, "sales_offer"), (_contract, "sales_contract")], ids=["offer", "contract"])
@pytest.mark.parametrize(
    ("column", "noun", "make"), _TENANT_SCOPED_REFERENCES, ids=[column for column, *_ in _TENANT_SCOPED_REFERENCES]
)
def test_sales_reconciliation_detects_a_reference_to_a_sister_dealerships_record(
    client, db_session, seed, table, column, noun, make
):
    """KAN-259 — stock items, configurations and valuations are dealership-
    owned (valuations tenant-private, ADR-029), and Sales reads each only in
    the deal's own dealership (is_invoiceable, reserve_for_contract,
    get_configuration_for_host, the valuation stamp). One of a sister
    dealership resolves on id alone and passed KAN-145's check."""

    dealer_id = _create_dealer(client)
    sister_id = _sister_dealer(client, dealer_id)
    row = seed(db_session, dealer_id, **{column: make(db_session, sister_id)})

    with pytest.raises(ReconciliationAlarm) as exc_info:
        sales_reconciliation.run(db_session)

    assert [(o.check_label, o.source_row_id, o.dangling_value) for o in exc_info.value.orphans] == [
        (f"{table}.{column} names another dealership's {noun}", row.id, row.id)
    ]


@pytest.mark.parametrize(("seed", "table"), [(_offer, "sales_offer"), (_contract, "sales_contract")], ids=["offer", "contract"])
def test_sales_reconciliation_detects_a_contact_of_another_group(client, db_session, seed, table):
    """KAN-259 — contacts are group-scoped (ADR-014): one of the deal's own
    group is right whichever dealership created it, one of another group is
    not, though it resolves on id."""

    dealer_id = _create_dealer(client)
    other_group_dealer_id = _create_dealer(client)
    foreign = seed(db_session, dealer_id, contact_id=uuid.UUID(_create_contact(client, other_group_dealer_id)["id"]))

    with pytest.raises(ReconciliationAlarm) as exc_info:
        sales_reconciliation.run(db_session)

    assert [(o.check_label, o.source_row_id, o.dangling_value) for o in exc_info.value.orphans] == [
        (f"{table}.contact_id names a contact outside its dealership's group", foreign.id, foreign.id)
    ]


def test_sales_reconciliation_detects_a_hold_on_a_sister_dealerships_stock_item(client, db_session):
    """KAN-259 — a confirmed contract's reservation is a hold on a stock item
    of its own dealership; reserve_for_contract filters by the contract's
    tenant, so a hold found only on a sister's item is not this contract's."""

    dealer_id = _create_dealer(client)
    sister_id = _sister_dealer(client, dealer_id)
    sister_item = _stock_item(db_session, sister_id)
    contract = _contract(db_session, dealer_id, status=ContractStatus.CONFIRMED, signed_at=dt.datetime.now(dt.UTC))
    held = reserve_for_contract(
        db_session, tenant_id=uuid.UUID(sister_id), stock_item_id=sister_item.id, contract_id=contract.id,
        idempotency_key=f"test:{contract.id}",
    )
    contract.reservation_id = uuid.UUID(held["reservationId"])
    db_session.commit()

    with pytest.raises(ReconciliationAlarm) as exc_info:
        sales_reconciliation.run(db_session)

    assert [(o.check_label, o.source_row_id, o.dangling_value) for o in exc_info.value.orphans] == [
        ("sales_contract.reservation_id names a hold on another dealership's stock item", contract.id, contract.id)
    ]


def test_sales_reconciliation_accepts_references_in_the_deals_own_dealership_and_group(client, db_session):
    """The clean side of KAN-259: every tenant-scoped reference in the deal's
    own dealership, and a contact created by a sister dealership of the
    same group, on an offer and on a confirmed contract holding its car."""

    dealer_id = _create_dealer(client)
    sister_id = _sister_dealer(client, dealer_id)
    item = _stock_item(db_session, dealer_id)
    references = {
        "contact_id": uuid.UUID(_create_contact(client, sister_id)["id"]),
        "configuration_id": _configuration(db_session, dealer_id),
        "trade_in_configuration_id": _configuration(db_session, dealer_id),
        "trade_in_valuation_id": _valuation_of(db_session, dealer_id),
        "stock_item_id": item.id,
    }
    _offer(db_session, dealer_id, **references)
    contract = _contract(db_session, dealer_id, status=ContractStatus.CONFIRMED, vehicle_source="stock", **references)
    held = reserve_for_contract(
        db_session, tenant_id=uuid.UUID(dealer_id), stock_item_id=item.id, contract_id=contract.id,
        idempotency_key=f"test:{contract.id}",
    )
    contract.reservation_id = uuid.UUID(held["reservationId"])
    db_session.commit()

    assert sales_reconciliation.run(db_session).orphans_found == 0


# --- top-level runner: every context runs even when an earlier one alarms --------


def test_run_all_runs_every_context_and_aggregates_alarms(client, db_session):
    dealer_id = _create_dealer(client)
    contact = _create_contact(client, dealer_id)
    user = _create_user(client, dealer_id)
    _create_vehicle(client, dealer_id)
    db_session.expire_all()

    # Orphan contact (via vehicle_party) and sales (an offer naming no
    # contact), leave vehicle clean — proves run_all doesn't stop at the
    # first alarm.
    db_session.add(VehicleParty(vehicle_id=uuid.uuid4(), contact_id=uuid.UUID(contact["id"]), role=VehiclePartyRole.OWNER))
    db_session.commit()
    _offer(db_session, dealer_id, contact_id=uuid.uuid4())
    # Platform runs too (KAN-318) and must stay clean, like vehicle.
    _make_platform_actors_real(db_session, uuid.UUID(user["id"]))
    db_session.expire_all()

    with pytest.raises(MultiContextReconciliationAlarm) as exc_info:
        run_all(db_session)

    contexts_with_alarms = {alarm.run.context for alarm in exc_info.value.alarms}
    assert contexts_with_alarms == {"contact", "sales"}


# --- delete-path regression: the audit's findings must stay true -----------------


def test_no_hard_delete_endpoint_exists_for_fk_target_entities(client):
    """Contact, Vehicle, Dealer, Transaction and User were the five tables
    the dropped FKs pointed at. The delete-path audit (PR-2) found no
    DELETE endpoint for any of them — status/lifecycle fields are the only
    way to retire one. If this ever changes, reconciliation and this
    contract both need a conscious update, not a silent one. Transaction
    itself is gone, with its routes (KAN-555); the exact set below still
    refuses any DELETE route it would come back with.
    """

    schema = client.app.openapi()
    delete_paths = {path for path, methods in schema["paths"].items() if "delete" in methods}

    for forbidden in (
        "/v1/dealerships/{dealer_id}",
        "/v1/dealerships/{dealer_id}/users/{user_id}",
        "/v1/contacts/{contact_id}",
        "/v1/vehicles/{vehicle_id}",
    ):
        assert forbidden not in delete_paths, f"unexpected hard-delete endpoint: {forbidden}"

    # The only DELETE endpoints that do exist are for genuine child rows
    # that were never a target of any of the nine dropped FKs.
    assert delete_paths == {
        # KAN-199: ends a grant (`valid_to`), never deletes a row — a
        # removed sister-Betrieb access keeps its record (Anto, 2026-10-17).
        "/v1/dealerships/{dealership_id}/users/{user_id}/memberships/{member_dealership_id}",
        # KAN-806: a user's allocation to a labour category (an unversioned row that
        # exists or not); nothing references it.
        "/v1/dealerships/{dealership_id}/labour-rate-categories/{category_id}/members/{user_id}",
        # KAN-810: a job or a position of an open workshop order is «gone» (slice 1, tables 3.2
        # and 3.3) — child rows of the order, which nothing outside it references; the order's
        # audit row keeps what was deleted, and clocked time refuses the delete (decision 64).
        "/v1/service-orders/{order_id}/jobs/{job_id}",
        "/v1/service-orders/{order_id}/positions/{position_id}",
        # KAN-816: reopening a position's chosen time to bill (table 3.3) deletes its
        # `service_order_time_to_bill` row — a child of the order nothing else references; the
        # order's audit row keeps what was chosen.
        "/v1/service-orders/{order_id}/positions/{position_id}/time-to-bill",
        # KAN-872: a cell of a Betrieb's read setting put back to its default — the stored row
        # (`role_read_access`, platform's own) goes, the change is audited on the Betrieb, and
        # nothing else holds its id.
        "/v1/dealerships/{dealership_id}/read-access/{role}/{module}",
        # KAN-808: a planner list entry (S7) no resource uses. Planning's own rows; an entry a
        # resource uses is refused (409). KAN-1389 (ADR-517): Aftersales keeps copies of their ids
        # on a package, a kind of work and a job; Planning cannot see them, so the copy keeps the
        # last name and aftersales' reconciliation reports the orphan every night.
        "/v1/dealerships/{dealership_id}/planning/workplace-types/{entry_id}",
        "/v1/dealerships/{dealership_id}/planning/technician-types/{entry_id}",
        "/v1/dealerships/{dealership_id}/planning/qualifications/{entry_id}",
        # KAN-1872: a fixed break or a pattern template (Verwaltung → Betrieb → Arbeitszeit). Worktime's
        # own rows; no other context holds their ids, and a person's pattern is a copy of the template
        # that keeps its name only.
        "/v1/dealerships/{dealership_id}/worktime/breaks/{break_id}",
        "/v1/dealerships/{dealership_id}/worktime/templates/{template_id}",
        # KAN-1873: an absence category no absence names; one in use is refused (409). Worktime's own row.
        "/v1/dealerships/{dealership_id}/worktime/absence-categories/{category_id}",
        # A person's working pattern that has not started before today: its fact states the person's
        # whole state by user id, never the pattern's id, and the audit row keeps what it said.
        "/v1/dealerships/{dealership_id}/worktime/people/{user_id}/patterns/{pattern_id}",
        # KAN-963: a unit, an article group or a reason of Parts' lists. Parts' own rows; no
        # other context holds their ids. Nothing uses an entry before the article exists; the
        # refusal for an entry in use (409) arrives with the article, in the same ticket.
        "/v1/dealerships/{dealership_id}/parts/units/{entry_id}",
        "/v1/dealerships/{dealership_id}/parts/article-groups/{entry_id}",
        "/v1/dealerships/{dealership_id}/parts/reasons/{entry_id}",
        # KAN-1389: a kind of work (Aftersales' own list in Verwaltung, with its qualification rows).
        # No other context holds its id; a job keeps the kind's id as a plain copy beside its name
        # and the needs it took (no FK), so a deleted kind changes no job (ADR-517).
        "/v1/dealerships/{dealership_id}/aftersales/work-kinds/{work_kind_id}",
        # KAN-1435: a row of the Betrieb's own list «Abzüge». Valuation's own; nothing holds its id: a
        # valuation keeps a copy of the name and the amount, so a removed row changes no valuation.
        "/v1/valuations/deduction-presets/{preset_id}",
        "/v1/dealerships/{dealership_id}/valuations/deduction-presets/{preset_id}",
        # KAN-963 PR 9: «off the shelf» — an article's shelf rows (`parts_article_location`, the
        # article's own children; nothing outside Parts holds their ids). The article stays, its
        # version moves and the change is audited on it.
        "/v1/dealerships/{dealership_id}/parts/articles/{article_id}/stock-keeping",
        "/v1/dealerships/{dealership_id}/parts/articles/{article_id}/stock-keeping/{location_id}",
        # KAN-1265 PR 6: «Rückgängig» on «Nicht inserieren» — deletes no row: it clears the stock
        # item's own `not_for_listing_*` columns, moves its version and is audited on it.
        "/v1/inventory/stock-items/{stock_item_id}/not-for-listing",
        # KAN-1265 PR 13a: «Entwurf verwerfen» — deletes no row: it empties the car's purchase draft
        # (`stock_item_purchase_draft`, Stock's own; no other context holds its id), keeping its row and
        # version counter (ADR-456), and is audited on the stock item.
        "/v1/inventory/stock-items/{stock_item_id}/purchase-draft",
        # KAN-196: sessions are revoked (`revoked_at`), never deleted — the
        # user's own revoke (platform staff's revoke-all and MFA reset are
        # POSTs at the recovery door since KAN-202). The second
        # factors are real deletes of the user's own secret material (a TOTP
        # secret, a passkey public key, the recovery-code hashes); removing a
        # confirmed factor leaves an `mfa_removed` auth event naming the actor
        # (FR-AU-12); on the user's own TOTP route an enrolment begun and
        # abandoned was never a factor and goes quietly, platform staff's reset
        # always records what it deleted.
        "/v1/auth/sessions/{session_id}",
        "/v1/auth/mfa/totp",
        "/v1/auth/mfa/passkeys/{passkey_id}",
        # KAN-200: the signature image is a file in the object store, a child
        # of the user row (which keeps its key column and is never deleted).
        "/v1/dealerships/{dealership_id}/users/{user_id}/signature",
        # KAN-201: the user's own signature image (the same object-store
        # child as above), and a connected account's revoke — the row stays,
        # marked revoked (FR-AU-24); nothing is deleted.
        "/v1/me/signature",
        # KAN-401: the photo, the same object-store child as the signature.
        "/v1/dealerships/{dealership_id}/users/{user_id}/photo",
        "/v1/me/photo",
        "/v1/me/connected-accounts/{account_id}",
        # KAN-215: disconnecting a mailbox marks its sending identity `disconnected`;
        # the row stays (its deliveries name it) — nothing is deleted.
        "/v1/integrations/mail/own-mailbox/{mailbox_id}",
        "/v1/dealerships/{dealership_id}/mail/business-mailbox/{mailbox_id}",
        # KAN-928 PR-2 (FR-S-10): «Löschen» on a cancelled offer is a soft delete —
        # `deleted_at` is set, the row stays for retention; an offer a contract was made
        # from is refused, and no other context holds an offer's id.
        "/v1/sales/offers/{offer_id}",
        # KAN-1331: «Eintauschfahrzeug entfernen» deletes no row: it clears the deal's own
        # trade-in fields and re-prices it, audited on the deal. The valuation it named stays.
        "/v1/sales/offers/{offer_id}/trade-in",
        "/v1/sales/contracts/{contract_id}/trade-in",
        # KAN-226: disconnecting a Business Profile binding marks it
        # `disconnected`; the row stays — nothing is deleted.
        "/v1/dealerships/{dealership_id}/business-profile/bindings/{binding_id}",
        "/v1/dealerships/{dealership_id}/users/{user_id}/connected-accounts/{account_id}",
        # KAN-203: a bank account is the dealership's own child row (D-A-27),
        # never an FK target; the delete is audited with the row's values.
        "/v1/dealerships/{dealership_id}/bank-accounts/{account_id}",
        # KAN-204: a closure is a location's own child row (the dealer's
        # Betriebsferien plan), never an FK target; the delete is audited. An
        # absence entered from it keeps its id (KAN-1882): the holidays stand
        # without it, and worktime can still withdraw them. A
        # location itself has no DELETE — it is deactivated (A-RULE-1).
        "/v1/dealerships/{dealership_id}/locations/{location_id}/closures/{closure_id}",
        # KAN-205: a logo variant — a branding_asset row (the dealership's own
        # child, never an FK target) and its object-store file; audited with
        # the file's values, the dealership row is never deleted.
        "/v1/dealerships/{dealership_id}/branding/assets/{kind}",
        # KAN-206: a location's own letterhead logo — the same branding_asset
        # child row, carrying the location's id; never an FK target. Audited
        # with the file's values; the location is never deleted.
        "/v1/dealerships/{dealership_id}/branding/locations/{location_id}/logo",
        # KAN-208: a Betrieb's own standard text (an adaptation of a seed or
        # its own wording) — removing an adaptation returns the slot to the
        # seed; audited with the row's values. A seed, the one row another
        # row points at (`overridden_from_id`), is never reachable here.
        "/v1/dealerships/{dealership_id}/standard-texts/{category}/{text_id}",
        # KAN-227: the same for an AI prompt — removing the Betrieb's
        # adaptation is «back to the default»; audited with its values. A
        # seed (the row `overridden_from_id` points at) is 404 there.
        "/v1/dealerships/{dealership_id}/ai-prompts/{prompt_id}",
        # KAN-225: a location's publishing override (the publishing_profile
        # child row, never an FK target — the site then inherits again), a
        # publishing photo (a branding_asset child row and its file) and the
        # AGB file (columns of the profile row, which stays). All audited.
        "/v1/dealerships/{dealership_id}/publishing-profile/locations/{location_id}",
        "/v1/dealerships/{dealership_id}/publishing-profile/images/{image_id}",
        "/v1/dealerships/{dealership_id}/publishing-profile/agb",
        "/v1/contacts/{contact_id}/phones/{phone_id}",
        "/v1/contacts/{contact_id}/emails/{email_id}",
        "/v1/contacts/{contact_id}/addresses/{address_id}",
        "/v1/contacts/{contact_id}/external-ids/{external_id_row_id}",
        "/v1/contacts/{contact_id}/vehicles/{party_id}",
        "/v1/me/preferences/{scope}",
        # KAN-946: «Alle Grid-Layouts zurücksetzen» — the caller's own grid:*
        # preference rows, never an FK target, as the one-scope delete above.
        "/v1/me/grid-layouts",
        # KAN-216: a browser's Web Push subscription (push off on one's own
        # device) — a real delete of the user's own child row, bound to a
        # session and never the target of any dropped FK; a revoked session
        # deletes it the same way (FR-A-49).
        "/v1/me/push-subscriptions/{subscription_id}",
        # KAN-926 (FR-I-04): «Löschen» of a pipeline car never bought. Soft: the row stays with
        # `deleted_at`, so an offer or contract naming it still finds it, and Sales is told by event.
        "/v1/inventory/stock-items/{stock_item_id}",
        # WP-7 PR-8: stock_item_media is inventory's own new child row
        # (ADR-062) — a real hard delete this time (removing a photo from
        # a listing genuinely removes the row, unlike the closed-not-
        # deleted rows below), never a target of any dropped FK.
        "/v1/inventory/stock-items/{stock_item_id}/media/{media_id}",
        # WP-5 PR-9: another genuine child row (vehicle_accessory), not a
        # target of any dropped FK. Same shape as the vehicles/{party_id}
        # row above it — the DELETE verb closes (sets valid_to), it never
        # actually deletes (FR-V-13).
        "/v1/vehicle-mdm/{vehicle_id}/accessories/{accessory_id}",
        # WP-6 PR-1: integration_connection and integration_secret_ref are
        # brand-new tables, never a target of any of the nine dropped FKs
        # this test's own docstring is about. A real hard delete here is
        # deliberate (Integrations & API Credentials v0.1, rule 10:
        # "deleting requires confirmation and is audit-logged") — deleting
        # a connection genuinely removes it and every one of its secret
        # refs from Infisical too, unlike the closed-not-deleted rows above.
        "/v1/integrations/connections/{connection_id}",
        "/v1/integrations/connections/{connection_id}/secrets/{slot}",
    }


# --- a contact merge Sales never followed (KAN-581) ------------------------


def _merge(client, dealer_id: str, duplicate: dict, survivor: dict) -> None:
    token = _token(is_dealer_manager=True, tenant_id=uuid.UUID(dealer_id), user_id=_real_actor(client, dealer_id))
    response = client.post(
        f"/v1/contacts/{duplicate['id']}/merge",
        json={"duplicateOfContactId": survivor["id"]},
        headers={**_bearer(token), "If-Match": str(duplicate["version"])},
    )
    assert response.status_code == 200, response.text


def _sales_rows_naming(client, db_session, dealer_id: str, contact: dict) -> dict[str, uuid.UUID]:
    contact_id = uuid.UUID(contact["id"])
    return {
        "sales_offer": _offer(db_session, dealer_id, contact_id=contact_id).id,
        "sales_contract": _contract(db_session, dealer_id, contact_id=contact_id).id,
        "sales_deal": _deal(db_session, dealer_id, contact_id=contact_id).id,
    }


def _merged_contact_findings(db_session) -> list[tuple[str, uuid.UUID]]:
    try:
        sales_reconciliation.run(db_session)
    except ReconciliationAlarm as alarm:
        return sorted(
            (o.check_label, o.source_row_id) for o in alarm.orphans if o.check_label.endswith("names a merged contact")
        )
    return []


def test_sales_reconciliation_reports_every_row_still_naming_a_merged_contact(client, db_session):
    """KAN-581 — the merge reaches Sales only through `contact.merged`
    (KAN-185). Here no worker delivers it (as on staging, or after a dead
    letter): within outbox lag the rows are left alone, after it each of the
    three tables' rows still naming the duplicate is reported."""

    dealer_id = _create_dealer(client)
    survivor = _create_contact(client, dealer_id)
    duplicate = _create_contact(client, dealer_id)
    rows = _sales_rows_naming(client, db_session, dealer_id, duplicate)
    _merge(client, dealer_id, duplicate, survivor)

    assert _merged_contact_findings(db_session) == [], "a merge still within outbox lag is no finding"

    db_session.execute(
        update(Contact)
        .where(Contact.id == uuid.UUID(duplicate["id"]))
        .values(updated_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=2))
    )
    db_session.commit()

    assert _merged_contact_findings(db_session) == sorted(
        (f"{table}.contact_id names a merged contact", row_id) for table, row_id in rows.items()
    )


def test_sales_reconciliation_finds_nothing_once_the_merge_reached_sales(client, db_session):
    """KAN-581 — after the consumer moved the rows to the survivor, the check
    is quiet, and a live contact's rows never count."""

    from app.sales.services.contact_merge import SurvivorLabel, repoint_merged_contact_records

    dealer_id = _create_dealer(client)
    survivor = _create_contact(client, dealer_id)
    duplicate = _create_contact(client, dealer_id)
    _sales_rows_naming(client, db_session, dealer_id, duplicate)
    _sales_rows_naming(client, db_session, dealer_id, survivor)
    _merge(client, dealer_id, duplicate, survivor)
    db_session.execute(
        update(Contact)
        .where(Contact.id == uuid.UUID(duplicate["id"]))
        .values(updated_at=dt.datetime.now(dt.UTC) - dt.timedelta(hours=2))
    )
    repoint_merged_contact_records(
        db_session,
        duplicate_id=uuid.UUID(duplicate["id"]),
        target_id=uuid.UUID(survivor["id"]),
        survivor=SurvivorLabel(label="Anna Muster"),
    )
    db_session.commit()

    assert _merged_contact_findings(db_session) == []
