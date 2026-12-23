"""KAN-1263 (2/3; Anto's ruling 5, 22.12.2026) — a car already in the Betrieb's stock is answered
as that car, and is never taken in twice. Every car of the Betrieb that has not left stock counts,
pipeline or in stock, bought or not. `GET /v1/inventory/stock-items/held` names it by a whole VIN
(the item's, its record's, or only its configuration's), Stammnummer, current Kontrollschild or
vehicle-mdm record; «not held» is an empty list, never 403/404. The create checks the VIN whatever
the client sends: without `vin`, its configuration's ISO VIN is the car's. Over HTTP, on Postgres."""

import threading
import time
import uuid

from sqlalchemy.orm import Session

from app.core.auth import AccessRole, create_access_token, decode_token_claims
from app.core.base import utcnow
from app.inventory.models.stock_item import LifecycleStatus, StockItem, StockItemCondition
from app.inventory.services import stock_holding
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.vehicle_mdm import VehicleMdm
from tests.configuration_test_support import stock_configuration_id
from tests.plate_support import seed_plate
from tests.race_support import LOCK_WAIT_SECONDS
from tests.sales.test_sales_contract_edit import _postgres_only_row_locks
from tests.stock_support import promote_created_item
from tests.token_support import dealer_group_of

HELD = "/v1/inventory/stock-items/held"
VIN = "KNAFX411BH5126301"
OTHER_VIN = "KNAFX411BH5126302"
STAMMNUMMER = "683535577"


def _token(role: AccessRole = AccessRole.INVENTORY, tenant_id: uuid.UUID | None = None, **claims) -> str:
    tid = tenant_id or uuid.uuid4()
    return create_access_token(
        user_id=uuid.uuid4(), tenant_id=tid, group_id=dealer_group_of(str(tid)),
        roles=frozenset({role}), is_dealer_manager=False, **claims,
    )


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _configuration(db_session, token: str, *, vin: str | None = None, stammnummer: str | None = None) -> str:
    configuration_id = stock_configuration_id(db_session, token)
    config = db_session.get(VehicleConfiguration, uuid.UUID(configuration_id))
    config.vin, config.stammnummer = vin, stammnummer
    db_session.commit()
    return configuration_id


def _post(client, token: str, configuration_id: str, vin: str | None = None):
    body = {"vehicleLabel": "Kia Ceed", "condition": "used", "configurationId": configuration_id}
    if vin is not None:
        body["vin"] = vin
    return client.post("/v1/inventory/stock-items", json=body, headers=_headers(token))


def _create(client, db_session, token: str, vin: str | None = None) -> dict:
    created = _post(client, token, stock_configuration_id(db_session, token), vin)
    assert created.status_code == 201, created.text
    return created.json()


def _set_configuration(db_session, item: dict, *, vin: str | None = None, stammnummer: str | None = None) -> None:
    """What «Konfiguration bearbeiten» leaves behind: the identifier on the configuration alone."""

    config = db_session.get(VehicleConfiguration, uuid.UUID(item["configurationId"]))
    config.vin, config.stammnummer = vin, stammnummer
    db_session.commit()


def _held(client, token: str, **params) -> list[dict]:
    response = client.get(HELD, params=params, headers=_headers(token))
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _numbers(client, token: str, **params) -> list[str]:
    return [item["stockNumber"] for item in _held(client, token, **params)]


def test_a_pipeline_car_is_held_by_the_vin_on_its_item_in_any_spelling(client, db_session):
    token = _token()
    kia = _create(client, db_session, token, vin=VIN)
    _create(client, db_session, token, vin=OTHER_VIN)

    [held] = _held(client, token, q=VIN)

    assert held == {
        "stockItemId": kia["id"],
        "stockNumber": kia["stockNumber"],
        "vehicleLabel": kia["vehicleLabel"],
        "vin": VIN,
        "vehicleId": None,
        "createdAt": kia["createdAt"],
        "lifecycleStatus": "pipeline",
    }
    assert _numbers(client, token, q=f" {VIN.lower()[:9]} {VIN.lower()[9:]} ") == [kia["stockNumber"]]


def test_a_pipeline_car_is_held_by_the_vin_only_its_configuration_carries(client, db_session):
    token = _token()
    kia = _create(client, db_session, token)
    _set_configuration(db_session, kia, vin=VIN)

    [held] = _held(client, token, q=VIN)

    assert held["stockItemId"] == kia["id"] and held["vin"] is None


def test_a_car_is_held_by_its_stammnummer_in_both_spellings(client, db_session):
    token = _token()
    pipeline = _create(client, db_session, token)
    _set_configuration(db_session, pipeline, stammnummer=STAMMNUMMER)
    in_stock = _create(client, db_session, token, vin=VIN)
    record = db_session.get(VehicleMdm, promote_created_item(db_session, stock_item_id=in_stock["id"]).vehicle_id)
    record.stammnummer = "683535578"
    db_session.commit()

    assert _numbers(client, token, q=STAMMNUMMER) == [pipeline["stockNumber"]]
    assert _numbers(client, token, q="683.535.578") == [in_stock["stockNumber"]]


