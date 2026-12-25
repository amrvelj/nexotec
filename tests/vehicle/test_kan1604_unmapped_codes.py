"""KAN-1604 (Anto, 2026-12-25, option A): a coded field the provider sent and Nexotec has not mapped is told apart
from one the provider did not send. The two reads the screens draw a car from — the catalogue variant and the
configuration — name each such field with our code number, so a screen says «Unbekannt (Code 11)» instead of a dash.

Only a number travels: where the provider sent a word (Euronorm «6d») the field is named without it — «only our code
number, never provider wording». The code map's shape and what a gap is stay as they are (ADR-044, FR-C-10).
"""

import uuid

import pytest
from sqlalchemy import select

from app.core.auth import AccessRole, create_access_token
from app.integration.adapters import identapi_parse as parse
from app.integration.services import resilience
from app.vehicle.models.catalogue import ModelVariant
from app.vehicle.models.configuration import VehicleConfiguration
from app.vehicle.models.provider import MappingGap, ProviderCodeMap, VariantProviderCode
from app.vehicle.services import catalogue_admin, catalogue_sync
from tests import identapi_fixtures as fix
from tests import identapi_support as fx
from tests.configuration_test_support import MANUAL_CODED_JSON, seed_manual_coded_lists
from tests.identapi_support import FakeAutoi
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.vehicle.test_provider_code_map_seed import _seed_migration
from tests.vehicle.test_vehicle_catalogue_sync import _seed_reference_list

PROVIDER = "auto_i_dat"


@pytest.fixture(autouse=True)
def _fresh_adapter_state():
    yield
    fx.uninstall()
    for connection_id in list(resilience._CIRCUITS):
        resilience.reset_circuit(connection_id)


def _seed_code_map(db_session) -> None:
    _seed_migration()._seed(db_session.connection())
    db_session.commit()


def _seen(db_session, *, provider: str = PROVIDER, **overrides) -> ModelVariant:
    """A variant as a single lookup stores it: fuel 99, no gearbox, euro norm «6d»; the size class (4) is no code of
    this file's seed. Everything else is mapped."""

    item = fix.catalog_variant(**{"fuel": "99", "gearbox": None, **overrides})
    master = parse.parse_variant(item)
    assert master is not None
    variant = catalogue_sync.upsert_model_variant(db_session, provider_code=provider, master=master)
    db_session.commit()
    return variant


def _bearer(tenant_id: uuid.UUID, user_id: uuid.UUID | None = None) -> dict[str, str]:
    token = create_access_token(
        user_id=user_id or uuid.uuid4(), tenant_id=tenant_id, group_id=uuid.uuid4(),
        roles=frozenset({AccessRole.SALES}), is_dealer_manager=False,
    )
    return {"Authorization": f"Bearer {token}"}


def _variant_read(client, variant: ModelVariant) -> dict:
    answer = client.get(f"/v1/catalogue/variants/{variant.id}", headers=_bearer(uuid.uuid4()))
    assert answer.status_code == 200, answer.text
    return answer.json()


