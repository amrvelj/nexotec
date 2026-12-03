"""KAN-922 — the Stock grid's search (and ⌘K's stock cars, which read it) finds
a car by an identifier Stock does not hold: its Stammnummer, typed as stored or
as the Fahrzeugausweis prints it, and its Kontrollschild. Vehicle names the
records and configurations (`vehicle.public.search_targets`, ids only); the
item matches by its `vehicle_id` or `configuration_id`."""

import uuid

from app.core.auth import AccessRole, create_access_token, decode_token_claims
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.vehicle_mdm import VehicleMdm
from tests.configuration_test_support import stock_configuration_id
from tests.plate_support import seed_plate
from tests.stock_support import promote_created_item
from tests.token_support import dealer_group_of

STAMMNUMMER = "683535588"
PRINTED = "683.535.588"


def _token(role: AccessRole = AccessRole.INVENTORY, tenant_id: uuid.UUID | None = None) -> str:
    tid = tenant_id or uuid.uuid4()
    return create_access_token(
        user_id=uuid.uuid4(), tenant_id=tid, group_id=dealer_group_of(str(tid)),
        roles=frozenset({role}), is_dealer_manager=False,
    )


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create(client, db_session, token: str, label: str, vin: str | None = None) -> dict:
    body = {"vehicleLabel": label, "condition": "used", "configurationId": stock_configuration_id(db_session, token)}
    if vin is not None:
        body["vin"] = vin
    created = client.post("/v1/inventory/stock-items", json=body, headers=_headers(token))
    assert created.status_code == 201, created.text
    return created.json()


def _search(client, token: str, q: str) -> list[str]:
    response = client.get("/v1/inventory/stock-items", params={"q": q}, headers=_headers(token))
    assert response.status_code == 200, response.text
    return [item["stockNumber"] for item in response.json()["items"]]


def _set_configuration_stammnummer(db_session, configuration_id: str, stammnummer: str) -> None:
    config = db_session.get(VehicleConfiguration, uuid.UUID(configuration_id))
    config.stammnummer = stammnummer
    db_session.commit()


def test_a_pipeline_car_is_found_by_its_configurations_stammnummer_in_both_spellings(client, db_session):
    token = _token()
    kia = _create(client, db_session, token, "Kia Ceed")
    _create(client, db_session, token, "VW Golf")
    _set_configuration_stammnummer(db_session, kia["configurationId"], STAMMNUMMER)

    assert _search(client, token, STAMMNUMMER) == [kia["stockNumber"]]
    assert _search(client, token, PRINTED) == [kia["stockNumber"]]
    assert _search(client, token, "683.535.589") == []


def test_another_betriebs_configuration_with_that_stammnummer_finds_nothing_here(client, db_session):
    mine, theirs = _token(), _token()
    _create(client, db_session, mine, "VW Golf")
    other = _create(client, db_session, theirs, "Kia Ceed")
    _set_configuration_stammnummer(db_session, other["configurationId"], STAMMNUMMER)

    assert _search(client, mine, PRINTED) == []
    assert _search(client, theirs, PRINTED) == [other["stockNumber"]]


def test_a_car_in_stock_is_found_by_its_records_stammnummer(client, db_session):
    token = _token()
    created = _create(client, db_session, token, "Kia Ceed", vin="KNAFX411BH5123456")
    item = promote_created_item(db_session, stock_item_id=created["id"])
    record = db_session.get(VehicleMdm, item.vehicle_id)
    record.stammnummer = STAMMNUMMER
    db_session.commit()

    assert _search(client, token, PRINTED) == [created["stockNumber"]]


def test_a_car_in_stock_is_found_by_its_current_kontrollschild_in_the_group_only(client, db_session):
    token = _token()
    created = _create(client, db_session, token, "Kia Ceed", vin="KNAFX411BH5123457")
    item = promote_created_item(db_session, stock_item_id=created["id"])
    group_id = uuid.UUID(decode_token_claims(token)["group_id"])
    seed_plate(db_session, vehicle_id=item.vehicle_id, group_id=group_id, plate="ZH 498605")

    assert _search(client, token, "ZH 498605") == [created["stockNumber"]]
    assert _search(client, token, "zh498605") == [created["stockNumber"]]

    # Another group's register never names a car here (ADR-039 as amended).
    other_group_token = _token()
    other_group = uuid.UUID(decode_token_claims(other_group_token)["group_id"])
    assert other_group != group_id
    seed_plate(db_session, vehicle_id=item.vehicle_id, group_id=other_group, plate="BE 111222")
    assert _search(client, token, "BE 111222") == []


def test_free_text_still_matches_stock_number_vin_and_name(client, db_session):
    token = _token()
    first = _create(client, db_session, token, "Škoda Octavia Combi", vin="TMBJJ7NE5L0123456")
    second = _create(client, db_session, token, "Škoda Octavia Combi")

    # A configured car is named by its configuration (ADR-117 (2)): both are «Škoda Octavia Combi».
    assert sorted(_search(client, token, "Octavia")) == sorted([first["stockNumber"], second["stockNumber"]])
    assert _search(client, token, second["stockNumber"]) == [second["stockNumber"]]
    assert _search(client, token, "TMBJJ7NE5L") == [first["stockNumber"]]


def test_the_technician_reads_no_stock_list(client, db_session):
    token = _token(role=AccessRole.TECHNICIAN)
    response = client.get("/v1/inventory/stock-items", params={"q": PRINTED}, headers=_headers(token))
    assert response.status_code == 403, response.text