def test_a_car_in_stock_is_held_by_its_current_plate_and_by_its_record(client, db_session):
    token = _token()
    created = _create(client, db_session, token, vin=VIN)
    item = promote_created_item(db_session, stock_item_id=created["id"])
    seed_plate(
        db_session, vehicle_id=item.vehicle_id, group_id=uuid.UUID(decode_token_claims(token)["group_id"]),
        plate="ZH 498605",
    )

    assert _numbers(client, token, q="zh498605") == [created["stockNumber"]]
    [held] = _held(client, token, vehicleId=[str(uuid.uuid4()), str(item.vehicle_id)])
    assert held["stockNumber"] == created["stockNumber"]
    assert held["vehicleId"] == str(item.vehicle_id) and held["lifecycleStatus"] == "in_stock"


def test_a_merged_duplicates_id_and_vin_name_the_survivors_stock_car(client, db_session):
    from app.vehicle.services.vehicle_mdm import create_vehicle_mdm

    token = _token()
    created = _create(client, db_session, token, vin=VIN)
    item = promote_created_item(db_session, stock_item_id=created["id"])
    duplicate = create_vehicle_mdm(db_session, vin=OTHER_VIN, catalogue_variant_id=None)
    duplicate.merged_into_vehicle_id = item.vehicle_id
    db_session.commit()

    assert _numbers(client, token, vehicleId=str(duplicate.id)) == [created["stockNumber"]]
    assert _numbers(client, token, q=OTHER_VIN) == [created["stockNumber"]]


def test_a_car_that_left_stock_is_not_held(client, db_session):
    token = _token()
    created = _create(client, db_session, token, vin=VIN)
    item = promote_created_item(db_session, stock_item_id=created["id"])
    vehicle_id = item.vehicle_id
    assert _numbers(client, token, q=VIN) == [created["stockNumber"]]

    db_session.get(StockItem, item.id).left_stock_at = utcnow()
    db_session.commit()

    assert _held(client, token, q=VIN) == []
    assert _held(client, token, vehicleId=str(vehicle_id)) == []


def test_another_betriebs_car_is_an_empty_list_never_403_or_404(client, db_session):
    mine, theirs = _token(), _token()
    with_item_vin = _create(client, db_session, theirs, vin=VIN)
    on_configuration = _create(client, db_session, theirs)
    _set_configuration(db_session, on_configuration, vin=OTHER_VIN, stammnummer=STAMMNUMMER)
    record_id = promote_created_item(db_session, stock_item_id=with_item_vin["id"]).vehicle_id

    for params in ({"q": VIN}, {"q": OTHER_VIN}, {"q": STAMMNUMMER}, {"vehicleId": str(record_id)}):
        assert _held(client, mine, **params) == [], params
    assert _numbers(client, theirs, q=OTHER_VIN) == [on_configuration["stockNumber"]]


def test_part_of_an_identifier_and_no_identifier_hold_nothing(client, db_session):
    token = _token()
    created = _create(client, db_session, token, vin=VIN)
    item = promote_created_item(db_session, stock_item_id=created["id"])
    seed_plate(
        db_session, vehicle_id=item.vehicle_id, group_id=uuid.UUID(decode_token_claims(token)["group_id"]),
        plate="ZH 498605",
    )

    for partial in (VIN[:16], VIN[1:], "ZH 49860", "498605", created["stockNumber"], "Kia", "%", ""):
        assert _held(client, token, q=partial) == [], partial
    assert _held(client, token) == []


def test_more_than_twenty_vehicle_ids_are_refused(client):
    ids = [str(uuid.uuid4()) for _ in range(21)]

    assert client.get(HELD, params={"vehicleId": ids[:20]}, headers=_headers(_token())).status_code == 200
    assert client.get(HELD, params={"vehicleId": ids}, headers=_headers(_token())).status_code == 422


def test_the_route_carries_the_stock_lists_gates(client):
    """As `GET /v1/inventory/stock-items`: 404 without the Sales module, before any role check;
    403 for a role Bestand's read is closed to."""

    unlicensed = _headers(_token(entitlements=frozenset({"aftersales"})))
    technician = _headers(_token(role=AccessRole.TECHNICIAN))

    for path, params in (("/v1/inventory/stock-items", {}), (HELD, {"q": VIN})):
        assert client.get(path, params=params, headers=unlicensed).status_code == 404, path
        assert client.get(path, params=params, headers=technician).status_code == 403, path
    assert client.get(HELD, params={"q": VIN}).status_code == 401


def test_the_answer_names_the_car_and_no_money():
    from app.inventory.schemas.stock_item import StockHoldingRead

    assert set(StockHoldingRead.model_fields) == {
        "stock_item_id", "stock_number", "vehicle_label", "vin", "vehicle_id", "created_at", "lifecycle_status",
    }


# -- the create checks the VIN whatever the client sends