def _provider_configuration(client, variant: ModelVariant, headers: dict[str, str]) -> dict:
    created = client.post(
        "/v1/configurations",
        json={"source": "provider", "mode": "build", "matchMethod": "catalogue_browse", "catalogueVariantId": str(variant.id)},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return created.json()


def _codes(read: dict) -> dict[str, str | None]:
    return {row["field"]: row["code"] for row in read["unmappedCodes"]}


_EXPECTED = {"fuelType": "99", "vehicleClass": "4", "emissionStandard": None}


def test_a_catalogue_variant_names_what_was_sent_and_not_mapped_and_never_what_was_not_sent(client, db_session):
    _seed_code_map(db_session)
    variant = _seen(db_session)

    read = _variant_read(client, variant)

    assert _codes(read) == _EXPECTED
    assert read["fuelType"] is None and read["transmission"] is None, "both are empty; only the fuel was sent"
    assert "transmission" not in _codes(read)
    assert "6d" not in str(read["unmappedCodes"]), "the provider's word is never sent to a screen"


def test_a_mapped_variant_names_nothing(client, db_session):
    _seed_code_map(db_session)

    read = _variant_read(client, _seen(db_session, fuel="3", category=None, euronorm=None))

    assert read["fuelType"] == "diesel"
    assert read["unmappedCodes"] == []


def test_a_euro_norm_sent_as_a_number_is_the_norm_itself_never_our_code(client, db_session):
    """A provider that writes «6d» sends the norm: its «5» is Euro 5, so no screen may read «Unbekannt (Code 5)»."""

    _seed_code_map(db_session)
    variant = _seen(db_session, fuel="3", category=None, euronorm="5")

    assert _codes(_variant_read(client, variant)) == {"emissionStandard": None}
    config = _provider_configuration(client, variant, _bearer(uuid.uuid4()))
    assert _codes(config) == {"emissionStandard": None}


@pytest.mark.parametrize("zero", [0, "0", "00"])
def test_a_zero_means_unknown_to_the_provider_and_keeps_the_dash(client, db_session, zero):
    """The provider's own convention: 0 is «not known», so nothing was sent that Nexotec could map."""

    _seed_code_map(db_session)
    variant = _seen(db_session, category=zero, consumptionNorm=zero, gearbox=zero, euronorm=zero)

    assert _codes(_variant_read(client, variant)) == {"fuelType": "99"}
    config = _provider_configuration(client, variant, _bearer(uuid.uuid4()))
    assert _codes(config) == {"fuelType": "99"}


def test_a_browsed_page_names_them_per_row(client, db_session, monkeypatch):
    tree = fix.tree_body(fix.tree_brand(models=[{
        "model": "Prüfling", "modelFr": None, "modelGroupKey": fix.DEMO_MODEL_GROUP_KEY,
        "productionYearFrom": "2021", "productionYearTo": "0000",
        "versions": [
            fix.tree_version(fzkey="01911001", version="A", fuel="99", gearbox=None),
            fix.tree_version(fzkey="01911002", version="B"),
        ],
    }]))
    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: tree}))
    _seed_code_map(db_session)

    page = client.get("/v1/catalogue/variants?brand=Testmarke", headers=_bearer(s.connection.tenant_id, s.user.id))

    assert page.status_code == 200, page.text
    assert {v["variantName"]: _codes(v) for v in page.json()["items"]} == {"A": {"fuelType": "99"}, "B": {}}


def test_a_browsed_page_keeps_the_codes_the_brand_tree_does_not_carry(client, db_session, monkeypatch):
    """The brand tree has no size class, euro norm or consumption norm. A page showing a car that was looked up before
    says nothing about them: their codes stay, and so does «Unbekannt» on the car's configuration."""

    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_two_groups()}))
    _seed_code_map(db_session)
    variant = _seen(db_session, fuel="3")
    headers = _bearer(s.connection.tenant_id, s.user.id)
    config = _provider_configuration(client, variant, headers)
    assert _codes(config) == {"vehicleClass": "4", "emissionStandard": None}

    page = client.get("/v1/catalogue/variants?brand=Testmarke", headers=headers)
    assert str(variant.id) in {v["id"] for v in page.json()["items"]}, "the page showed this very car"

    raw = set(db_session.scalars(
        select(VariantProviderCode.code_group).where(VariantProviderCode.model_variant_id == variant.id)
    ))
    assert {"vehicle_class", "emission_standard", "consumption_norm"} <= raw
    again = client.get(f"/v1/configurations/{config['id']}", headers=headers)
    assert _codes(again.json()) == {"vehicleClass": "4", "emissionStandard": None}


@NEEDS_ITS_OWN_CONNECTION
def test_a_configuration_names_them_until_nexotec_maps_the_code(client, db_session):
    _seed_code_map(db_session)
    _seed_reference_list(db_session, "fuel_type", ("petrol", "diesel", "hybrid"))
    variant = _seen(db_session)
    headers = _bearer(uuid.uuid4())
    config = _provider_configuration(client, variant, headers)
    assert _codes(config) == _EXPECTED

    gap = db_session.scalars(select(MappingGap).where(MappingGap.code_group == "fuel_type")).one()
    catalogue_admin.resolve_gap(
        db_session, gap=gap, canonical_list_code="fuel_type", canonical_value_code="hybrid", actor_id=uuid.uuid4()
    )

    read = client.get(f"/v1/configurations/{config['id']}", headers=headers).json()
    assert read["fuelType"] == "hybrid"
    assert _codes(read) == {"vehicleClass": "4", "emissionStandard": None}


