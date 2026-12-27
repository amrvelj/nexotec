"""KAN-1612 — an advisor's own value on a provider configuration survives the first save, the reopening and the
next save (FR-C-03, FR-C-16; ADR-NEW-1612).

Two things lost it. The configurator reopens a configuration and sends back every field `overriddenFields` names,
with the value it finds in `spec` under that name: the read named a field of two words in snake_case
(`weight_empty_kg`), `spec` holds it as `weightEmptyKg`, so the screen sent it as null and the PATCH cleared it. And
the first save sent the advisor's values with the car, where a provider configuration dropped them unread.

`_save_again` is what the screen does with a read (`configuratorDraft.ts`: `draftFromRead`, `pickSpec`).
"""

import uuid
from decimal import Decimal

import pytest
from pydantic.alias_generators import to_camel
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, create_access_token
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.spec_block import SPEC_BLOCK_FIELDS
from app.vehicle.schemas.spec_block import VehicleSpecBlockRead
from tests.configuration_test_support import seed_reference_list


@pytest.fixture()
def tenant_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture()
def variant(db_session) -> ModelVariant:
    brand = Brand(code=f"b-{uuid.uuid4().hex[:6]}", display_name="Volkswagen")
    db_session.add(brand)
    db_session.flush()
    group = ModelGroup(brand_id=brand.id, name="Golf")
    db_session.add(group)
    db_session.flush()
    row = ModelVariant(
        model_group_id=group.id, name="Golf GTI", model_year_from=2021, ps=245, weight_empty_kg=1463, co2_gkm=168,
        base_price=Decimal("42500.00"), fuel_type="petrol", vehicle_class="compact",
    )
    db_session.add(row)
    db_session.commit()
    return row


def _headers(tenant_id: uuid.UUID, **extra: str) -> dict[str, str]:
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=uuid.uuid4(),
        roles=frozenset({AccessRole.SALES}), is_dealer_manager=False,
    )
    return {"Authorization": f"Bearer {token}", **extra}


def _first_save(client, tenant_id: uuid.UUID, variant: ModelVariant, **body):
    return client.post(
        "/v1/configurations",
        json={
            "source": "provider", "mode": "build", "matchMethod": "catalogue_browse",
            "catalogueVariantId": str(variant.id), **body,
        },
        headers=_headers(tenant_id, **{"Idempotency-Key": str(uuid.uuid4())}),
    )


def _reopen(client, tenant_id: uuid.UUID, configuration_id: str) -> dict:
    read = client.get(f"/v1/configurations/{configuration_id}", headers=_headers(tenant_id))
    assert read.status_code == 200, read.text
    return read.json()


def _save_again(client, tenant_id: uuid.UUID, read: dict, **changed) -> dict:
    """The screen's save of a reopened provider configuration: every field named as the advisor's, with the value
    the read holds for that name."""

    saved = client.patch(
        f"/v1/configurations/{read['id']}",
        json={"spec": {name: read["spec"].get(name) for name in read["overriddenFields"]}, **changed},
        headers=_headers(tenant_id, **{"If-Match": str(read["version"])}),
    )
    assert saved.status_code == 200, saved.text
    return saved.json()


def test_the_advisors_values_survive_the_first_save_the_reopening_and_the_next_save(client, tenant_id, variant):
    created = _first_save(client, tenant_id, variant, spec={"weightEmptyKg": 1500, "ps": 210})
    assert created.status_code == 201, created.text

    reopened = _reopen(client, tenant_id, created.json()["id"])
    assert (reopened["spec"]["weightEmptyKg"], reopened["spec"]["ps"]) == (1500, 210)
    assert sorted(reopened["overriddenFields"]) == ["ps", "weightEmptyKg"]

    _save_again(client, tenant_id, reopened, notes="Winterräder dabei")

    after = _reopen(client, tenant_id, reopened["id"])
    assert (after["spec"]["weightEmptyKg"], after["spec"]["ps"], after["notes"]) == (1500, 210, "Winterräder dabei")
    assert sorted(after["overriddenFields"]) == ["ps", "weightEmptyKg"]


def test_a_configuration_already_stored_reads_in_the_screens_spelling_and_keeps_its_value(
    client, db_session, tenant_id, variant
):
    """The column keeps the model's names (`weight_empty_kg`), as every row written before this one holds them."""

    configuration_id = _first_save(client, tenant_id, variant).json()["id"]
    row = db_session.get(VehicleConfiguration, uuid.UUID(configuration_id))
    row.weight_empty_kg, row.co2_gkm = 1500, 171
    row.overridden_fields = ["weight_empty_kg", "co2_gkm"]
    db_session.commit()

    read = _reopen(client, tenant_id, configuration_id)
    assert read["overriddenFields"] == ["weightEmptyKg", to_camel("co2_gkm")]
    after = _save_again(client, tenant_id, read, notes="geprüft")

    assert (after["spec"]["weightEmptyKg"], after["spec"][to_camel("co2_gkm")]) == (1500, 171)
    db_session.expire_all()
    assert db_session.get(VehicleConfiguration, row.id).overridden_fields == ["weight_empty_kg", "co2_gkm"]


