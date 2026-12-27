"""A Betrieb with the `aftersales` module, a VAT rate, a labour category with a
rate, contacts and a car — what a workshop order test needs (KAN-810)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.aftersales.models.service_order import JobAnswerState, ServiceOrderJob
from app.contact.models.contact import AddressType, Contact, ContactAddress, ContactLifecycleStatus
from app.core.auth import AccessRole, create_access_token
from app.core.money import PriceEntry
from app.core.permissions import ModuleCode
from app.platform.organisation.models.dealership import Dealership, Location
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from app.platform.organisation.services import labour_rates as rates
from app.platform.organisation.services import setting_store as store
from app.platform.organisation.services.labour_rate_settings import (
    RATES_ENTERED_KEY,
    TIME_UNIT_KEY,
    WORK_UNITS_PER_HOUR_KEY,
)
from app.vehicle.services import vehicle_mdm as vehicle_mdm_service
from tests.identity_support import create_dealership, create_user
from tests.token_support import dealer_group_of
from tests.vin_support import unique_vin


@dataclass
class Betrieb:
    id: uuid.UUID
    location_id: uuid.UUID
    category_id: uuid.UUID
    user_id: uuid.UUID

    @property
    def group_id(self) -> uuid.UUID:
        return dealer_group_of(self.id)


def headers(betrieb: Betrieb, *roles: AccessRole, entitlements: frozenset[str] | None = None,
            if_match: int | None = None, user_id: uuid.UUID | None = None, manager: bool = False) -> dict[str, str]:
    token = create_access_token(
        user_id=user_id or betrieb.user_id,
        tenant_id=betrieb.id,
        group_id=betrieb.group_id,
        roles=frozenset(roles) if roles or manager else frozenset({AccessRole.AFTERSALES}),
        is_dealer_manager=manager,
        entitlements=entitlements,
    )
    out = {"Authorization": f"Bearer {token}"}
    if if_match is not None:
        out["If-Match"] = str(if_match)
    return out


def set_setting(db: Session, dealership_id: uuid.UUID, key: str, value, location_id: uuid.UUID | None = None) -> None:
    version = store.get_slot(db, dealership_id=dealership_id, location_id=location_id, key=key).version
    store.change_setting(
        db, dealership_id=dealership_id, location_id=location_id, key=key, value=value,
        expected_version=version, actor_id=None,
    )
    db.commit()


def work_units(db: Session, betrieb: Betrieb, per_hour: int) -> None:
    """O19 then O18: the Betrieb shows labour time in work units (ruling 183)."""

    set_setting(db, betrieb.id, WORK_UNITS_PER_HOUR_KEY, Decimal(per_hour))
    set_setting(db, betrieb.id, TIME_UNIT_KEY, "work_units")


def make_betrieb(client, db: Session, *, rate: str | None = "150.00", entered: PriceEntry = PriceEntry.NET,
                 vat_rate: str | None = "8.1", module: bool = True, sister_of: Betrieb | None = None) -> Betrieb:
    """`sister_of`: a Betrieb of the same dealer group (ADR-014); without it, one of a group of its own."""

    group = {} if sister_of is None else {
        "dealerGroupId": str(db.scalar(select(Dealership.dealer_group_id).where(Dealership.id == sister_of.id)))
    }
    dealership_id = uuid.UUID(create_dealership(client, **group))
    if module:
        db.add(ModuleEntitlement(dealership_id=dealership_id, module=ModuleCode.AFTERSALES))
    if vat_rate is not None:
        db.execute(update(Dealership).where(Dealership.id == dealership_id).values(vat_rate=Decimal(vat_rate)))
    db.commit()
    location_id = db.scalar(select(Location.id).where(Location.tenant_id == dealership_id))
    assert location_id is not None
    set_setting(db, dealership_id, RATES_ENTERED_KEY, entered.value)
    category = rates.create_category(db, dealership_id=dealership_id, name="Mechanik", name_translations=None,
                                     actor_id=None)
    db.commit()
    if rate is not None:
        rates.create_rate(
            db, dealership_id=dealership_id, category_id=category.id, location_id=location_id,
            valid_from=rates.today(), amount=Decimal(rate), entered=entered, actor_id=None, on=rates.today(),
        )
        db.commit()
    advisor = create_user(client, str(dealership_id), firstName="Sandra", lastName="Kundendienst", role="service_advisor",
                          accessRoles=["aftersales"], isDealerManager=False)
    return Betrieb(id=dealership_id, location_id=location_id, category_id=category.id, user_id=uuid.UUID(advisor["id"]))


def make_contact(db: Session, betrieb: Betrieb, *, name: str = "Muster AG", blocked_reason: str | None = None,
                 credit_block_reason: str | None = None,
                 status: ContactLifecycleStatus = ContactLifecycleStatus.ACTIVE,
                 group_id: uuid.UUID | None = None, with_address: bool = True) -> Contact:
    """`blocked_reason` makes the contact «Gesperrt» (KAN-810 Q1); `credit_block_reason` gives it a
    credit block, which does not refuse an order. `with_address` (KAN-964): a domicile address, as
    a customer of a workshop has one — without it «Rechnungsbereit» warns «keine Adresse»."""
    contact = Contact(
        group_id=group_id or betrieb.group_id,
        contact_number=f"K-{uuid.uuid4().hex[:10]}",
        contact_type="business",
        company_name=name,
        language="de",
        lifecycle_status=status,
        blocked=blocked_reason is not None,
        blocked_reason=blocked_reason,
        credit_block=credit_block_reason is not None,
        credit_block_reason=credit_block_reason,
    )
    db.add(contact)
    db.flush()
    if with_address:
        db.add(ContactAddress(
            group_id=contact.group_id, contact_id=contact.id, address_type=AddressType.DOMICILE, is_primary=True,
            address_street="Industriestrasse", address_house_number="12", address_postal_code="8304",
            address_locality="Wallisellen", address_canton="ZH", address_country="CH",
        ))
    db.commit()
    return contact


def make_vehicle(db: Session) -> uuid.UUID:
    record = vehicle_mdm_service.create_vehicle_mdm(db, vin=unique_vin(), catalogue_variant_id=None)
    db.commit()
    return record.id


def create_order(client, betrieb: Betrieb, contact_id: uuid.UUID, vehicle_id: uuid.UUID | None, **extra):
    body = {"locationId": str(betrieb.location_id), "contactId": str(contact_id),
            "vehicleId": str(vehicle_id) if vehicle_id else None, **extra}
    return client.post("/v1/service-orders", json=body, headers=headers(betrieb))


def new_order(client, db: Session, betrieb: Betrieb, **extra) -> dict:
    contact = make_contact(db, betrieb)
    response = create_order(client, betrieb, contact.id, make_vehicle(db), **extra)
    assert response.status_code == 201, response.text
    return response.json()


def add_job(client, betrieb: Betrieb, order: dict, name: str = "Service 30'000 km") -> dict:
    response = client.post(
        f"/v1/service-orders/{order['id']}/jobs", json={"name": name},
        headers=headers(betrieb, if_match=order["version"]),
    )
    assert response.status_code == 201, response.text
    return response.json()


def add_position(client, betrieb: Betrieb, order: dict, job_id: str, **body):
    return client.post(
        f"/v1/service-orders/{order['id']}/jobs/{job_id}/positions", json=body,
        headers=headers(betrieb, if_match=order["version"]),
    )


def labour_by_time(betrieb: Betrieb, time: str, **extra) -> dict:
    return {"kind": "labour_time", "text": "Arbeit", "labourCategoryId": str(betrieb.category_id), "time": time,
            **extra}


def insert_order(db: Session, *, tenant_id: uuid.UUID, contact_id: uuid.UUID, vehicle_id: uuid.UUID,
                 label: str = "Duplicate Keller") -> uuid.UUID:
    """An order row written directly, for the redelivery fixtures that have no
    client (KAN-837): the customer is also the invoice recipient."""

    from app.aftersales.models.service_order import ServiceOrder
    from app.core.base import utcnow

    now = utcnow()
    order = ServiceOrder(
        tenant_id=tenant_id, order_number=f"W-{uuid.uuid4().hex[:8]}", location_id=uuid.uuid4(),
        location_label="Hauptsitz", location_label_refreshed_at=now, order_date=now.date(),
        contact_id=contact_id, contact_label=label, contact_label_refreshed_at=now,
        invoice_recipient_contact_id=contact_id, invoice_recipient_label=label,
        invoice_recipient_label_refreshed_at=now, vehicle_id=vehicle_id, vehicle_label="VW Golf",
        vehicle_label_refreshed_at=now,
    )
    db.add(order)
    db.commit()
    return order.id


def make_car_before_vin(db: Session, betrieb: Betrieb, *, plate: str | None = "ZH 862 001",
                        source: str = "provider") -> uuid.UUID:
    """KAN-862: what the configurator's «find the car» step leaves — a configuration in mode
    `record` identified from the catalogue (Stammnummer or type approval), with the plate and no
    VIN. `source="manual"` makes the typed one the workshop refuses."""

    from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
    from app.vehicle.models.configuration import ConfigurationMatchMethod, ConfigurationMode, ConfigurationSource
    from app.vehicle.schemas.configuration import ConfigurationCreate
    from app.vehicle.services import configuration as configuration_service
    from tests.configuration_test_support import MANUAL_CODED, seed_manual_coded_lists

    if source == "manual":
        seed_manual_coded_lists(db)
        data = ConfigurationCreate(
            source=ConfigurationSource.MANUAL, mode=ConfigurationMode.RECORD, **MANUAL_CODED,
            match_method=ConfigurationMatchMethod.KONTROLLSCHILD, brand_display_name="Subaru",
            model_group_name="Justy", variant_name="G3X", licence_plate=plate,
        )
    else:
        brand = Brand(code=f"b-{uuid.uuid4().hex[:6]}", display_name="Volkswagen")
        db.add(brand)
        db.flush()
        group = ModelGroup(brand_id=brand.id, name="Golf")
        db.add(group)
        db.flush()
        variant = ModelVariant(model_group_id=group.id, name="1.5 TSI Life", model_year_from=2021,
                               vehicle_kind="passenger_car", ps=150, kw=110)
        db.add(variant)
        db.flush()
        data = ConfigurationCreate(
            source=ConfigurationSource.PROVIDER, mode=ConfigurationMode.RECORD,
            match_method=ConfigurationMatchMethod.KONTROLLSCHILD, catalogue_variant_id=variant.id,
            licence_plate=plate,
        )
    configuration = configuration_service.create_configuration(
        db, tenant_id=betrieb.id, actor_id=betrieb.user_id, data=data
    )
    db.commit()
    return configuration.id


def waits_again(db: Session, job_id: str | uuid.UUID) -> None:
    """Puts an accepted job back to «wartet auf Antwort» in the database, as slice 1's reset did
    (ruling 30, check 5) before KAN-1005 PR-6 replaced it: orders recorded before then still hold
    such jobs, so the rules that read a waiting job (with work done or running on it) are still
    proven on that state. The API no longer makes it (an addition is its own job, check 136)."""

    db.execute(
        update(ServiceOrderJob).where(ServiceOrderJob.id == uuid.UUID(str(job_id)))
        .values(answer_state=JobAnswerState.WAITING)
    )
    db.commit()