def test_a_field_the_advisor_set_or_cleared_is_theirs_and_names_nothing(client, db_session):
    _seed_code_map(db_session)
    _seed_reference_list(db_session, "vehicle_class", ("compact",))
    variant = _seen(db_session)
    headers = _bearer(uuid.uuid4())
    config = _provider_configuration(client, variant, headers)

    chosen = client.patch(
        f"/v1/configurations/{config['id']}", json={"spec": {"vehicleClass": "compact"}},
        headers={**headers, "If-Match": str(config["version"])},
    ).json()
    assert "vehicleClass" not in _codes(chosen)
    cleared = client.patch(
        f"/v1/configurations/{config['id']}", json={"spec": {"vehicleClass": None}},
        headers={**headers, "If-Match": str(chosen["version"])},
    ).json()
    assert cleared["spec"]["vehicleClass"] is None
    assert _codes(cleared) == {"fuelType": "99", "emissionStandard": None}


def test_a_manual_configuration_names_nothing(client, db_session):
    seed_manual_coded_lists(db_session)
    created = client.post(
        "/v1/configurations",
        json={"source": "manual", "mode": "build", "matchMethod": "manual", **MANUAL_CODED_JSON},
        headers=_bearer(uuid.uuid4()),
    )
    assert created.status_code == 201, created.text
    assert created.json()["unmappedCodes"] == []


def test_a_value_the_catalogue_holds_by_now_is_not_unmapped(client, db_session):
    """A visit filled the variant after the configuration was taken: that is «mit dem Katalog abgleichen»'s, not a
    code waiting to be mapped."""

    _seed_code_map(db_session)
    variant = _seen(db_session)
    headers = _bearer(uuid.uuid4())
    config = _provider_configuration(client, variant, headers)
    variant.fuel_type = "hybrid"
    db_session.commit()

    read = client.get(f"/v1/configurations/{config['id']}", headers=headers).json()
    assert read["fuelType"] is None
    assert "fuelType" not in _codes(read)


def test_a_motorcycles_drive_is_named_as_its_engine_cycle_never_as_a_drivetrain(client, db_session):
    _seed_code_map(db_session)
    variant = _seen(db_session, fzkey="03911001", type="03", drive="77", fuel="3", body=None, category=None, euronorm=None)
    assert variant.vehicle_kind == "motorcycle"
    assert _codes(_variant_read(client, variant)) == {"engineCycle": "77"}

    # Its kind was mapped after the visit: `drive` still sits under `drivetrain` until the next one.
    row = db_session.scalars(
        select(VariantProviderCode).where(
            VariantProviderCode.model_variant_id == variant.id, VariantProviderCode.code_group == "engine_cycle"
        )
    ).one()
    row.code_group = "drivetrain"
    db_session.commit()
    assert _codes(_variant_read(client, variant)) == {}, "a motorcycle has no drive layout (R-C-5)"


def test_a_row_without_a_vehicle_kind_has_no_gap_and_names_nothing(client, db_session):
    """The vocabulary is per kind: a code read under none cannot be mapped and is no gap, so no screen promises it."""

    _seed_code_map(db_session)
    variant = _seen(db_session, type=None, fzkey="01911777")
    assert db_session.scalars(select(MappingGap)).all() == []
    assert _variant_read(client, variant)["unmappedCodes"] == []


def test_two_providers_codes_for_one_field_name_one_in_a_fixed_order(client, db_session):
    _seed_code_map(db_session)
    variant = _seen(db_session, category=None, euronorm=None)
    db_session.add(VariantProviderCode(
        model_variant_id=variant.id, provider="auto_i_dat_mock", vehicle_kind="01", code_group="fuel_type", provider_code="55",
    ))
    db_session.commit()
    assert _variant_read(client, variant)["unmappedCodes"] == [{"field": "fuelType", "code": "99"}]


def test_the_code_map_is_untouched_by_reading(client, db_session):
    """Reading an unmapped field files nothing and maps nothing: the queue stays the one place to correct it."""

    _seed_code_map(db_session)
    variant = _seen(db_session)
    config = _provider_configuration(client, variant, _bearer(uuid.uuid4()))
    gaps = {(g.code_group, g.provider_code): g.occurrences for g in db_session.scalars(select(MappingGap))}
    maps = len(db_session.scalars(select(ProviderCodeMap.id)).all())

    _variant_read(client, variant)

    db_session.expire_all()
    assert {(g.code_group, g.provider_code): g.occurrences for g in db_session.scalars(select(MappingGap))} == gaps
    assert len(db_session.scalars(select(ProviderCodeMap.id)).all()) == maps
    stored = db_session.get(VehicleConfiguration, uuid.UUID(config["id"]))
    assert stored is not None and stored.fuel_type is None, "the raw code is never written as a value"
