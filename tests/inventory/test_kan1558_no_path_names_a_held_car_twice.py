"""KAN-1558 (Anto's ruling 5 on KAN-1263; ADR-NEW-1558) — a car the Betrieb holds is never named by
a second car in stock, whichever way the VIN arrives. Beside the create (`test_kan1263_held_in_stock.py`)
three paths bring a VIN to a stock car: «Konfiguration zuordnen», a VIN typed later on the
configuration a stock car holds (Vehicle's PATCH, which asks Stock through the composition root) and
the purchase of a factory order with a typed VIN. Each is refused as the create is: 409
`vin_already_in_stock` with the holder, whether that one carries the VIN on the item, on its record
or only on its configuration. Over HTTP, on Postgres."""

import threading
import time
import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.auth import decode_token_claims
from app.core.base import utcnow
from app.inventory.models.stock_item import LifecycleStatus, StockItem, StockItemCondition
from app.inventory.services import stock_holding
from app.inventory.services import stock_item as stock_item_service
from app.inventory.services.pipeline import handle_sales_contract_confirmed
from app.vehicle.models.configuration import ConfigurationMode, VehicleConfiguration
from app.vehicle.models.vehicle_mdm import VehicleMdm
from tests.configuration_test_support import stock_configuration_id
from tests.inventory.test_inventory_purchase_promotes import _auth, _purchase, _token
from tests.race_support import LOCK_WAIT_SECONDS, wait_until_a_backend_waits_on_a_lock
from tests.sales.test_sales_contract_edit import _postgres_only_row_locks
from tests.stock_support import promote_created_item

VIN = "KNAFX411BH5126311"
OTHER_VIN = "KNAFX411BH5126312"


def _tenant(token: str) -> uuid.UUID:
    return uuid.UUID(decode_token_claims(token)["tenant_id"])


def _configuration(db_session, token: str, *, vin: str | None = None, mode=ConfigurationMode.RECORD) -> str:
    configuration_id = stock_configuration_id(db_session, token, mode=mode)
    if vin is not None:
        db_session.get(VehicleConfiguration, uuid.UUID(configuration_id)).vin = vin
        db_session.commit()
    return configuration_id


def _create(client, token: str, configuration_id: str, *, vin: str | None = None, condition: str = "used"):
    body = {"vehicleLabel": "Kia Ceed", "condition": condition, "configurationId": configuration_id}
    return client.post("/v1/inventory/stock-items", json=body | ({"vin": vin} if vin else {}), headers=_auth(token))


def _pipeline_car(client, db_session, token: str, *, vin: str | None = None, configuration_vin: str | None = None) -> dict:
    created = _create(client, token, _configuration(db_session, token, vin=configuration_vin), vin=vin)
    assert created.status_code == 201, created.text
    return created.json()


def _factory_order(client, db_session, token: str) -> dict:
    created = _create(client, token, _configuration(db_session, token, mode=ConfigurationMode.BUILD), condition="new")
    assert created.status_code == 201, created.text
    return created.json()


def _item_without_configuration(db_session, token: str, *, vin: str | None = None) -> StockItem:
    """What the retired hand-typed intake left: «Konfiguration zuordnen» repairs it."""

    item = StockItem(
        tenant_id=_tenant(token), stock_number=f"B-{uuid.uuid4().int % 1_000_000:06d}", vehicle_label="Kia Ceed", vin=vin,
        condition=StockItemCondition.USED, lifecycle_status=LifecycleStatus.PIPELINE,
    )
    db_session.add(item)
    db_session.commit()
    return item


def _attach(client, token: str, item: StockItem, configuration_id: str):
    return client.post(
        f"/v1/inventory/stock-items/{item.id}/configuration", json={"configurationId": configuration_id},
        headers=_auth(token, **{"If-Match": str(item.version)}),
    )


def _type_vin(client, token: str, configuration_id: str, vin: str | None, **more: object):
    """«Konfiguration bearbeiten»: the configurator's PATCH."""

    read = client.get(f"/v1/configurations/{configuration_id}", headers=_auth(token))
    assert read.status_code == 200, read.text
    return client.patch(
        f"/v1/configurations/{configuration_id}", json={"vin": vin, **more},
        headers=_auth(token, **{"If-Match": str(read.json()["version"])}),
    )


def _held_on_the_item(client, db_session, token: str) -> dict:
    return _pipeline_car(client, db_session, token, vin=VIN)


