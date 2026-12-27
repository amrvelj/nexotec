"""WP-7 PR-3: purchase, landed cost, fiktiver Vorsteuerabzug (ADR-057,
Art. 28a MWSTG)."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.errors import ConflictError
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import LifecycleStatus, StockItemCondition
from app.inventory.models.stock_item_ledger import StockItemLedger
from app.inventory.schemas.purchase import (
    NotionalInputTaxOverrideRequest,
    PurchaseStornoRequest,
    RecordPurchaseRequest,
)
from app.inventory.schemas.stock_item import StockItemCreate, StockItemRead, StockItemUpdate
from app.inventory.services.pipeline import promote_to_vehicle_mdm
from app.inventory.services.purchase import override_notional_input_tax, record_purchase, storno_purchase
from app.inventory.services.stock_item import create_stock_item
from app.platform.organisation.models.dealership import DealerGroup, Dealership, FranchiseType
from tests.dealership_support import valid_uid
from tests.stock_support import supplier_contact


def _make_dealership(db_session, *, vat_rate: Decimal | None = Decimal("8.10")) -> Dealership:
    group = DealerGroup(name="Garage AG group")
    db_session.add(group)
    db_session.flush()
    dealership = Dealership(
        id=uuid.uuid4(),
        dealer_group_id=group.id,
        legal_name="Garage AG",
        franchise_type=FranchiseType.INDEPENDENT,
        address_street="Bahnhofstrasse",
        address_house_number="1",
        address_postal_code="8001",
        address_locality="Zürich",
        address_canton="ZH",
        phone="+41441234567",
        uid=valid_uid(),
        vat_rate=vat_rate,
    )
    db_session.add(dealership)
    db_session.commit()
    return dealership


def test_no_vat_treatment_field_exists_anywhere(db_session):
    """ADR-057 — enforced by name, on every schema a Stock item can be
    read/written through."""

    for schema in (StockItemRead, StockItemCreate, StockItemUpdate):
        field_names = set(schema.model_fields.keys())
        assert not any("vat_treatment" in f.lower() for f in field_names), (
            f"{schema.__name__} carries a vatTreatment-shaped field — ADR-057 forbids this everywhere."
        )


def test_record_purchase_from_private_individual_computes_notional_input_tax(db_session):
    dealership = _make_dealership(db_session, vat_rate=Decimal("8.10"))
    item = create_stock_item(
        db_session,
        tenant_id=dealership.id,
        data=StockItemCreate(
            vehicle_label="Škoda Octavia",
            condition=StockItemCondition.USED,
            vehicle_id=uuid.uuid4(),
            vin="1HGCM82633A004352",
        ),
        actor_id=uuid.uuid4(),
    )
    updated = record_purchase(
        db_session,
        item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(db_session, tenant_id=item.tenant_id, name="Hans Muster"),
            odometer_km=42_000,
            key_count=2,
            supplier_is_vat_registered=False,
            purchase_price=Decimal("20000.00"),
            purchase_date=dt.date(2026, 8, 1),
        ),
        actor_id=uuid.uuid4(),
    )
    assert updated.notional_input_tax_applicable is True
    # 20000 * 8.10 / 108.10 = 1498.61...
    assert updated.notional_input_tax_amount == Decimal("1498.61")
    assert updated.is_invoiceable is True  # the booking promoted it under its VIN (KAN-554) + purchase booked


def test_record_purchase_from_vat_registered_business_has_no_notional_input_tax(db_session):
    dealership = _make_dealership(db_session)
    item = create_stock_item(
        db_session,
        tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="Škoda Octavia", condition=StockItemCondition.USED, vin="1HGCM82633A004352"),
        actor_id=uuid.uuid4(),
    )
    updated = record_purchase(
        db_session,
        item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(
                db_session, tenant_id=item.tenant_id, name="Auto Grossist AG", business=True
            ),
            odometer_km=42_000,
            key_count=2,
            supplier_is_vat_registered=True,
            purchase_price=Decimal("20000.00"),
            purchase_date=dt.date(2026, 8, 1),
        ),
        actor_id=uuid.uuid4(),
    )
    assert updated.notional_input_tax_applicable is False
    assert updated.notional_input_tax_amount is None


def _book_without_rate_request(db_session, tenant_id, *, vat_registered: bool) -> RecordPurchaseRequest:
    return RecordPurchaseRequest(
        supplier_contact_id=supplier_contact(
            db_session,
            tenant_id=tenant_id,
            name="Auto Grossist AG" if vat_registered else "Hans Muster",
            business=vat_registered,
        ),
        odometer_km=42_000,
        key_count=2,
        supplier_is_vat_registered=vat_registered,
        purchase_price=Decimal("20000.00"),
        purchase_date=dt.date(2026, 8, 1),
        vin="1HGCM82633A004352",
    )


@pytest.mark.parametrize("vat_registered", [False, True])
def test_a_purchase_is_refused_while_the_betrieb_has_no_vat_rate(db_session, vat_registered):
    """KAN-1693 (Anto, 11.12.2026, KAN-929 Q3 option A): whoever the supplier is, no booking without the
    Betrieb's VAT rate — 409 `purchase_requires_vat_rate`, and nothing written: the car stays in pipeline,
    no Wagenbuch line, no event, no audit row."""

    dealership = _make_dealership(db_session, vat_rate=None)
    item = create_stock_item(
        db_session,
        tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="Škoda Octavia", condition=StockItemCondition.USED, vin="1HGCM82633A004352"),
        actor_id=uuid.uuid4(),
    )
    db_session.commit()
    data = _book_without_rate_request(db_session, dealership.id, vat_registered=vat_registered)
    outbox_before = db_session.query(OutboxMessage).count()
    audit_before = db_session.scalars(select(AuditEvent).where(AuditEvent.entity_id == item.id)).all()
    with pytest.raises(ConflictError) as refused:
        record_purchase(db_session, item=item, data=data, actor_id=uuid.uuid4())
    assert refused.value.details == {"reason": "purchase_requires_vat_rate", "stockItemId": str(item.id)}
    db_session.rollback()
    db_session.refresh(item)
    assert item.lifecycle_status == LifecycleStatus.PIPELINE
    assert item.purchase_price is None
    assert item.vehicle_id is None
    assert db_session.query(StockItemLedger).filter(StockItemLedger.stock_item_id == item.id).count() == 0
    assert db_session.query(OutboxMessage).count() == outbox_before
    assert db_session.scalars(select(AuditEvent).where(AuditEvent.entity_id == item.id)).all() == audit_before


def test_a_stornoed_car_is_refused_the_same_way_once_the_rate_is_cleared(db_session):
    """KAN-1693: a car whose purchase was stornoed is booked again only with a rate."""

    dealership = _make_dealership(db_session, vat_rate=Decimal("8.10"))
    item = create_stock_item(
        db_session,
        tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="Škoda Octavia", condition=StockItemCondition.USED, vin="1HGCM82633A004352"),
        actor_id=uuid.uuid4(),
    )
    item = record_purchase(
        db_session,
        item=item,
        data=_book_without_rate_request(db_session, dealership.id, vat_registered=False),
        actor_id=uuid.uuid4(),
    )
    item = storno_purchase(
        db_session, item=item, data=PurchaseStornoRequest(reason="Falsch gebucht"), actor_id=uuid.uuid4()
    )
    assert item.lifecycle_status == LifecycleStatus.PIPELINE
    dealership.vat_rate = None
    db_session.commit()
    with pytest.raises(ConflictError) as refused:
        record_purchase(
            db_session,
            item=item,
            data=_book_without_rate_request(db_session, dealership.id, vat_registered=False),
            actor_id=uuid.uuid4(),
        )
    assert refused.value.details["reason"] == "purchase_requires_vat_rate"


def test_a_vat_rate_of_zero_is_a_rate(db_session):
    """KAN-1693: the check is `is None` — a Betrieb at 0 % books, with a notional input tax of zero."""

    dealership = _make_dealership(db_session, vat_rate=Decimal("0.00"))
    item = create_stock_item(
        db_session,
        tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="Škoda Octavia", condition=StockItemCondition.USED, vin="1HGCM82633A004352"),
        actor_id=uuid.uuid4(),
    )
    updated = record_purchase(
        db_session,
        item=item,
        data=_book_without_rate_request(db_session, dealership.id, vat_registered=False),
        actor_id=uuid.uuid4(),
    )
    assert updated.notional_input_tax_applicable is True
    assert updated.notional_input_tax_amount == Decimal("0.00")


def test_a_pipeline_item_is_bought_with_its_vin_and_is_invoiceable_at_once(db_session):
    """KAN-446 (Anto, 2026-10-25) replaces FR-I-02b's other order: a
    pipeline item's purchase is no longer booked without its VIN. Booked
    with one, the item is promoted in the same call and becomes invoiceable
    at once."""

    dealership = _make_dealership(db_session)
    item = create_stock_item(
        db_session,
        tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="Volkswagen Golf", condition=StockItemCondition.USED),
        actor_id=uuid.uuid4(),
    )
    updated = record_purchase(
        db_session,
        item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(db_session, tenant_id=item.tenant_id, name="Hans Muster"),
            odometer_km=42_000,
            key_count=2,
            supplier_is_vat_registered=False,
            purchase_price=Decimal("8000.00"),
            purchase_date=dt.date(2026, 8, 1),
            vin="WVWUWDJ62012T0KD3",
        ),
        actor_id=uuid.uuid4(),
    )
    assert updated.lifecycle_status == LifecycleStatus.IN_STOCK
    assert updated.vehicle_id is not None
    assert updated.is_invoiceable is True
    # A later promotion with the same VIN (a redelivery) is the no-op it always was.
    assert promote_to_vehicle_mdm(db_session, item=updated, vin="WVWUWDJ62012T0KD3").is_invoiceable is True


def test_override_notional_input_tax_is_audited(db_session):
    dealership = _make_dealership(db_session, vat_rate=Decimal("8.10"))
    item = create_stock_item(
        db_session,
        tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="Škoda Octavia", condition=StockItemCondition.USED, vin="1HGCM82633A004352"),
        actor_id=uuid.uuid4(),
    )
    record_purchase(
        db_session,
        item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=supplier_contact(db_session, tenant_id=item.tenant_id, name="Hans Muster"),
            odometer_km=42_000,
            key_count=2,
            supplier_is_vat_registered=False,
            purchase_price=Decimal("20000.00"),
            purchase_date=dt.date(2026, 8, 1),
        ),
        actor_id=uuid.uuid4(),
    )

    actor_id = uuid.uuid4()
    overridden = override_notional_input_tax(
        db_session,
        item=item,
        data=NotionalInputTaxOverrideRequest(applicable=False, reason="Supplier later confirmed VAT registration."),
        actor_id=actor_id,
    )
    assert overridden.notional_input_tax_applicable is False
    assert overridden.notional_input_tax_overridden is True

    audit = db_session.scalar(
        select(AuditEvent).where(
            AuditEvent.entity_type == "stock_item",
            AuditEvent.entity_id == item.id,
            AuditEvent.action == "notional_input_tax_override",
        )
    )
    assert audit is not None
    assert audit.actor_id == actor_id
    assert audit.reason == "Supplier later confirmed VAT registration."
    assert audit.before["notionalInputTaxApplicable"] is True
    assert audit.after["notionalInputTaxApplicable"] is False
