"""KAN-950 — «Neuer Auftrag» found a car by its VIN, plate or vehicle number only: «Kia» or
«golf» found nothing, although every hit now names the car by its catalogue match (KAN-949).
The vehicle search's free text (`GET /v1/vehicle-mdm/search?q=…`, the `filtered` page) matches
the record's make and model too, case-insensitively and by part of the word; a record not
matched to the catalogue is found by its own identifiers as before."""

import uuid

from app.core.auth import create_access_token
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.public import create_or_get_vehicle_mdm
from tests.group_vehicle_support import known_to_group
from tests.token_support import dealer_group_of

# The caller's Betrieb: its group knows the cars the list tests make (KAN-1339).
TENANT = uuid.uuid4()


def _headers() -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=TENANT,
        group_id=dealer_group_of(str(TENANT)),
        roles=frozenset(),
        is_dealer_manager=True,
    )
    return {"Authorization": f"Bearer {token}"}


def _variant(db, brand_name: str, model_name: str) -> ModelVariant:
    brand = Brand(code=f"b-{uuid.uuid4().hex[:6]}", display_name=brand_name)
    db.add(brand)
    db.flush()
    group = ModelGroup(brand_id=brand.id, name=model_name)
    db.add(group)
    db.flush()
    variant = ModelVariant(model_group_id=group.id, name="Basis", model_year_from=2019)
    db.add(variant)
    db.commit()
    return variant


def _found(client, q: str) -> set[str]:
    response = client.get("/v1/vehicle-mdm/search", params={"q": q}, headers=_headers())
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["resolved"] is None and body["pickerCandidates"] == []
    return {item["vin"] for item in body["filtered"]["items"]}


def test_a_car_is_found_by_its_make_or_its_model(client, db_session):
    kia = _variant(db_session, "Kia", "Sportage")
    vw = _variant(db_session, "Volkswagen", "Golf")
    create_or_get_vehicle_mdm(db_session, vin="U5YH5814ALL099999", catalogue_variant_id=kia.id)
    create_or_get_vehicle_mdm(db_session, vin="WVWZZZAUZLW950001", catalogue_variant_id=vw.id)
    create_or_get_vehicle_mdm(db_session, vin="WVWZZZAUZLW950002")  # not matched to the catalogue
    known_to_group(db_session, dealer_group_of(str(TENANT)))

    assert _found(client, "Kia") == {"U5YH5814ALL099999"}
    assert _found(client, "golf") == {"WVWZZZAUZLW950001"}
    assert _found(client, "sport") == {"U5YH5814ALL099999"}
    assert _found(client, "volkswagen") == {"WVWZZZAUZLW950001"}
    # The record's own identifiers still filter as before, matched or not.
    assert _found(client, "WVWZZZAUZLW95") == {"WVWZZZAUZLW950001", "WVWZZZAUZLW950002"}
    assert _found(client, "Opel") == set()


def test_the_count_follows_the_make_filter(client, db_session):
    kia = _variant(db_session, "Kia", "Ceed")
    for n in range(3):
        create_or_get_vehicle_mdm(db_session, vin=f"U5YH5814ALL09995{n}", catalogue_variant_id=kia.id)
    create_or_get_vehicle_mdm(db_session, vin="WVWZZZAUZLW950003")
    known_to_group(db_session, dealer_group_of(str(TENANT)))

    response = client.get("/v1/vehicle-mdm/search", params={"q": "kia"}, headers=_headers())
    assert response.status_code == 200, response.text
    assert response.json()["filtered"]["total"] == 3