def test_a_create_without_vin_reads_as_before_and_is_held_by_its_configurations_vin(client, db_session):
    token = _token()

    created = _post(client, token, _configuration(db_session, token, vin=VIN))

    assert created.status_code == 201, created.text
    body = created.json()
    # ADR-116: pipeline, no vehicle-mdm record; the VIN stays on the configuration alone.
    assert (body["vin"], body["lifecycleStatus"], body["vehicleId"]) == (None, "pipeline", None)
    assert db_session.query(VehicleMdm).filter(VehicleMdm.vin == VIN).count() == 0
    assert _numbers(client, token, q=VIN) == [body["stockNumber"]]


def test_the_second_of_two_creates_naming_one_car_by_their_configurations_is_refused(client, db_session):
    token = _token()
    first = _post(client, token, _configuration(db_session, token, vin=VIN))
    assert first.status_code == 201, first.text

    refused = _post(client, token, _configuration(db_session, token, vin=VIN.lower()))

    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"] == {
        "reason": "vin_already_in_stock",
        "stockItemId": first.json()["id"],
        "stockNumber": first.json()["stockNumber"],
    }


@_postgres_only_row_locks
def test_a_create_waits_for_another_naming_the_same_car_and_is_then_refused(client, db_session, engine):
    """Two creates of one car, each by its own configuration's VIN: no VIN is stored on either
    item, so no index tells them apart. The second waits for the first (the advisory lock on the
    tenant's VIN), then sees its item and is refused."""

    token = _token()
    tenant_id = uuid.UUID(decode_token_claims(token)["tenant_id"])
    first_configuration = _configuration(db_session, token, vin=VIN)
    second_configuration = _configuration(db_session, token, vin=VIN)
    result: dict = {}

    holding = Session(bind=engine)
    try:
        stock_holding.lock_vin(holding, tenant_id=tenant_id, vin=VIN)
        holder = StockItem(
            tenant_id=tenant_id, stock_number="B-900001", vehicle_label="Kia Ceed", condition=StockItemCondition.USED,
            lifecycle_status=LifecycleStatus.PIPELINE, configuration_id=uuid.UUID(first_configuration),
        )
        holding.add(holder)
        holding.flush()
        holder_id = str(holder.id)
        sender = threading.Thread(target=lambda: result.update(response=_post(client, token, second_configuration)))
        sender.start()
        time.sleep(0.8)
        blocked_while_held = sender.is_alive()
        holding.commit()
        sender.join(LOCK_WAIT_SECONDS)
    finally:
        holding.close()

    assert blocked_while_held, "the create did not wait for the VIN's lock"
    response = result["response"]
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"] == {
        "reason": "vin_already_in_stock", "stockItemId": holder_id, "stockNumber": "B-900001",
    }


def test_the_same_configuration_twice_is_still_its_own_refusal(client, db_session):
    token = _token()
    configuration_id = _configuration(db_session, token, vin=VIN)
    assert _post(client, token, configuration_id).status_code == 201

    refused = _post(client, token, configuration_id)

    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"]["reason"] == "configuration_held_by_stock_item"


def test_a_create_without_vin_is_refused_when_its_configurations_vin_is_already_held(client, db_session):
    token = _token()
    holder = _create(client, db_session, token, vin=VIN)

    refused = _post(client, token, _configuration(db_session, token, vin=VIN))

    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"] == {
        "reason": "vin_already_in_stock", "stockItemId": holder["id"], "stockNumber": holder["stockNumber"],
    }


def test_a_create_is_refused_when_an_older_item_holds_the_vin_only_on_its_configuration(client, db_session):
    token = _token()
    holder = _create(client, db_session, token)
    _set_configuration(db_session, holder, vin=VIN)
    expected = {"reason": "vin_already_in_stock", "stockItemId": holder["id"], "stockNumber": holder["stockNumber"]}

    without_vin = _post(client, token, _configuration(db_session, token, vin=VIN))
    with_vin = _post(client, token, stock_configuration_id(db_session, token), VIN)

    assert without_vin.status_code == 409, without_vin.text
    assert without_vin.json()["error"]["details"] == expected
    assert with_vin.status_code == 409, with_vin.text
    assert with_vin.json()["error"]["details"] == expected


def test_another_betriebs_car_with_that_vin_does_not_refuse_the_create(client, db_session):
    mine, theirs = _token(), _token()
    _create(client, db_session, theirs, vin=VIN)
    on_configuration = _create(client, db_session, theirs)
    _set_configuration(db_session, on_configuration, vin=OTHER_VIN)

    assert _post(client, mine, _configuration(db_session, mine, vin=VIN)).status_code == 201
    assert _post(client, mine, _configuration(db_session, mine, vin=OTHER_VIN)).status_code == 201


def test_a_chassis_number_that_is_no_iso_vin_is_not_used(client, db_session):
    """KAN-535: a pre-1981 chassis number is unique only with its make — it neither becomes the
    item's VIN nor refuses a second car."""

    token = _token()

    first = _post(client, token, _configuration(db_session, token, vin="AB12345"))
    second = _post(client, token, _configuration(db_session, token, vin="AB12345"))

    assert first.status_code == 201 and second.status_code == 201, (first.text, second.text)
    assert first.json()["vin"] is None and second.json()["vin"] is None
    assert _held(client, token, q="AB12345") == []
