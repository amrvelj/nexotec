"""KAN-949 — the Vehicle 360 header and the Vehicles list name the car: a record's read
(`GET /v1/vehicle-mdm/{id}` and the list page) carries its catalogue match's make and model,
null until it is matched; the list loads the catalogue chain with the page, not per row."""

import uuid

from sqlalchemy import event

from app.core.auth import create_access_token
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.public import create_or_get_vehicle_mdm
from tests.group_vehicle_support import known_to_group, projection_filled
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
    variant = ModelVariant(model_group_id=group.id, name="1.6 T-GDi GT", model_year_from=2019)
    db.add(variant)
    db.commit()
    return variant


def test_the_record_read_names_make_and_model_of_its_catalogue_match(client, db_session):
    variant = _variant(db_session, "Kia", "ProCeed")
    matched, _ = create_or_get_vehicle_mdm(db_session, vin="U5YH2G1AAKL000949", catalogue_variant_id=variant.id)
    bare, _ = create_or_get_vehicle_mdm(db_session, vin="U5YH2G1AAKL000950")

    read = client.get(f"/v1/vehicle-mdm/{matched.id}", headers=_headers())
    assert read.status_code == 200, read.text
    assert (read.json()["make"], read.json()["model"]) == ("Kia", "ProCeed")

    unmatched = client.get(f"/v1/vehicle-mdm/{bare.id}", headers=_headers()).json()
    assert (unmatched["make"], unmatched["model"]) == (None, None)


def test_the_list_names_each_car_and_reads_the_catalogue_with_the_page(client, db_session, engine):
    for n in range(4):
        variant = _variant(db_session, f"Marke {n}", f"Modell {n}")
        create_or_get_vehicle_mdm(db_session, vin=f"U5YH2G1AAKL00096{n}", catalogue_variant_id=variant.id)
    known_to_group(db_session, dealer_group_of(str(TENANT)))
    projection_filled(db_session)
    headers = _headers()

    statements: list[str] = []

    def count(conn, cursor, statement, *args):
        if "vehicle_brand" in statement:
            statements.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    try:
        page = client.get("/v1/vehicle-mdm/search", headers=headers)
    finally:
        event.remove(engine, "before_cursor_execute", count)

    assert page.status_code == 200, page.text
    items = page.json()["filtered"]["items"]
    assert {(i["make"], i["model"]) for i in items} == {(f"Marke {n}", f"Modell {n}") for n in range(4)}
    # One read for the page's cars (KAN-1112: beside the page query, which sorts and counts without the
    # catalogue); no read per row.
    assert len(statements) == 1, statements
