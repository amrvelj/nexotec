"""KAN-941 (Anto, 2026-12-03, option A): the group view of the Stock grid finds a car by its
Stammnummer and its current Kontrollschild, as the Betrieb's own view does since KAN-922 —
through the car's vehicle-mdm record (vehicle identity is global). A sister Betrieb's pipeline
car, which has only its configuration, stays private: Vehicle names the caller's configurations
alone. A plate that names a car is a plain read, neither limited nor audited (KAN-1129)."""

import uuid

from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.errors import NotFoundError
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.stock_item import create_stock_item
from app.platform.organisation.models.dealership import DealerGroup
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.vehicle_mdm import VehicleMdm
from tests.configuration_test_support import stock_configuration_id
from tests.inventory.test_inventory_group_listing import _list_group_stock_items, _make_dealership, _params
from tests.plate_support import seed_plate
from tests.stock_support import create_in_stock_item

STAMMNUMMER = "683535588"
PRINTED = "683.535.588"


def _group(db_session):
    group = DealerGroup(name="Group with sisters", group_read_enabled=True)
    db_session.add(group)
    db_session.commit()
    own = _make_dealership(db_session, group, license_number="ZH-1")
    sister = _make_dealership(db_session, group, license_number="ZH-2")
    return group, own, sister


def _search(db_session, group, own, q: str) -> list[str]:
    rows, _cursor, _total, _estimate = _list_group_stock_items(
        db_session, principal_group_id=group.id, requested_group_id=group.id, is_authorized=lambda: True,
        tenant_id=own.id, q=q, params=_params(),
    )
    return sorted(item.stock_number for item, _dealership in rows)


def _in_stock(db_session, dealership, vin: str) -> StockItem:
    return create_in_stock_item(
        db_session, tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="Kia Ceed", condition=StockItemCondition.USED, vin=vin),
    )


def _pipeline(db_session, dealership, *, stammnummer: str) -> StockItem:
    from app.core.auth import create_access_token

    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=dealership.id, group_id=dealership.dealer_group_id, roles=frozenset()
    )
    configuration_id = stock_configuration_id(db_session, token)
    config = db_session.get(VehicleConfiguration, uuid.UUID(configuration_id))
    config.stammnummer = stammnummer
    db_session.commit()
    return create_stock_item(
        db_session, tenant_id=dealership.id, actor_id=None,
        data=StockItemCreate(vehicle_label="x", condition=StockItemCondition.USED, configuration_id=configuration_id),
    )


def test_a_sisters_car_in_stock_is_found_by_its_records_stammnummer_in_both_spellings(db_session):
    group, own, sister = _group(db_session)
    car = _in_stock(db_session, sister, "KNAFX411BH5223456")
    _in_stock(db_session, own, "KNAFX411BH5223457")
    db_session.get(VehicleMdm, car.vehicle_id).stammnummer = STAMMNUMMER
    db_session.commit()

    assert _search(db_session, group, own, STAMMNUMMER) == [car.stock_number]
    assert _search(db_session, group, own, PRINTED) == [car.stock_number]


def test_own_pipeline_car_is_found_by_its_configuration_a_sisters_is_not(db_session):
    group, own, sister = _group(db_session)
    mine = _pipeline(db_session, own, stammnummer=STAMMNUMMER)
    _pipeline(db_session, sister, stammnummer=STAMMNUMMER)

    found = _search(db_session, group, own, PRINTED)

    # Stock numbers restart per Betrieb: the own car's is the only one returned.
    assert found == [mine.stock_number]
    rows, *_ = _list_group_stock_items(
        db_session, principal_group_id=group.id, requested_group_id=group.id, is_authorized=lambda: True,
        tenant_id=own.id, q=PRINTED, params=_params(),
    )
    assert [item.tenant_id for item, _ in rows] == [own.id]


def test_a_sisters_car_is_found_by_its_current_plate(db_session):
    group, own, sister = _group(db_session)
    car = _in_stock(db_session, sister, "KNAFX411BH5223458")
    seed_plate(db_session, vehicle_id=car.vehicle_id, group_id=group.id, plate="ZH 498611")
    audit_rows = len(db_session.scalars(select(AuditEvent)).all())

    assert _search(db_session, group, own, "ZH 498611") == [car.stock_number]

    db_session.expire_all()
    assert len(db_session.scalars(select(AuditEvent)).all()) == audit_rows


def test_a_refused_group_reads_no_plate(db_session):
    """The roster check comes first: a group the caller may not read is 404 before any plate read."""

    group, own, sister = _group(db_session)
    car = _in_stock(db_session, sister, "KNAFX411BH5223460")
    seed_plate(db_session, vehicle_id=car.vehicle_id, group_id=group.id, plate="ZH 498613")
    other = DealerGroup(name="Someone else's", group_read_enabled=True)
    db_session.add(other)
    db_session.commit()

    try:
        _list_group_stock_items(
            db_session, principal_group_id=group.id, requested_group_id=other.id, is_authorized=lambda: True,
            tenant_id=own.id, q="ZH 498613", params=_params(),
        )
    except NotFoundError:
        pass
    else:
        raise AssertionError("another group's listing must be 404")


def test_a_typed_percent_or_underscore_is_a_character_not_a_wildcard(db_session):
    """The group view escapes the search as the own view does (icontains, autoescape)."""

    group, own, sister = _group(db_session)
    _in_stock(db_session, sister, "KNAFX411BH5223461")

    assert _search(db_session, group, own, "%") == []
    assert _search(db_session, group, own, "_") == []


def test_a_whole_vin_finds_the_own_pipeline_car_by_its_configuration_never_a_sisters(db_session):
    """KAN-1263: the VIN branch of `search_targets` names the caller's configurations alone, as the
    Stammnummer's does — a sister's car whose VIN only its configuration carries stays private."""

    vin = "KNAFX411BH5223480"
    group, own, sister = _group(db_session)
    mine = _pipeline(db_session, own, stammnummer="111111111")
    theirs = _pipeline(db_session, sister, stammnummer="222222222")
    for item in (mine, theirs):
        db_session.get(VehicleConfiguration, item.configuration_id).vin = vin
    db_session.commit()

    rows, *_ = _list_group_stock_items(
        db_session, principal_group_id=group.id, requested_group_id=group.id, is_authorized=lambda: True,
        tenant_id=own.id, q=vin, params=_params(),
    )

    assert [(item.tenant_id, item.stock_number) for item, _ in rows] == [(own.id, mine.stock_number)]