def _held_on_the_record(client, db_session, token: str) -> dict:
    """The holder's record carries the VIN, neither its item nor its configuration does: a merged
    duplicate's VIN, which names the car it was merged into (FR-V-12)."""

    from app.vehicle.services.vehicle_mdm import create_vehicle_mdm

    created = _pipeline_car(client, db_session, token, vin=OTHER_VIN)
    survivor = promote_created_item(db_session, stock_item_id=created["id"]).vehicle_id
    duplicate = create_vehicle_mdm(db_session, vin=VIN, catalogue_variant_id=None)
    duplicate.merged_into_vehicle_id = survivor
    db_session.commit()
    return created


def _held_on_the_configuration(client, db_session, token: str) -> dict:
    return _pipeline_car(client, db_session, token, configuration_vin=VIN)


HOLDERS = [
    pytest.param(_held_on_the_item, id="item"),
    pytest.param(_held_on_the_record, id="record"),
    pytest.param(_held_on_the_configuration, id="configuration"),
]


def _refused_for(response, holder: dict) -> None:
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"] == {
        "reason": "vin_already_in_stock", "stockItemId": holder["id"], "stockNumber": holder["stockNumber"],
    }


# -- «Konfiguration zuordnen»


@pytest.mark.parametrize("held", HOLDERS)
def test_attaching_a_configuration_of_a_held_car_is_refused(client, db_session, held):
    token = _token(client)
    holder = held(client, db_session, token)
    item = _item_without_configuration(db_session, token)

    response = _attach(client, token, item, _configuration(db_session, token, vin=VIN))

    _refused_for(response, holder)
    db_session.expire_all()
    stored = db_session.get(StockItem, item.id)
    assert (stored.configuration_id, stored.vehicle_label, stored.version) == (None, "Kia Ceed", 1)


def test_attaching_the_cars_own_configuration_is_taken(client, db_session):
    """The item's own VIN is no second car, and neither is another Betrieb's or one that left stock."""

    token, elsewhere = _token(client), _token(client)
    _held_on_the_item(client, db_session, elsewhere)
    left = _item_without_configuration(db_session, token, vin=VIN)
    left.left_stock_at = utcnow()
    db_session.commit()
    item = _item_without_configuration(db_session, token, vin=VIN)

    response = _attach(client, token, item, _configuration(db_session, token, vin=VIN))

    assert response.status_code == 200, response.text


def test_a_car_that_left_stock_still_takes_its_configuration_while_it_is_back_in_stock(client, db_session):
    """KAN-463: the record of a sold car keeps its data. Sold, then bought back as a new item, the
    sold row is no second car in stock."""

    token = _token(client)
    sold = _item_without_configuration(db_session, token, vin=VIN)
    sold.left_stock_at = utcnow()
    db_session.commit()
    _held_on_the_item(client, db_session, token)

    response = _attach(client, token, sold, _configuration(db_session, token, vin=VIN))

    assert response.status_code == 200, response.text


# -- a VIN typed later on the configuration a stock car holds


@pytest.mark.parametrize("held", HOLDERS)
def test_typing_a_held_cars_vin_on_a_stock_cars_configuration_is_refused(client, db_session, held):
    token = _token(client)
    holder = held(client, db_session, token)
    ordered = _factory_order(client, db_session, token)

    response = _type_vin(client, token, ordered["configurationId"], f" {VIN.lower()} ", exteriorColour="Rot")

    _refused_for(response, holder)
    db_session.expire_all()
    configuration = db_session.get(VehicleConfiguration, uuid.UUID(ordered["configurationId"]))
    assert (configuration.vin, configuration.exterior_colour, configuration.version) == (None, None, 1)


def test_a_vin_no_other_car_carries_is_saved(client, db_session):
    token, elsewhere = _token(client), _token(client)
    _held_on_the_item(client, db_session, elsewhere)
    ordered = _factory_order(client, db_session, token)

    typed = _type_vin(client, token, ordered["configurationId"], VIN)
    corrected = _type_vin(client, token, ordered["configurationId"], OTHER_VIN)
    emptied = _type_vin(client, token, ordered["configurationId"], None)

    assert [r.status_code for r in (typed, corrected, emptied)] == [200, 200, 200], typed.text


def test_the_vin_the_car_was_taken_in_with_is_typed_back(client, db_session):
    """KAN-575: the item keeps the VIN it was created with while its configuration's is corrected; the
    car itself never refuses its own VIN."""

    token = _token(client)
    car = _pipeline_car(client, db_session, token, vin=VIN, configuration_vin=VIN)

    assert _type_vin(client, token, car["configurationId"], OTHER_VIN).status_code == 200
    back = _type_vin(client, token, car["configurationId"], VIN)

    assert back.status_code == 200, back.text


