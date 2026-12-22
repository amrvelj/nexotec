"""KAN-1292: `stock_item.vehicle_label` is NOT NULL, yet a blank text was
stored — `PATCH {"vehicleLabel": ""}` on a car without a configuration saved
an empty name. A blank or whitespace-only name is now refused at the write,
on create and on update: 422 `vehicle_label_blank`, field `vehicleLabel`
(the screen says it in DE/FR/IT/EN by that key). On Postgres."""

import uuid

import pytest

from app.core.errors import UnprocessableEntityError
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.stock_item import create_stock_item
from tests.inventory.test_inventory_configuration_intake import _hand_typed_item, _headers

REFUSAL = {"reason": "vehicle_label_blank", "field": "vehicleLabel"}


@pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
def test_a_patch_may_not_blank_a_cars_name(client, db_session, blank):
    tenant_id = uuid.uuid4()
    item = _hand_typed_item(db_session, tenant_id)
    db_session.commit()

    refused = client.patch(
        f"/v1/inventory/stock-items/{item.id}",
        json={"vehicleLabel": blank},
        headers={**_headers(tenant_id), "If-Match": str(item.version)},
    )

    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["details"] == REFUSAL
    db_session.expire_all()
    row = db_session.get(StockItem, item.id)
    assert row is not None
    assert (row.vehicle_label, row.version) == ("VW Golf 8 GTI", item.version)


def test_a_patch_with_a_name_still_renames(client, db_session):
    tenant_id = uuid.uuid4()
    item = _hand_typed_item(db_session, tenant_id)
    db_session.commit()

    renamed = client.patch(
        f"/v1/inventory/stock-items/{item.id}",
        json={"vehicleLabel": "VW Golf 8 R"},
        headers={**_headers(tenant_id), "If-Match": str(item.version)},
    )

    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["vehicleLabel"] == "VW Golf 8 R"


@pytest.mark.parametrize("blank", ["", "  "])
def test_a_create_may_not_name_a_car_blank(db_session, blank):
    with pytest.raises(UnprocessableEntityError) as refused:
        create_stock_item(
            db_session, tenant_id=uuid.uuid4(), actor_id=None,
            data=StockItemCreate(vehicle_label=blank, condition=StockItemCondition.USED),
        )

    assert refused.value.details == REFUSAL
