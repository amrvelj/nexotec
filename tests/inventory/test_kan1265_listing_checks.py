"""KAN-1265 PR 5: the listing's checks, met or not — the car page's ✓/✗ chips
under «Nicht publiziert» (the board: «chips for the listing's conditions, ✕
missing / ✓ met … the real list comes from the listing's blocking
conditions»).

- `listing_checks` yields every check that applies to the car: the photos,
  the price, the colour, the body, the km always; the first registration only
  for a car that is not new; the energy label only for a new car under
  2000 km with a vehicle record. A car not yet bought is checked like any
  other (KAN-1264: the lifecycle is no condition).
- The blocking conditions are exactly its unmet checks, in its order — on
  both reads, AutoScout24's (which adds the file's make, model and kind) and
  the website's (which adds a car that left stock and the publishing
  profile's missing items).
- The photos are still asked once.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import event

from app.core.auth import AccessRole, create_access_token
from app.inventory.models.stock_item import StockItemCondition
from app.inventory.models.stock_item_publishing import MarketplaceChannel
from app.inventory.schemas.stock_item import StockItemCreate, StockItemUpdate
from app.inventory.services.listing_conditions import compute_blocking_conditions, listing_checks
from app.inventory.services.listing_identity import marketplace_blocking_conditions, marketplace_listing_checks
from app.inventory.services.pipeline import promote_to_vehicle_mdm
from app.inventory.services.publishing import add_media
from app.inventory.services.stock_item import create_stock_item, update_stock_item
from app.inventory.services.website_listing import blocking_conditions as website_blocking_conditions
from app.inventory.services.website_listing import listing_checks as website_listing_checks
from tests.configuration_test_support import listing_configuration_id
from tests.inventory.test_inventory_invoicing_gate import _make_dealership
from tests.vin_support import unique_vin
from tests.website_listing_support import ready_item, website_ready_dealership

_AS24 = MarketplaceChannel.AUTOSCOUT24


def _headers(tenant_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=uuid.uuid4(),
        roles=frozenset({AccessRole.INVENTORY}), is_dealer_manager=False,
    )
    return {"Authorization": f"Bearer {token}"}


def _pipeline_car(db_session, tenant_id: uuid.UUID, condition=StockItemCondition.NEW):
    item = create_stock_item(
        db_session, tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="Factory order", condition=condition), actor_id=uuid.uuid4(),
    )
    db_session.commit()
    return item


def _car_in_stock(db_session, tenant_id: uuid.UUID, *, condition: StockItemCondition, update: StockItemUpdate):
    item = create_stock_item(
        db_session, tenant_id=tenant_id,
        data=StockItemCreate(
            vehicle_label="Škoda Octavia", condition=condition,
            configuration_id=listing_configuration_id(db_session, tenant_id),
        ),
        actor_id=uuid.uuid4(),
    )
    item = promote_to_vehicle_mdm(db_session, item=item, vin=unique_vin())
    return update_stock_item(db_session, item=item, data=update, actor_id=uuid.uuid4())


def _pairs(checks) -> list[tuple[str, bool]]:
    return [(check.field, check.met) for check in checks]


def test_a_used_car_in_stock_shows_what_it_has_and_what_it_lacks(db_session):
    item = _car_in_stock(
        db_session, uuid.uuid4(), condition=StockItemCondition.USED,
        update=StockItemUpdate(effective_price=Decimal("19900.00"), exterior_colour="Blau metallic", odometer_km=42000),
    )
    item.body_style = None  # its configuration names one (KAN-1310); a provider's with an unmapped code does not
    db_session.commit()

    assert _pairs(listing_checks(db_session, item)) == [
        ("Bilder", False),
        ("Preis", True),
        ("Aussenfarbe", True),
        ("Aufbau", False),
        ("Kilometer", True),
        ("InvSetzJahr", False),
    ]
    assert [c.field for c in compute_blocking_conditions(db_session, item)] == ["Bilder", "Aufbau", "InvSetzJahr"]


def test_a_ready_used_car_meets_every_check(db_session):
    item = _car_in_stock(
        db_session, uuid.uuid4(), condition=StockItemCondition.USED,
        update=StockItemUpdate(
            effective_price=Decimal("19900.00"), exterior_colour="Blau", odometer_km=42000,
            first_registration_date=dt.date(2021, 3, 1),
        ),
    )
    add_media(db_session, item=item, url="https://example.com/photo1.jpg", actor_id=None)

    checks = marketplace_listing_checks(db_session, item, _AS24)

    assert all(check.met for check in checks)
    assert [c.field for c in checks] == [
        "Bilder", "Preis", "Aussenfarbe", "Aufbau", "Kilometer", "InvSetzJahr", "Marke", "Typ", "VehicleType",
    ]
    assert marketplace_blocking_conditions(db_session, item, _AS24) == []


def test_a_new_car_needs_no_first_registration_but_its_energy_label_under_2000_km(db_session):
    item = _car_in_stock(
        db_session, uuid.uuid4(), condition=StockItemCondition.NEW,
        update=StockItemUpdate(effective_price=Decimal("39900.00"), exterior_colour="Weiss", odometer_km=12),
    )

    checks = _pairs(listing_checks(db_session, item))

    assert "InvSetzJahr" not in [field for field, _ in checks]
    assert checks[-1] == ("Energieetikette", False)


def test_a_new_car_over_2000_km_has_no_energy_label_check(db_session):
    item = _car_in_stock(
        db_session, uuid.uuid4(), condition=StockItemCondition.NEW,
        update=StockItemUpdate(odometer_km=2500),
    )

    fields = [field for field, _ in _pairs(listing_checks(db_session, item))]

    assert "Energieetikette" not in fields
    assert "InvSetzJahr" not in fields


def test_a_pipeline_car_is_checked_like_any_other(db_session):
    # KAN-1264: a car not yet bought may be listed, so its lifecycle is no check.
    item = _pipeline_car(db_session, uuid.uuid4())

    checks = _pairs(listing_checks(db_session, item))

    assert checks[0][0] == "Bilder"
    assert "Lagerstatus" not in [field for field, _ in checks]
    assert "Lagerstatus" not in [c.field for c in compute_blocking_conditions(db_session, item)]


def test_the_photos_are_asked_once(db_session, engine):
    item = _car_in_stock(
        db_session, uuid.uuid4(), condition=StockItemCondition.USED, update=StockItemUpdate(odometer_km=1),
    )
    statements: list[str] = []

    def record(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        listing_checks(db_session, item)
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert sum("stock_item_media" in s for s in statements) == 1


def _unmet(checks: list[dict]) -> list[tuple[str, str | None]]:
    return [(c["field"], c.get("code")) for c in checks if not c["met"]]


def _blocking(conditions: list[dict]) -> list[tuple[str, str | None]]:
    return [(c["field"], c.get("code")) for c in conditions]


@pytest.mark.parametrize("kind", ["pipeline", "used_missing", "ready"])
def test_both_reads_carry_checks_whose_unmet_ones_are_the_blocking_list(client, db_session, kind):
    if kind == "ready":
        dealership = website_ready_dealership(db_session)
        tenant_id = dealership.id
        item = ready_item(db_session, dealership)
    else:
        # No publishing profile: the website's read adds its missing items.
        tenant_id = _make_dealership(db_session).id
        item = (
            _pipeline_car(db_session, tenant_id)
            if kind == "pipeline"
            else _car_in_stock(
                db_session, tenant_id, condition=StockItemCondition.USED, update=StockItemUpdate(odometer_km=10),
            )
        )
    db_session.commit()

    marketplace = client.get(f"/v1/inventory/stock-items/{item.id}/publishing/autoscout24", headers=_headers(tenant_id))
    website = client.get(f"/v1/inventory/stock-items/{item.id}/website-listing", headers=_headers(tenant_id))

    for response in (marketplace, website):
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["listingChecks"], body
        assert _unmet(body["listingChecks"]) == _blocking(body["blockingConditions"])
    if kind == "ready":
        assert marketplace.json()["blockingConditions"] == []
        assert all(c["met"] for c in marketplace.json()["listingChecks"])
    else:
        assert "publishingProfile" in [f for f, _ in _unmet(website.json()["listingChecks"])]


def test_the_website_checks_are_the_listings_then_its_own(db_session):
    tenant_id = _make_dealership(db_session).id
    item = _pipeline_car(db_session, tenant_id)

    checks = website_listing_checks(db_session, item)

    assert _pairs(checks)[: len(listing_checks(db_session, item))] == _pairs(listing_checks(db_session, item))
    assert [c.as_blocking() for c in checks if not c.met] == website_blocking_conditions(db_session, item)