def test_a_save_that_leaves_the_vin_as_it_is_is_never_held(client, db_session):
    """Two trade-ins of one car (one valuation may back several contracts: Anto, KAN-101) both carry its
    VIN; their other fields stay editable, and the VIN sent back unchanged is no new one."""

    token = _token(client)
    first, _second = _two_contracts_taking_in_one_car(db_session, token)

    response = _type_vin(client, token, str(first.configuration_id), VIN, exteriorColour="Rot")

    assert response.status_code == 200, response.text
    assert response.json()["exteriorColour"] == "Rot"


def test_a_configuration_no_stock_car_holds_takes_any_vin(client, db_session):
    """An offer's or a valuation's configuration describes a car that is not taken in: a valuation of
    our own stock car carries its VIN."""

    token = _token(client)
    _held_on_the_item(client, db_session, token)

    response = _type_vin(client, token, _configuration(db_session, token), VIN)

    assert response.status_code == 200, response.text


@pytest.mark.parametrize("gone", ["left_stock", "deleted"])
def test_a_configuration_whose_car_is_no_longer_in_stock_takes_any_vin(client, db_session, gone):
    token = _token(client)
    ordered = _factory_order(client, db_session, token)
    _held_on_the_item(client, db_session, token)
    if gone == "deleted":
        deleted = client.delete(
            f"/v1/inventory/stock-items/{ordered['id']}", headers=_auth(token, **{"If-Match": str(ordered["version"])})
        )
        assert deleted.status_code == 204, deleted.text
    else:
        db_session.get(StockItem, uuid.UUID(ordered["id"])).left_stock_at = utcnow()
        db_session.commit()

    response = _type_vin(client, token, ordered["configurationId"], VIN)

    assert response.status_code == 200, response.text


# -- the purchase of a factory order with a typed VIN


@pytest.mark.parametrize("held", HOLDERS)
def test_booking_a_factory_order_with_a_held_cars_vin_is_refused(client, db_session, held):
    token = _token(client)
    holder = held(client, db_session, token)
    records_before = db_session.query(VehicleMdm).count()
    ordered = _factory_order(client, db_session, token)

    response = _purchase(client, token, ordered, vin=VIN)

    _refused_for(response, holder)
    db_session.expire_all()
    stored = db_session.get(StockItem, uuid.UUID(ordered["id"]))
    assert (stored.lifecycle_status, stored.vin, stored.purchase_price) == (LifecycleStatus.PIPELINE, None, None)
    # ADR-103: refused before vehicle-mdm is touched.
    assert db_session.query(VehicleMdm).count() == records_before


def test_booking_a_factory_order_with_its_own_vin_is_taken(client, db_session):
    token, elsewhere = _token(client), _token(client)
    _held_on_the_configuration(client, db_session, elsewhere)
    ordered = _factory_order(client, db_session, token)

    response = _purchase(client, token, ordered, vin=VIN)

    assert response.status_code == 200, response.text
    assert (response.json()["vin"], response.json()["lifecycleStatus"]) == (VIN, "in_stock")


def _two_contracts_taking_in_one_car(db_session, token: str, *, with_configuration: bool = True) -> tuple[StockItem, StockItem]:
    """KAN-101 (Anto): one valuation backs two contracts; each confirmation takes the car in."""

    configuration_id = _configuration(db_session, token, vin=VIN) if with_configuration else None
    items = []
    for _ in range(2):
        contract_id = uuid.uuid4()
        trade_in = {"vehicleLabel": "Kia Ceed", "condition": "used", "vin": VIN}
        if configuration_id is not None:
            trade_in["configurationId"] = configuration_id
        handle_sales_contract_confirmed(
            db_session, tenant_id=_tenant(token),
            payload={"contractId": str(contract_id), "vehicleSource": "existing", "manualConfiguration": None, "tradeIn": trade_in},
        )
        db_session.commit()
        items.append(db_session.query(StockItem).filter_by(pipeline_ref=f"contract:{contract_id}:trade_in").one())
    return items[0], items[1]


@pytest.mark.parametrize("with_configuration", [True, False])
def test_one_of_two_trade_ins_of_one_car_is_still_bought_and_the_other_refused(client, db_session, with_configuration):
    """Anto's ruling stands: the same car may be in pipeline twice when two contracts rest on one
    valuation, never twice in stock. The VIN is the one the contract (and its configuration) brought,
    so buying the first is no second naming of the car."""

    token = _token(client)
    first, second = _two_contracts_taking_in_one_car(db_session, token, with_configuration=with_configuration)
    if not with_configuration:
        # The other one's configuration was assigned since: it alone carries the VIN outside the contract.
        second.configuration_id = uuid.UUID(_configuration(db_session, token, vin=VIN))
        db_session.commit()
    sent = {"vin": VIN}

    bought = _purchase(client, token, {"id": str(first.id), "version": first.version}, **sent)
    refused = _purchase(client, token, {"id": str(second.id), "version": second.version}, **sent)

    assert bought.status_code == 200, bought.text
    _refused_for(refused, bought.json())


