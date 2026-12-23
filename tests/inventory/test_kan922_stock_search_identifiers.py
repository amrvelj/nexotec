"""KAN-922 — the Stock grid's search (and ⌘K's stock cars, which read it) finds
a car by an identifier Stock does not hold: its Stammnummer, typed as stored or
as the Fahrzeugausweis prints it, and its Kontrollschild. Vehicle names the
records and configurations (`vehicle.public.search_targets`, ids only); the
item matches by its `vehicle_id` or `configuration_id`."""

import uuid

from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, create_access_token, decode_token_claims
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.vehicle_mdm import VehicleMdm
from tests.configuration_test_support import stock_configuration_id
from tests.plate_support import seed_plate
from tests.stock_support import promote_created_item
from tests.token_support import dealer_group_of

STAMMNUMMER = "683535588"
PRINTED = "683.535.588"


def _token(
    role: AccessRole = AccessRole.INVENTORY, tenant_id: uuid.UUID | None = None, user_id: uuid.UUID | None = None
) -> str:
    tid = tenant_id or uuid.uuid4()
    return create_access_token(
        user_id=user_id or uuid.uuid4(), tenant_id=tid, group_id=dealer_group_of(str(tid)),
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


def _audit_rows_of(db_session, actor_id: uuid.UUID) -> list[AuditEvent]:
    db_session.expire_all()
    return list(db_session.scalars(select(AuditEvent).where(AuditEvent.actor_id == actor_id)).all())


def _stock_car_with_plate(client, db_session, token: str, vin: str, plate: str) -> dict:
    created = _create(client, db_session, token, "Kia Ceed", vin=vin)
    item = promote_created_item(db_session, stock_item_id=created["id"])
    group_id = uuid.UUID(decode_token_claims(token)["group_id"])
    seed_plate(db_session, vehicle_id=item.vehicle_id, group_id=group_id, plate=plate)
    return created


def test_a_plate_that_names_a_car_finds_it_and_writes_no_audit_row(client, db_session):
    """KAN-1129 (superseding ADR-085): naming the car a plate is on is a plain read."""

    tenant, actor = uuid.uuid4(), uuid.uuid4()
    setup_token = _token(tenant_id=tenant)
    created = _stock_car_with_plate(client, db_session, setup_token, "KNAFX411BH5123458", "ZH 498606")
    token = _token(tenant_id=tenant, user_id=actor)

    assert _search(client, token, "ZH 498606") == [created["stockNumber"]]

    assert _audit_rows_of(db_session, actor) == []


def test_a_plate_matching_no_car_reads_nothing(client, db_session):
    actor = uuid.uuid4()
    token = _token(user_id=actor)
    _create(client, db_session, token, "Kia Ceed")

    assert _search(client, token, "ZH 1") == []
    assert _audit_rows_of(db_session, actor) == []


def test_a_stammnummer_left_on_a_merged_duplicate_finds_the_survivors_stock_car(client, db_session):
    """FR-V-12: a merge moves the stock car onto the survivor; the duplicate may keep its Stammnummer."""

    from app.vehicle.services.vehicle_mdm import create_vehicle_mdm

    token = _token()
    created = _create(client, db_session, token, "Kia Ceed", vin="KNAFX411BH5123460")
    item = promote_created_item(db_session, stock_item_id=created["id"])
    duplicate = create_vehicle_mdm(db_session, vin="KNAFX411BH5123461", catalogue_variant_id=None)
    duplicate.stammnummer = STAMMNUMMER
    duplicate.merged_into_vehicle_id = item.vehicle_id
    db_session.commit()

    assert _search(client, token, PRINTED) == [created["stockNumber"]]


def _set_configuration_vin(db_session, configuration_id: str, vin: str) -> None:
    config = db_session.get(VehicleConfiguration, uuid.UUID(configuration_id))
    config.vin = vin
    db_session.commit()


def test_a_pipeline_car_is_found_by_the_whole_vin_only_its_configuration_carries(client, db_session):
    """KAN-1263: a whole VIN names the Betrieb's configurations carrying it too — in any spelling,
    never by a fragment (the item holds no VIN for the text match to read)."""

    token = _token()
    kia = _create(client, db_session, token, "Kia Ceed")
    _create(client, db_session, token, "VW Golf")
    _set_configuration_vin(db_session, kia["configurationId"], "KNAFX411BH5123470")

    assert _search(client, token, "KNAFX411BH5123470") == [kia["stockNumber"]]
    assert _search(client, token, "knafx411b h5123470") == [kia["stockNumber"]]
    assert _search(client, token, "KNAFX411BH512347") == []


def test_another_betriebs_configuration_with_that_vin_finds_nothing_here(client, db_session):
    mine, theirs = _token(), _token()
    _create(client, db_session, mine, "VW Golf")
    other = _create(client, db_session, theirs, "Kia Ceed")
    _set_configuration_vin(db_session, other["configurationId"], "KNAFX411BH5123471")

    assert _search(client, mine, "KNAFX411BH5123471") == []
    assert _search(client, theirs, "KNAFX411BH5123471") == [other["stockNumber"]]


def test_a_vin_left_on_a_merged_duplicate_finds_the_survivors_stock_car(client, db_session):
    from app.vehicle.services.vehicle_mdm import create_vehicle_mdm

    token = _token()
    created = _create(client, db_session, token, "Kia Ceed", vin="KNAFX411BH5123472")
    item = promote_created_item(db_session, stock_item_id=created["id"])
    duplicate = create_vehicle_mdm(db_session, vin="KNAFX411BH5123473", catalogue_variant_id=None)
    duplicate.merged_into_vehicle_id = item.vehicle_id
    db_session.commit()

    assert _search(client, token, "KNAFX411BH5123473") == [created["stockNumber"]]