def test_a_field_the_advisor_cleared_stays_cleared_after_reopening_and_saving(client, tenant_id, variant):
    created = _first_save(client, tenant_id, variant, spec={"weightEmptyKg": None})
    assert created.status_code == 201, created.text

    reopened = _reopen(client, tenant_id, created.json()["id"])
    assert (reopened["spec"]["weightEmptyKg"], reopened["overriddenFields"]) == (None, ["weightEmptyKg"])

    after = _save_again(client, tenant_id, reopened, notes="geprüft")
    assert (after["spec"]["weightEmptyKg"], after["overriddenFields"]) == (None, ["weightEmptyKg"])


def test_every_spec_field_is_named_as_the_spec_block_names_it():
    """No field's name in `overriddenFields` may miss its key in `spec`, digits included (`co2Gkm`)."""

    keys = {field.alias for field in VehicleSpecBlockRead.model_fields.values()}
    assert {to_camel(field) for field in SPEC_BLOCK_FIELDS} <= keys


def test_the_first_save_keeps_the_catalogues_value_where_the_advisor_changed_nothing(
    client, db_session, tenant_id, variant
):
    created = _first_save(client, tenant_id, variant, spec={"ps": 245, "weightEmptyKg": 1500})

    assert created.status_code == 201, created.text
    body = created.json()
    # the catalogue's own value sent back is not the advisor's
    assert body["overriddenFields"] == ["weightEmptyKg"]
    assert (body["spec"]["ps"], body["spec"][to_camel("co2_gkm")], body["fuelType"]) == (245, 168, "petrol")
    audit = db_session.scalar(
        select(AuditEvent).where(AuditEvent.entity_id == uuid.UUID(body["id"]), AuditEvent.action == "create")
    )
    # who typed it, and over which value: the one trace of what the catalogue said that day
    assert (audit.before, audit.after["weightEmptyKg"]) == ({"weightEmptyKg": 1463}, 1500)
    assert "ps" not in audit.after


def test_the_first_save_refuses_a_retired_list_value_as_every_later_save_does(client, db_session, tenant_id, variant):
    seed_reference_list(db_session, "vehicle_class", "compact", "large", inactive=("microcar",))

    refused = _first_save(client, tenant_id, variant, spec={"vehicleClass": "microcar"})
    assert refused.status_code == 422, refused.text
    assert db_session.scalar(select(VehicleConfiguration.id)) is None

    taken = _first_save(client, tenant_id, variant, spec={"vehicleClass": "large"})
    assert (taken.json()["spec"]["vehicleClass"], taken.json()["overriddenFields"]) == ("large", ["vehicleClass"])


def test_the_resync_names_its_fields_in_the_same_spelling_and_gives_a_changed_field_back(client, tenant_id, variant):
    created = _first_save(client, tenant_id, variant, spec={"weightEmptyKg": 1500, "ps": 210}).json()
    path = f"/v1/configurations/{created['id']}/resync"

    listed = client.get(path, headers=_headers(tenant_id)).json()
    assert {row["field"]: (row["current"], row["catalogue"], row["overridden"]) for row in listed} == {
        "ps": (210, 245, True), "weightEmptyKg": (1500, 1463, True),
    }

    versioned = _headers(tenant_id, **{"If-Match": str(created["version"])})
    resynced = client.patch(path, json={"fields": ["weightEmptyKg"]}, headers=versioned)
    assert resynced.status_code == 200, resynced.text
    body = resynced.json()
    assert (body["spec"]["weightEmptyKg"], body["spec"]["ps"], body["overriddenFields"]) == (1463, 210, ["ps"])

    # a page loaded before this change still sends the model's name; a name that is neither is refused as sent
    versioned = _headers(tenant_id, **{"If-Match": str(body["version"])})
    unknown = client.patch(path, json={"fields": ["weightOfTheDriver"]}, headers=versioned)
    assert unknown.json()["error"]["details"] == {"reason": "unknown_fields", "fields": ["weightOfTheDriver"]}
    created = _first_save(client, tenant_id, variant, spec={"weightEmptyKg": 1500}).json()
    old_page = client.patch(
        f"/v1/configurations/{created['id']}/resync", json={"fields": ["weight_empty_kg"]},
        headers=_headers(tenant_id, **{"If-Match": str(created["version"])}),
    )
    assert (old_page.json()["spec"]["weightEmptyKg"], old_page.json()["overriddenFields"]) == (1463, [])
