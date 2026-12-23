"""WP-7 PR-8: marketplace publishing (ADR-062)."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest

from app.core.auth import AccessRole, create_access_token
from app.core.errors import BadRequestError, ConflictError
from app.inventory.models.stock_item import StockItemCondition
from app.inventory.models.stock_item_publishing import MarketplaceChannel, PublishingState, StockItemMedia
from app.inventory.schemas.stock_item import StockItemCreate, StockItemUpdate
from app.inventory.services.pipeline import promote_to_vehicle_mdm
from app.inventory.services.publishing import (
    add_media,
    compute_blocking_conditions,
    list_media,
    publish,
    remove_media,
    reorder_media,
    unpublish,
)
from app.inventory.services.stock_item import create_stock_item, update_stock_item
from tests.configuration_test_support import listing_configuration_id
from tests.token_support import dealer_group_of


def _make_ready_item(db_session, tenant_id):
    """A promoted (in_stock), priced item — one blocking condition away
    (no media) from being publishable."""

    item = create_stock_item(
        db_session, tenant_id=tenant_id,
        data=StockItemCreate(
            vehicle_label="Škoda Octavia", condition=StockItemCondition.USED,
            # KAN-925: a listing names the car its configuration names.
            configuration_id=listing_configuration_id(db_session, tenant_id),
        ),
        actor_id=uuid.uuid4(),
    )
    item = promote_to_vehicle_mdm(db_session, item=item, vin="1HGCM82633A004352")
    return update_stock_item(
        db_session,
        item=item,
        data=StockItemUpdate(
            effective_price=Decimal("19900.00"),
            exterior_colour="Blau metallic",
            body_style="Kombi",
            odometer_km=42000,
            first_registration_date=dt.date(2021, 3, 1),
        ),
        actor_id=uuid.uuid4(),
    )


def test_an_ordered_car_not_yet_bought_is_published_once_its_conditions_are_met(db_session):
    """KAN-1264 (ADR-380 (6); Anto, 2026-12-10): a car not yet bought (an
    ordered new car in pipeline, no VIN) takes a sale price and is published
    like any other — the lifecycle is no condition (the «Lagerstatus» one is
    gone), only the per-channel facts are."""
    from app.inventory.models.stock_item import LifecycleStatus

    tenant_id = uuid.uuid4()
    item = create_stock_item(
        db_session, tenant_id=tenant_id,
        data=StockItemCreate(
            vehicle_label="VW ID.4", condition=StockItemCondition.NEW,
            configuration_id=listing_configuration_id(db_session, tenant_id),
        ),
        actor_id=uuid.uuid4(),
    )
    assert "Lagerstatus" not in {c.field for c in compute_blocking_conditions(db_session, item)}
    item = update_stock_item(
        db_session,
        item=item,
        data=StockItemUpdate(effective_price=Decimal("52900.00"), exterior_colour="Weiss", body_style="SUV", odometer_km=10),
        actor_id=uuid.uuid4(),
    )
    add_media(db_session, item=item, url="https://example.com/photo1.jpg", actor_id=None)
    assert compute_blocking_conditions(db_session, item) == []

    row = publish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, actor_id=uuid.uuid4())

    assert row.state == PublishingState.PUBLISHED
    assert item.lifecycle_status == LifecycleStatus.PIPELINE
    assert item.vin is None and item.purchase_price is None


def test_no_photos_and_no_price_are_both_blocking(db_session):
    tenant_id = uuid.uuid4()
    item = create_stock_item(
        db_session, tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="Škoda Octavia", condition=StockItemCondition.USED),
        actor_id=uuid.uuid4(),
    )
    item = promote_to_vehicle_mdm(db_session, item=item, vin="1HGCM82633A004352")
    conditions = compute_blocking_conditions(db_session, item)
    fields = {c.field for c in conditions}
    assert "Bilder" in fields
    assert "Preis" in fields


def test_publish_refused_while_blocking_conditions_remain(db_session):
    tenant_id = uuid.uuid4()
    item = create_stock_item(
        db_session, tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="Factory order", condition=StockItemCondition.NEW),
        actor_id=uuid.uuid4(),
    )
    with pytest.raises(ConflictError):
        publish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, actor_id=uuid.uuid4())


def test_publish_succeeds_once_every_condition_clears(db_session):
    tenant_id = uuid.uuid4()
    item = _make_ready_item(db_session, tenant_id)
    add_media(db_session, item=item, url="https://example.com/photo1.jpg", actor_id=None)

    row = publish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, actor_id=uuid.uuid4())
    assert row.state == PublishingState.PUBLISHED
    assert row.last_published_at is not None


def test_unpublish_requires_explicit_confirm(db_session):
    tenant_id = uuid.uuid4()
    item = _make_ready_item(db_session, tenant_id)
    add_media(db_session, item=item, url="https://example.com/photo1.jpg", actor_id=None)
    publish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, actor_id=uuid.uuid4())

    with pytest.raises(BadRequestError):
        unpublish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, confirm=False, actor_id=uuid.uuid4())

    row = unpublish(db_session, item=item, channel=MarketplaceChannel.AUTOSCOUT24, confirm=True, actor_id=uuid.uuid4())
    assert row.state == PublishingState.NOT_PUBLISHED


def test_media_position_1_is_the_main_image_no_is_main_column_exists(db_session):
    tenant_id = uuid.uuid4()
    item = _make_ready_item(db_session, tenant_id)
    first = add_media(db_session, item=item, url="https://example.com/1.jpg", actor_id=None)
    add_media(db_session, item=item, url="https://example.com/2.jpg", actor_id=None)

    assert first.position == 1
    assert not hasattr(StockItemMedia, "is_main")


def test_reorder_media_changes_the_main_image(db_session):
    tenant_id = uuid.uuid4()
    item = _make_ready_item(db_session, tenant_id)
    first = add_media(db_session, item=item, url="https://example.com/1.jpg", actor_id=None)
    second = add_media(db_session, item=item, url="https://example.com/2.jpg", actor_id=None)

    reordered = reorder_media(db_session, item=item, ordered_media_ids=[second.id, first.id], actor_id=None)
    assert reordered[0].id == second.id
    assert reordered[0].position == 1
    assert reordered[1].id == first.id
    assert reordered[1].position == 2


def test_max_sixteen_images_enforced(db_session):
    tenant_id = uuid.uuid4()
    item = _make_ready_item(db_session, tenant_id)
    for i in range(16):
        add_media(db_session, item=item, url=f"https://example.com/{i}.jpg", actor_id=None)

    with pytest.raises(ConflictError):
        add_media(db_session, item=item, url="https://example.com/one-too-many.jpg", actor_id=None)


def test_remove_media_closes_the_position_gap(db_session):
    tenant_id = uuid.uuid4()
    item = _make_ready_item(db_session, tenant_id)
    first = add_media(db_session, item=item, url="https://example.com/1.jpg", actor_id=None)
    second = add_media(db_session, item=item, url="https://example.com/2.jpg", actor_id=None)
    third = add_media(db_session, item=item, url="https://example.com/3.jpg", actor_id=None)

    remove_media(db_session, item=item, media_id=second.id, actor_id=None)

    remaining = list_media(db_session, tenant_id=tenant_id, stock_item_id=item.id)
    assert [m.id for m in remaining] == [first.id, third.id]
    assert [m.position for m in remaining] == [1, 2]


def test_one_image_too_many_via_api_names_its_reason(client, db_session):
    """KAN-472: the 409 carries `details.reason` and the limit, so the SPA can
    say it in the user's language."""

    tenant_id = uuid.uuid4()
    item = _make_ready_item(db_session, tenant_id)
    for i in range(16):
        add_media(db_session, item=item, url=f"https://example.com/{i}.jpg", actor_id=None)
    token = create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=tenant_id,
        group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.INVENTORY}),
    )

    response = client.post(
        f"/v1/inventory/stock-items/{item.id}/media",
        json={"url": "https://example.com/one-too-many.jpg"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"] == {
        "reason": "too_many_images",
        "stockItemId": str(item.id),
        "maxImages": 16,
    }