# -- the locks: the (Betrieb, configuration) one first, then the (Betrieb, VIN) one


def _in_thread(result: dict, key: str, call) -> threading.Thread:
    thread = threading.Thread(target=lambda: result.update({key: call()}))
    thread.start()
    return thread


@_postgres_only_row_locks
@pytest.mark.parametrize("path", ["attach", "type", "book"])
def test_each_path_waits_for_a_create_naming_the_same_car_and_is_then_refused(client, db_session, engine, path):
    """The other car is taken in by its configuration's VIN and not committed yet. No index tells the
    two apart: the path waits for the VIN's lock, then sees the item and is refused."""

    token = _token(client)
    taken_in = _configuration(db_session, token, vin=VIN)
    if path == "attach":
        item, configuration_id = _item_without_configuration(db_session, token), _configuration(db_session, token, vin=VIN)
        send = lambda: _attach(client, token, item, configuration_id)
    else:
        ordered = _factory_order(client, db_session, token)
        send = (
            (lambda: _type_vin(client, token, ordered["configurationId"], VIN))
            if path == "type"
            else (lambda: _purchase(client, token, ordered, vin=VIN))
        )
    result: dict = {}

    holding = Session(bind=engine)
    try:
        stock_holding.lock_vin(holding, tenant_id=_tenant(token), vin=VIN)
        holder = StockItem(
            tenant_id=_tenant(token), stock_number="B-900001", vehicle_label="Kia Ceed", condition=StockItemCondition.USED,
            lifecycle_status=LifecycleStatus.PIPELINE, configuration_id=uuid.UUID(taken_in),
        )
        holding.add(holder)
        holding.flush()
        expected = {"id": str(holder.id), "stockNumber": "B-900001"}
        sender = _in_thread(result, "response", send)
        wait_until_a_backend_waits_on_a_lock(engine, f"«{path}» did not wait for the VIN's lock")
        holding.commit()
        sender.join(LOCK_WAIT_SECONDS)
    finally:
        holding.close()

    _refused_for(result["response"], expected)


@_postgres_only_row_locks
@pytest.mark.parametrize("path", ["create", "attach"])
def test_a_car_is_judged_by_the_vin_its_configuration_has_once_the_edit_before_it_is_saved(client, db_session, engine, path):
    """«Konfiguration bearbeiten» gives the configuration a held car's VIN while no stock car holds it yet,
    and is not committed; the create or the attach taking that configuration waits for it (the configuration's
    lock), then reads the VIN as it is now."""

    token = _token(client)
    holder = _held_on_the_item(client, db_session, token)
    configuration_id = _configuration(db_session, token)
    item = _item_without_configuration(db_session, token)
    send = (
        (lambda: _create(client, token, configuration_id))
        if path == "create"
        else (lambda: _attach(client, token, item, configuration_id))
    )
    result: dict = {}

    editing = Session(bind=engine)
    try:
        stock_item_service._lock_configuration(editing, tenant_id=_tenant(token), configuration_id=uuid.UUID(configuration_id))
        editing.get(VehicleConfiguration, uuid.UUID(configuration_id)).vin = VIN
        editing.flush()
        sender = _in_thread(result, "response", send)
        wait_until_a_backend_waits_on_a_lock(engine, f"the {path} did not wait for the configuration's lock")
        editing.commit()
        sender.join(LOCK_WAIT_SECONDS)
    finally:
        editing.close()

    _refused_for(result["response"], holder)


@_postgres_only_row_locks
def test_a_create_and_an_edit_of_one_configuration_never_deadlock(client, db_session, engine):
    """Both take the configuration's lock, then the VIN's. Taken in opposite orders (the create took the
    VIN's first until KAN-1558), each would hold what the other waits for."""

    token = _token(client)
    configuration_id = _configuration(db_session, token, vin=VIN)
    result: dict = {}

    holding = Session(bind=engine)
    try:
        for vin in (VIN, OTHER_VIN):
            stock_holding.lock_vin(holding, tenant_id=_tenant(token), vin=vin)
        creating = _in_thread(result, "create", lambda: _create(client, token, configuration_id))
        wait_until_a_backend_waits_on_a_lock(engine, "the create did not wait")
        editing = _in_thread(result, "edit", lambda: _type_vin(client, token, configuration_id, OTHER_VIN))
        time.sleep(0.8)
        holding.commit()
        creating.join(LOCK_WAIT_SECONDS)
        editing.join(LOCK_WAIT_SECONDS)
    finally:
        holding.close()

    assert result["create"].status_code == 201, result["create"].text
    assert result["edit"].status_code == 200, result["edit"].text
