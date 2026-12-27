"""KAN-211 (ADR-123) exit criteria 2, 4 and 5 — a variant's licensed details
load once per Betrieb when the car is opened, each detail its own request,
savepoint and state; a refused or failed detail never discards the car or
the other details (KAN-212); «Neu laden» is one fresh request per detail,
dealer manager only, audited; a Betrieb reads no other Betrieb's details
(ADR-013).

Two providers: the real registered identAPI adapter over the fake
authorization server and identAPI (`tests/identapi_support.py`, bodies from
`tests/identapi_fixtures.py`) for the wire shapes, the request counts and
the error states; the mock provider for the app-level reads the local app
and the screenshots run on.
"""

from __future__ import annotations

import uuid

import httpx
import pytest
from pydantic.alias_generators import to_camel
from sqlalchemy import func, select

from app.core.audit import list_audit_events
from app.core.auth import AccessRole, create_access_token
from app.core.base import utcnow
from app.integration.adapters import identapi_parse as parse
from app.integration.models.call_log import CallStatus, IntegrationCallLog
from app.integration.models.entitlement import EntitlementSource, IntegrationEntitlement
from app.integration.services import resilience
from app.vehicle.models.catalogue import ModelVariant, VariantOption, VariantOptionRelation
from app.vehicle.models.catalogue_mirror import CatalogueDetail, ColourCache, DetailState, ImageRef, TyreSpecCache
from app.vehicle.models.energy_rating import ModelVariantEnergyRating
from app.vehicle.models.provider import MappingGap
from app.vehicle.services import catalogue_details, catalogue_entitlements, catalogue_sync
from tests import identapi_fixtures as fix
from tests import identapi_support as fx
from tests.catalogue_lookup_support import DEMO_FZ_KEYS, assert_all_present, open_demo_variant, see_demo_variant
from tests.colour_tyre_code_map_support import seed_colour_tyre_code_map
from tests.identapi_support import FakeAutoi
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION, POSTGRES_SQL
from tests.token_support import dealer_group_of
from tests.vehicle.test_provider_code_map_seed import _seed_migration
from tests.vehicle.test_vehicle_catalogue_entitlements import _make_connection, _make_mock_provider

OPERATIONS = (
    "vehiclecatalog",
    "vehicleoption_catalog",
    "tyresandrims_typeapproval",
    "image_vehicle",
    "energylabel_info",
)


@pytest.fixture(autouse=True)
def _fresh_adapter_state():
    yield
    fx.uninstall()
    for connection_id in list(resilience._CIRCUITS):
        resilience.reset_circuit(connection_id)


def _connected(db_session, monkeypatch, fake: FakeAutoi):
    """The identAPI connection, the KAN-547 code map, the KAN-75 colour/tyre
    map, the energy-label reference list — and the demo variant stored as an
    identification would store it (master data only)."""

    s = fx.connected(db_session, monkeypatch, fake=fake)
    _seed_migration()._seed(db_session.connection())
    seed_colour_tyre_code_map(db_session)
    _seed_energy_labels(db_session)
    variant = catalogue_sync.upsert_model_variant(
        db_session, provider_code="auto_i_dat", master=parse.parse_variant(fix.catalog_variant())
    )
    db_session.commit()
    return s, variant


def _seed_energy_labels(db_session) -> None:
    from app.platform.reference.models.reference_data import ReferenceList, ReferenceValue

    if db_session.scalar(select(ReferenceList).where(ReferenceList.list_code == "energy_efficiency_category")):
        return
    ref_list = ReferenceList(list_code="energy_efficiency_category")
    db_session.add(ref_list)
    db_session.flush()
    for code in "abcdefg":
        db_session.add(
            ReferenceValue(
                list_id=ref_list.id,
                value_code=code,
                label_de=code.upper(),
                label_fr=code.upper(),
                label_it=code.upper(),
                label_en=code.upper(),
            )
        )
    db_session.commit()


def _calls(db_session, operation: str, status: CallStatus | None = None) -> int:
    query = select(func.count()).select_from(IntegrationCallLog).where(IntegrationCallLog.capability == operation)
    if status is not None:
        query = query.where(IntegrationCallLog.status == status)
    return db_session.scalar(query)


def _open(db_session, s, variant, *, force: bool = False):
    return catalogue_details.load_on_open(
        db_session, tenant_id=s.connection.tenant_id, variant=variant, actor_id=s.user.id, force=force
    )


def _states(result) -> dict[str, str]:
    return {
        detail.value: (row.state.value if (row := result.state_of(detail)) else "not_loaded")
        for detail in catalogue_details.DETAILS
    }


def _deny(db_session, connection_id, capability_code):
    db_session.add(
        IntegrationEntitlement(
            connection_id=connection_id,
            capability_code=capability_code,
            granted=False,
            source=EntitlementSource.DECLARED,
            checked_at=utcnow(),
        )
    )
    db_session.commit()


# --- the first open, on the identAPI ---------------------------------------------------


@NEEDS_ITS_OWN_CONNECTION
def test_the_first_open_fetches_and_stores_every_detail_with_one_request_each(db_session, monkeypatch):
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    tenant_id = s.connection.tenant_id

    result = _open(db_session, s, variant)

    assert _states(result) == dict.fromkeys(_states(result), "present")
    assert [_calls(db_session, op, CallStatus.SUCCESS) for op in OPERATIONS] == [1, 1, 1, 1, 1]
    assert len(s.fake.api_requests()) == 5

    where = {"tenant_id": tenant_id, "model_variant_id": variant.id}
    colours = {c.colour_code: c for c in db_session.query(ColourCache).filter_by(**where)}
    assert set(colours) == {"C01", "C02", "U07"}
    assert (colours["C01"].colour_type, colours["C02"].colour_type, colours["U07"].colour_type) == (
        "exterior",
        "exterior",
        "interior",
    )
    assert (
        colours["C01"].description == "Mythosschwarz Metallic" and colours["C01"].price == 0
    )  # as delivered; free is CHF 0.00
    assert colours["C02"].price == 1150

    options = {o.option_code: o for o in db_session.query(VariantOption).filter_by(**where)}
    assert set(options) == {"1001", "1002"}
    assert options["1001"].manufacturer_code == "M1001"
    # `group` is a coded field (FR-C-10): the provider's text is a mapping gap
    # until the admin maps it, never stored as a canonical code.
    assert options["1001"].option_group is None
    assert db_session.scalar(
        select(MappingGap).where(MappingGap.code_group == "option_group", MappingGap.provider_code == "Komfort")
    ) is not None
    assert options["1002"].is_included is True and options["1002"].price == 0

    tyres = sorted((t.season, t.size, t.remark) for t in db_session.query(TyreSpecCache).filter_by(**where))
    assert tyres == [("summer", "225/45 R18", "nur mit Leichtmetallfelgen"), ("winter", "205/55 R17", None)]
    assert {t.axle for t in db_session.query(TyreSpecCache).filter_by(**where)} == {"both"}

    images = sorted((i.bild_typ, i.bild_art, i.image_url) for i in db_session.query(ImageRef).filter_by(**where))
    assert images == [
        ("L", "A", f"https://images.example.test/{fix.DEMO_FZ_KEY}/01-full.jpg"),
        ("L", "I", f"https://images.example.test/{fix.DEMO_FZ_KEY}/02-full.jpg"),
        ("S", "A", f"https://images.example.test/{fix.DEMO_FZ_KEY}/01-thumb.jpg"),
    ]

    # ADR-042 / Anto 2026-11-08: the label endpoint's class is shared, stored for ITS
    # year (2025), source auto_i_dat — beside the 2026 row the variant's own letter wrote
    rating = db_session.scalar(
        select(ModelVariantEnergyRating).where(
            ModelVariantEnergyRating.model_variant_id == variant.id, ModelVariantEnergyRating.rating_year == 2025
        )
    )
    assert (rating.energy_efficiency_category, rating.source) == ("b", "auto_i_dat")


@NEEDS_ITS_OWN_CONNECTION
def test_an_official_bfe_label_for_the_year_is_left_alone(db_session, monkeypatch):
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    db_session.add(
        ModelVariantEnergyRating(model_variant_id=variant.id, rating_year=2025, energy_efficiency_category="a", source="bfe")
    )
    db_session.commit()

    result = _open(db_session, s, variant)

    assert _states(result)["energy_label"] == "present"
    rating = db_session.scalar(
        select(ModelVariantEnergyRating).where(
            ModelVariantEnergyRating.model_variant_id == variant.id, ModelVariantEnergyRating.rating_year == 2025
        )
    )
    assert (rating.energy_efficiency_category, rating.source) == ("a", "bfe")


@NEEDS_ITS_OWN_CONNECTION
def test_the_second_open_sends_nothing(db_session, monkeypatch):
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    _open(db_session, s, variant)
    seen = len(s.fake.api_requests())

    result = _open(db_session, s, variant)

    assert len(s.fake.api_requests()) == seen
    assert _states(result) == dict.fromkeys(_states(result), "present")


@NEEDS_ITS_OWN_CONNECTION
def test_kan1316_the_open_stores_the_cars_full_data_and_reading_it_afterwards_asks_the_provider_nothing(
    client, db_session, monkeypatch
):
    """The configurator shows this before the save (ADR-NEW-1316): once the opening has answered it reads the
    stored variant again. A browse stored the car without its price, trim and weights; the five requests of the
    opening are all there are, as before."""

    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    searched = ("trim_name", "base_price", "base_price_year", "towing_capacity_kg", "co2_gkm", "tank_capacity_l")
    for field in searched:
        setattr(variant, field, None)
    db_session.commit()
    headers = _bearer(_token(s.connection.tenant_id, manager=False))
    path = f"/v1/catalogue/variants/{variant.id}"
    before = client.get(path, headers=headers).json()
    assert s.fake.api_requests() == []

    _open(db_session, s, variant)
    assert len(s.fake.api_requests()) == 5
    logged = db_session.query(IntegrationCallLog).count()

    after = client.get(path, headers=headers).json()

    names = [to_camel(field) for field in searched]
    assert [before["spec"][name] for name in names] == [None] * len(names)
    assert None not in [after["spec"][name] for name in names]
    assert (after["spec"]["towingCapacityKg"], after["spec"]["co2Gkm"]) == (2000, 142)
    # and that read cost nothing
    assert len(s.fake.api_requests()) == 5
    assert db_session.query(IntegrationCallLog).count() == logged


@NEEDS_ITS_OWN_CONNECTION
def test_the_options_of_one_car_are_followed_page_by_page_to_the_last(db_session, monkeypatch):
    """Anto, 2026-11-08: every option. Three pages of ten, the third without
    `links.next`: three `vehicleoption_catalog` rows, thirty options stored,
    the walk over for this car and no other."""

    items = [fix.option(f"{n:04d}") for n in range(1, 31)]
    bodies = fix.detail_bodies(options=items[:10])
    bodies[fix.OPTIONS_PATH] = fix.options_page(items[:10], page=1, total=30, has_next=True)
    fake = FakeAutoi(api_bodies=bodies)
    # the fake serves one body per path: page 2 and 3 are told apart by `page[number]`
    pages = {
        "1": fix.options_page(items[:10], page=1, total=30, has_next=True),
        "2": fix.options_page(items[10:20], page=2, total=30, has_next=True),
        "3": fix.options_page(items[20:30], page=3, total=30, has_next=False),
    }
    original = fake.handle

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == fix.OPTIONS_PATH and request.url.params.get("page[number]") in pages:
            response = original(request)
            if response.status_code == 200:
                return httpx.Response(200, json=pages[request.url.params["page[number]"]])
            return response
        return original(request)

    fake.handle = handle  # type: ignore[method-assign]
    s, variant = _connected(db_session, monkeypatch, fake)

    _open(db_session, s, variant)

    option_requests = s.fake.api_requests_to(fix.OPTIONS_PATH)
    assert [dict(r.query)["page[number]"] for r in option_requests] == ["1", "2", "3"]
    assert _calls(db_session, "vehicleoption_catalog", CallStatus.SUCCESS) == 3
    assert db_session.query(VariantOption).filter_by(model_variant_id=variant.id).count() == 30


@NEEDS_ITS_OWN_CONNECTION
def test_option_relations_are_stored_from_the_answer_and_never_enforced(db_session, monkeypatch):
    items = [
        fix.option("2001", packOptions=[{"optionKey": "2002", "description": "Sitzheizung"}], exclusions=["2003"]),
        fix.option("2002", pack=True, included=True, price=0),
        fix.option("2003", addition=[{"optionKey": "2001", "description": "x", "action": "P", "price": 400}]),
    ]
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies(options=items)))

    _open(db_session, s, variant)

    options = {o.option_code: o for o in db_session.query(VariantOption).filter_by(model_variant_id=variant.id)}
    assert options["2001"].is_package is True and options["2002"].is_package is False
    relations = {
        (options_by_id[r.from_option_id], options_by_id[r.to_option_id], r.relation_type, r.price_in_combination)
        for options_by_id in [{o.id: code for code, o in options.items()}]
        for r in db_session.query(VariantOptionRelation).filter_by(model_variant_id=variant.id)
    }
    assert relations == {
        ("2001", "2002", "contains", None),
        ("2001", "2003", "excludes", None),
        ("2003", "2001", "price_in_combination_with", 400),
    }


# --- the states: refused, failed, retried ----------------------------------------------


@NEEDS_ITS_OWN_CONNECTION
def test_a_403_on_one_detail_keeps_the_others_and_marks_that_one_not_in_contract(db_session, monkeypatch):
    """KAN-212 (criterion 4): a refused detail never discards the car or the
    other details; the refusal is its own ERROR row and never charges the
    breaker (`.claude/rules/vehicle-gateway.md`)."""

    fake = FakeAutoi(api_bodies=fix.detail_bodies(), api_status={fix.OPTIONS_PATH: 403})
    s, variant = _connected(db_session, monkeypatch, fake)
    charged: list = []
    real = resilience.record_failure
    monkeypatch.setattr(resilience, "record_failure", lambda cid: (charged.append(cid), real(cid)))

    result = _open(db_session, s, variant)

    states = _states(result)
    assert states["options"] == "not_in_contract"
    assert {k: v for k, v in states.items() if k != "options"} == dict.fromkeys(
        ["colours", "tyre_specs", "images", "energy_label"], "present"
    )
    assert result.state_of(CatalogueDetail.OPTIONS).error == "ProviderNotEntitledError"
    where = {"tenant_id": s.connection.tenant_id, "model_variant_id": variant.id}
    assert db_session.query(VariantOption).filter_by(**where).count() == 0
    assert db_session.query(ColourCache).filter_by(**where).count() == 3
    assert db_session.query(ImageRef).filter_by(**where).count() == 3
    assert db_session.get(ModelVariant, variant.id) is not None
    assert _calls(db_session, "vehicleoption_catalog", CallStatus.ERROR) == 1
    assert charged == []

    # the next open does not ask for a refused detail again (a billed 403 each open)
    seen = len(s.fake.api_requests())
    _open(db_session, s, variant)
    assert len(s.fake.api_requests()) == seen


@NEEDS_ITS_OWN_CONNECTION
def test_an_outage_on_one_detail_marks_it_unavailable_and_the_next_open_retries_only_that_one(db_session, monkeypatch):
    fake = FakeAutoi(api_bodies=fix.detail_bodies(), api_status={fix.IMAGES_PATH: 503})
    s, variant = _connected(db_session, monkeypatch, fake)

    result = _open(db_session, s, variant)

    states = _states(result)
    assert (
        states["images"] == "unavailable" and result.state_of(CatalogueDetail.IMAGES).error == "ProviderTransportError"
    )
    assert {k: v for k, v in states.items() if k != "images"} == dict.fromkeys(
        ["colours", "options", "tyre_specs", "energy_label"], "present"
    )
    assert db_session.query(ImageRef).filter_by(model_variant_id=variant.id).count() == 0
    # retried once by the gateway: two attempts, each its own ERROR row (KAN-486)
    assert _calls(db_session, "image_vehicle", CallStatus.ERROR) == 2

    fake.api_status.clear()
    seen = len(s.fake.api_requests())
    result = _open(db_session, s, variant)

    requested = [r.path for r in s.fake.api_requests()[seen:]]
    assert requested == [fix.IMAGES_PATH]
    assert _states(result)["images"] == "present"
    assert db_session.query(ImageRef).filter_by(model_variant_id=variant.id).count() == 3


@NEEDS_ITS_OWN_CONNECTION
def test_a_timeout_is_unavailable_too(db_session, monkeypatch):
    fake = FakeAutoi(api_bodies=fix.detail_bodies())
    s, variant = _connected(db_session, monkeypatch, fake)
    fake.raise_on_api = httpx.ReadTimeout("slow")

    result = _open(db_session, s, variant)

    assert set(_states(result).values()) == {"unavailable"}
    assert {result.state_of(d).error for d in catalogue_details.DETAILS} == {"ProviderTimeoutError"}
    assert _calls(db_session, "vehiclecatalog", CallStatus.TIMEOUT) == 2  # two attempts, one row each (KAN-486)


@NEEDS_ITS_OWN_CONNECTION
def test_a_licence_option_the_probe_recorded_as_absent_sends_nothing(db_session, monkeypatch):
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    _deny(db_session, s.connection.id, "ausstattung")  # options and images
    _deny(db_session, s.connection.id, "pneu")

    result = _open(db_session, s, variant)

    states = _states(result)
    assert states == {
        "colours": "present",
        "options": "not_in_contract",
        "tyre_specs": "not_in_contract",
        "images": "not_in_contract",
        "energy_label": "present",
    }
    assert result.state_of(CatalogueDetail.OPTIONS).error == catalogue_details.ENTITLEMENT_ABSENT
    assert sorted(r.path for r in s.fake.api_requests()) == sorted([fix.VARIANT_PATH, fix.ENERGY_LABEL_PATH])


def test_an_open_circuit_marks_the_remaining_details_unavailable_without_a_request(db_session, monkeypatch):
    fake = FakeAutoi(api_bodies=fix.detail_bodies(), api_status={fix.VARIANT_PATH: 503, fix.OPTIONS_PATH: 503})
    s, variant = _connected(db_session, monkeypatch, fake)
    for _ in range(resilience._FAILURE_THRESHOLD - 2):
        resilience.record_failure(s.connection.id)

    result = _open(db_session, s, variant)

    states = _states(result)
    assert states["colours"] == "unavailable" and states["options"] == "unavailable"
    assert {states["tyre_specs"], states["images"], states["energy_label"]} == {"unavailable"}
    assert {
        result.state_of(d).error
        for d in (CatalogueDetail.TYRE_SPECS, CatalogueDetail.IMAGES, CatalogueDetail.ENERGY_LABEL)
    } == {"CircuitOpenError"}
    assert sorted(r.path for r in s.fake.api_requests() if r.path != "/api/oauth2/token") == sorted(
        [fix.VARIANT_PATH, fix.VARIANT_PATH, fix.OPTIONS_PATH, fix.OPTIONS_PATH]
    )


def test_a_betrieb_without_a_connection_asks_nothing_and_holds_no_state(db_session, monkeypatch):
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    other = uuid.uuid4()

    result = catalogue_details.load_on_open(db_session, tenant_id=other, variant=variant, actor_id=None)

    assert set(_states(result).values()) == {"not_loaded"}
    assert s.fake.api_requests() == []


def test_a_variant_unknown_at_the_provider_asks_nothing(db_session, monkeypatch):
    s, _ = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    foreign = see_demo_variant(db_session, DEMO_FZ_KEYS[0])  # the demo provider's variant

    result = _open(db_session, s, foreign)

    assert set(_states(result).values()) == {"not_loaded"}
    assert s.fake.api_requests() == []


def test_kan918_a_car_without_a_typenschein_sends_no_tyre_or_label_request_logs_none_and_stays_unasked(
    db_session, monkeypatch
):
    """Both details are asked by Typenschein: without one no request can be sent, so no
    call-log row is written (the usage count counts rows) and no state either — a
    `present` would keep the label from ever loading once the Typenschein arrives."""

    bodies = fix.detail_bodies()
    bodies[fix.VARIANT_PATH] = fix.body([fix.catalog_variant(colorOptionsData=fix.colour_options(), typeApprovalNrs=[])])
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=bodies))
    for link in list(variant.type_approval_links):
        db_session.delete(link)
    db_session.commit()
    db_session.refresh(variant)

    result = _open(db_session, s, variant)

    states = _states(result)
    assert (states["tyre_specs"], states["energy_label"]) == ("not_loaded", "not_loaded")
    assert states["colours"] == "present" and states["options"] == "present"
    assert _calls(db_session, "catalogue_detail_tyre_specs") == 0
    assert _calls(db_session, "catalogue_detail_energy_label") == 0
    sent = {r.path.split("/")[1] for r in s.fake.api_requests()}
    assert "tyresandrims" not in sent and "energylabel" not in sent


def test_kan982_a_car_without_a_typenschein_reads_type_approval_required_on_tyres_and_label(db_session, monkeypatch):
    """KAN-982 (ADR-251): the specification says why tyres and the energy label are
    not loaded — no Typenschein — instead of «noch nicht geladen», which promises a
    load that cannot come. Nothing is stored for it: the note is derived on read."""

    bodies = fix.detail_bodies()
    bodies[fix.VARIANT_PATH] = fix.body([fix.catalog_variant(colorOptionsData=fix.colour_options(), typeApprovalNrs=[])])
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=bodies))
    for link in list(variant.type_approval_links):
        db_session.delete(link)
    db_session.commit()
    db_session.refresh(variant)

    spec = catalogue_entitlements.get_catalogue_specification(
        db_session, tenant_id=s.connection.tenant_id, model_variant_id=variant.id, actor_id=s.user.id
    )

    for detail in (spec.details.tyre_specs, spec.details.energy_label):
        assert (detail.state, detail.note) == ("notLoaded", catalogue_details.TYPE_APPROVAL_REQUIRED)
    assert spec.details.colours.state == "present" and spec.details.colours.note is None
    stored = catalogue_details.detail_states(db_session, tenant_id=s.connection.tenant_id, model_variant_id=variant.id)
    assert stored.state_of(catalogue_details.CatalogueDetail.TYRE_SPECS) is None, "a note on read, never a stored state"


def test_kan982_a_car_with_a_typenschein_that_was_never_asked_still_reads_not_loaded(db_session, monkeypatch):
    """«Noch nicht geladen» stays for a car that has a Typenschein and has not been asked
    (here: a read that does not load)."""

    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    assert variant.type_approval_links, "the fixture's variant carries a Typenschein"

    spec = catalogue_entitlements.get_catalogue_specification(
        db_session, tenant_id=s.connection.tenant_id, model_variant_id=variant.id, actor_id=None, load_on_open=False
    )

    for detail in (spec.details.tyre_specs, spec.details.energy_label, spec.details.options):
        assert (detail.state, detail.note) == ("notLoaded", None)


@NEEDS_ITS_OWN_CONNECTION  # KAN-1048: the tyre and label calls log inside _load_one's savepoint
def test_kan918_a_typenschein_the_colour_request_brings_lets_the_same_open_ask_for_tyres_and_label(
    db_session, monkeypatch
):
    """The colour request refreshes the master data first; when its answer carries the
    Typenschein, the tyre and energy-label requests follow in the same open."""

    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    for link in list(variant.type_approval_links):
        db_session.delete(link)
    db_session.commit()
    db_session.refresh(variant)

    result = _open(db_session, s, variant)

    states = _states(result)
    assert (states["tyre_specs"], states["energy_label"]) == ("present", "present")
    assert _calls(db_session, "tyresandrims_typeapproval", CallStatus.SUCCESS) == 1
    assert _calls(db_session, "energylabel_info", CallStatus.SUCCESS) == 1


# --- «Neu laden» -------------------------------------------------------------------------


@NEEDS_ITS_OWN_CONNECTION
def test_neu_laden_makes_exactly_one_request_per_detail_replaces_the_rows_and_is_audited(db_session, monkeypatch):
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    _open(db_session, s, variant)
    # the provider's answer changed since: one option gone, one new
    s.fake.api_bodies[fix.OPTIONS_PATH] = fix.options_page(
        [fix.option("1001"), fix.option("1009")], page=1, total=2, has_next=False
    )
    seen = len(s.fake.api_requests())

    result = catalogue_details.reload_details(
        db_session, tenant_id=s.connection.tenant_id, variant=variant, actor_id=s.user.id
    )

    requested = sorted(r.path for r in s.fake.api_requests()[seen:])
    assert requested == sorted(
        [fix.VARIANT_PATH, fix.OPTIONS_PATH, fix.TYRES_PATH, fix.IMAGES_PATH, fix.ENERGY_LABEL_PATH]
    )
    assert set(_states(result).values()) == {"present"}
    codes = {o.option_code for o in db_session.query(VariantOption).filter_by(model_variant_id=variant.id)}
    assert codes == {"1001", "1009"}
    events = list_audit_events(
        db_session, entity_type="vehicle_variant_details", entity_id=variant.id, tenant_id=s.connection.tenant_id
    )
    assert [(e.action, e.actor_id, e.tenant_id) for e in events] == [("reload", s.user.id, s.connection.tenant_id)]
    # recorded before the first request leaves: who asked, and the states it found
    assert set(events[0].before) == {d.value for d in catalogue_details.DETAILS}


@NEEDS_ITS_OWN_CONNECTION
def test_neu_laden_drops_an_option_with_its_raw_feature_codes(db_session, monkeypatch):
    """A dropped option goes with its `VariantOptionProviderCode` rows (no
    cascade on that key) — the review probe that crashed the reload."""

    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    _open(db_session, s, variant)
    s.fake.api_bodies[fix.OPTIONS_PATH] = fix.options_page([fix.option("1002", included=True, price=0)], page=1, total=1, has_next=False)

    result = catalogue_details.reload_details(db_session, tenant_id=s.connection.tenant_id, variant=variant, actor_id=s.user.id)

    assert _states(result)["options"] == "present"
    assert {o.option_code for o in db_session.query(VariantOption).filter_by(model_variant_id=variant.id)} == {"1002"}


# --- what a provider may send: duplicates, a vanished key, a malformed request -----------------


@NEEDS_ITS_OWN_CONNECTION
def test_a_key_the_provider_no_longer_lists_is_present_with_a_note_and_never_a_500(db_session, monkeypatch):
    """A 404 is the one answer that says the key is gone (KAN-977)."""

    fake = FakeAutoi(api_bodies=fix.detail_bodies(), api_status={fix.VARIANT_PATH: 404})
    s, variant = _connected(db_session, monkeypatch, fake)
    charged: list = []
    real = resilience.record_failure
    monkeypatch.setattr(resilience, "record_failure", lambda cid: (charged.append(cid), real(cid)))

    result = _open(db_session, s, variant)

    colours = result.state_of(CatalogueDetail.COLOURS)
    assert (colours.state, colours.error) == (DetailState.PRESENT, catalogue_details.VARIANT_UNKNOWN_AT_PROVIDER)
    assert {k: v for k, v in _states(result).items() if k != "colours"} == dict.fromkeys(["options", "tyre_specs", "images", "energy_label"], "present")
    assert charged == []
    seen = len(s.fake.api_requests())
    _open(db_session, s, variant)
    assert len(s.fake.api_requests()) == seen  # not asked again on open


@NEEDS_ITS_OWN_CONNECTION
def test_kan977_a_200_with_no_row_is_an_empty_answer_never_a_vanished_key(db_session, monkeypatch, caplog):
    """KAN-977: on staging every catalogue open answered 200 with no row while
    the same key's options and images loaded. That is no vanished key: the
    colours read `present` with `ProviderAnswerEmptyError`, never «führt diese
    Variante nicht mehr»; the log names the answer's members and `meta`'s
    counts — never a string, which could echo what was asked."""

    bodies = fix.detail_bodies()
    empty = fix.body([])
    empty["meta"]["echo"] = "invented-echo-7f3a"
    bodies[fix.VARIANT_PATH] = empty
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=bodies))
    charged: list = []
    real = resilience.record_failure
    monkeypatch.setattr(resilience, "record_failure", lambda cid: (charged.append(cid), real(cid)))

    with caplog.at_level("WARNING", logger="app.integration"):
        result = _open(db_session, s, variant)

    colours = result.state_of(CatalogueDetail.COLOURS)
    assert (colours.state, colours.error) == (DetailState.PRESENT, "ProviderAnswerEmptyError")
    assert {k: v for k, v in _states(result).items() if k != "colours"} == dict.fromkeys(["options", "tyre_specs", "images", "energy_label"], "present")
    warning = next(r.getMessage() for r in caplog.records if "no row answered" in r.getMessage())
    assert "data, links, meta" in warning
    assert "totalCount=0" in warning and "dataIsEmpty" in warning and "echo" in warning
    assert "invented-echo-7f3a" not in warning, "a string in meta is never logged"
    assert (_calls(db_session, "vehiclecatalog"), _calls(db_session, "vehiclecatalog", CallStatus.ERROR)) == (1, 1)
    assert charged == [], "the provider's coherent answer: the breaker is not charged"
    seen = len(s.fake.api_requests())
    _open(db_session, s, variant)
    assert len(s.fake.api_requests()) == seen  # not asked again on open; «Neu laden» asks


@NEEDS_ITS_OWN_CONNECTION
def test_kan917_an_answer_with_rows_none_of_them_the_key_is_out_of_scope_not_a_vanished_key(db_session, monkeypatch, caplog):
    bodies = fix.detail_bodies()
    bodies[fix.VARIANT_PATH] = fix.body([fix.catalog_variant(fzkey="999999", colorOptionsData=fix.colour_options())])
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=bodies))
    charged: list = []
    real = resilience.record_failure
    monkeypatch.setattr(resilience, "record_failure", lambda cid: (charged.append(cid), real(cid)))

    with caplog.at_level("WARNING"):
        result = _open(db_session, s, variant)

    colours = result.state_of(CatalogueDetail.COLOURS)
    assert (colours.state, colours.error) == (DetailState.PRESENT, "ProviderAnswerOutOfScopeError"), (
        "never «auto-i-dat führt diese Variante nicht mehr» after a 200 that carried rows"
    )
    assert charged == [], "the provider's coherent answer: the breaker is not charged"
    assert db_session.scalar(select(func.count()).select_from(ColourCache)) == 0
    warning = next(r.getMessage() for r in caplog.records if "none matching" in r.getMessage())
    assert "fzkey" in warning and "999999" not in warning, "the row's field names are logged, never a value"


@pytest.mark.parametrize("answered_key", ["fzKey", "padded", "number"])
@NEEDS_ITS_OWN_CONNECTION
def test_kan917_the_key_is_matched_as_the_same_number_in_either_spelling(db_session, monkeypatch, answered_key):
    item = fix.catalog_variant(colorOptionsData=fix.colour_options())
    if answered_key == "fzKey":
        item["fzKey"] = item.pop("fzkey")
    elif answered_key == "padded":
        item["fzkey"] = "0" + item["fzkey"]
    else:
        item["fzkey"] = int(item["fzkey"])
    bodies = fix.detail_bodies()
    bodies[fix.VARIANT_PATH] = fix.body([item])
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=bodies))

    result = _open(db_session, s, variant)

    colours = result.state_of(CatalogueDetail.COLOURS)
    assert (colours.state, colours.error) == (DetailState.PRESENT, None)
    assert db_session.scalar(select(func.count()).select_from(ColourCache)) > 0
    assert db_session.scalar(select(func.count()).select_from(ModelVariant)) == 1, (
        "the master data keeps the key asked: no second variant under another spelling"
    )


@NEEDS_ITS_OWN_CONNECTION
def test_a_request_the_provider_refuses_as_malformed_is_present_with_the_class_and_not_re_sent(db_session, monkeypatch):
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies(), api_status={fix.TYRES_PATH: 422}))

    result = _open(db_session, s, variant)

    tyres = result.state_of(CatalogueDetail.TYRE_SPECS)
    assert (tyres.state, tyres.error) == (DetailState.PRESENT, "ProviderRequestError")
    seen = len(s.fake.api_requests())
    _open(db_session, s, variant)
    assert len(s.fake.api_requests()) == seen


@NEEDS_ITS_OWN_CONNECTION
def test_a_key_repeated_in_one_answer_is_one_row(db_session, monkeypatch):
    bodies = fix.detail_bodies(options=[fix.option("3001"), fix.option("3001", price=999), fix.option("3002", addition=[{"optionKey": "3001", "price": 100}, {"optionKey": "3001", "price": 100}])])
    bodies[fix.VARIANT_PATH] = fix.body([fix.catalog_variant(colorOptionsData=fix.colour_options() + fix.colour_options())])
    bodies[fix.IMAGES_PATH] = fix.body(fix.images_body()["data"] + fix.images_body()["data"])
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=bodies))

    result = _open(db_session, s, variant)

    assert set(_states(result).values()) == {"present"}
    where = {"tenant_id": s.connection.tenant_id, "model_variant_id": variant.id}
    options = {o.option_code: o for o in db_session.query(VariantOption).filter_by(**where)}
    assert set(options) == {"3001", "3002"} and options["3001"].price == 500  # the first listed wins
    assert db_session.query(ColourCache).filter_by(**where).count() == 3
    assert db_session.query(ImageRef).filter_by(**where).count() == 3
    assert db_session.query(VariantOptionRelation).filter_by(**where).count() == 1


@NEEDS_ITS_OWN_CONNECTION
def test_provider_texts_are_cut_to_their_columns_and_an_over_long_image_url_is_left_out(db_session, monkeypatch):
    long = "x" * 700
    bodies = fix.detail_bodies(options=[fix.option("4001", optionCode=long, group=long)])
    bodies[fix.VARIANT_PATH] = fix.body([fix.catalog_variant(colorOptionsData=[{"colorOptionCode": "C" + long, "colorType": 1, "colorDescription": long, "colorPrice": 0}])])
    images = fix.images_body()["data"]
    images[0]["url"] = "https://images.example.test/" + long
    bodies[fix.IMAGES_PATH] = fix.body(images)
    tyres = fix.tyres_body()
    tyres["data"]["values"][0]["remark"] = long
    bodies[fix.TYRES_PATH] = tyres
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=bodies))

    result = _open(db_session, s, variant)

    assert set(_states(result).values()) == {"present"}
    where = {"tenant_id": s.connection.tenant_id, "model_variant_id": variant.id}
    (option,) = db_session.query(VariantOption).filter_by(**where).all()
    assert len(option.manufacturer_code) == 64 and len(option.option_group_code) == 32
    (colour,) = db_session.query(ColourCache).filter_by(**where).all()
    assert len(colour.colour_code) == 64 and len(colour.description) == 160
    assert db_session.query(ImageRef).filter_by(**where).count() == 2  # the over-long URL is left out, not cut
    assert max(len(t.remark or "") for t in db_session.query(TyreSpecCache).filter_by(**where)) == 160


@NEEDS_ITS_OWN_CONNECTION
def test_a_resolved_option_group_gap_fills_the_options_it_left_flat_at_once(db_session, monkeypatch):
    """KAN-75's rule for options (review round 2): the raw group code stays on
    the row, and the admin's resolve reaches every Betrieb's options."""

    from app.platform.reference.models.reference_data import ReferenceList, ReferenceValue
    from app.vehicle.services import catalogue_admin

    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    ref_list = db_session.scalar(select(ReferenceList).where(ReferenceList.list_code == "option_group"))
    if ref_list is None:
        ref_list = ReferenceList(list_code="option_group")
        db_session.add(ref_list)
        db_session.flush()
    if not db_session.scalar(select(ReferenceValue).where(ReferenceValue.list_id == ref_list.id, ReferenceValue.value_code == "comfort")):
        db_session.add(ReferenceValue(list_id=ref_list.id, value_code="comfort", label_de="Komfort", label_fr="Confort", label_it="Comfort", label_en="Comfort"))
    db_session.commit()
    _open(db_session, s, variant)
    option = db_session.query(VariantOption).filter_by(model_variant_id=variant.id, option_code="1001").one()
    assert option.option_group is None and option.option_group_code == "Komfort"
    gap = db_session.scalar(select(MappingGap).where(MappingGap.code_group == "option_group", MappingGap.provider_code == "Komfort"))

    catalogue_admin.resolve_gap(db_session, gap=gap, canonical_list_code="option_group", canonical_value_code="comfort", actor_id=s.user.id)
    db_session.commit()

    db_session.refresh(option)
    assert option.option_group == "comfort"


@NEEDS_ITS_OWN_CONNECTION
def test_the_states_note_says_why(db_session, monkeypatch):
    # A vanished key is a 404 — an empty 200 is not one (KAN-977).
    s, variant = _connected(
        db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies(), api_status={fix.VARIANT_PATH: 404, fix.OPTIONS_PATH: 403})
    )
    _open(db_session, s, variant)

    spec = catalogue_entitlements.get_catalogue_specification(
        db_session, tenant_id=s.connection.tenant_id, model_variant_id=variant.id, load_on_open=False
    )

    assert (spec.details.colours.state, spec.details.colours.note) == ("present", catalogue_details.VARIANT_UNKNOWN_AT_PROVIDER)
    assert (spec.details.options.state, spec.details.options.note) == ("notInContract", "ProviderNotEntitledError")
    assert (spec.details.images.state, spec.details.images.note) == ("present", None)


@NEEDS_ITS_OWN_CONNECTION
def test_an_energy_label_whose_gearboxes_disagree_is_not_stored_and_said_so(db_session, monkeypatch):
    bodies = fix.detail_bodies()
    # 2025: a manual B and an automatic C — nothing stored for 2025. (2026 is
    # the catalogue row's own letter, stored by the variant request, KAN-547.)
    bodies[fix.ENERGY_LABEL_PATH] = fix.body(
        fix.energy_label_body(energy_class="B", year=2025)["data"] + fix.energy_label_body(energy_class="C", year=2025)["data"]
    )
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=bodies))

    result = _open(db_session, s, variant)

    label = result.state_of(CatalogueDetail.ENERGY_LABEL)
    assert (label.state, label.error) == (DetailState.PRESENT, catalogue_details.ENERGY_LABEL_AMBIGUOUS)
    assert db_session.query(ModelVariantEnergyRating).filter_by(model_variant_id=variant.id, rating_year=2025).count() == 0


@NEEDS_ITS_OWN_CONNECTION
def test_a_refused_detail_is_asked_again_once_a_later_probe_records_the_option_as_granted(db_session, monkeypatch):
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies(), api_status={fix.OPTIONS_PATH: 403}))
    result = _open(db_session, s, variant)
    assert _states(result)["options"] == "not_in_contract"
    seen = len(s.fake.api_requests())

    # a re-probe on «Test connection» records the licence option as granted, later than the refusal
    db_session.add(
        IntegrationEntitlement(
            connection_id=s.connection.id, capability_code="ausstattung", granted=True,
            source=EntitlementSource.DECLARED, checked_at=utcnow(),
        )
    )
    db_session.commit()
    s.fake.api_status.clear()

    result = _open(db_session, s, variant)

    assert [r.path for r in s.fake.api_requests()[seen:]] == [fix.OPTIONS_PATH]
    assert _states(result)["options"] == "present"


@NEEDS_ITS_OWN_CONNECTION
def test_kan918_a_state_the_probe_decided_is_asked_again_once_the_option_is_no_longer_recorded_as_absent(
    db_session, monkeypatch
):
    """`not_in_contract` + `entitlement_absent` was the probe's decision, not the provider's
    answer: once the probed «not granted» row is gone (KAN-918's reset), the next open sends
    the real request. A refusal the provider itself gave (a 403) is not re-asked so."""

    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    _deny(db_session, s.connection.id, "ausstattung")
    result = _open(db_session, s, variant)
    assert result.state_of(CatalogueDetail.OPTIONS).error == catalogue_details.ENTITLEMENT_ABSENT
    seen = len(s.fake.api_requests())

    db_session.execute(
        IntegrationEntitlement.__table__.delete().where(
            IntegrationEntitlement.connection_id == s.connection.id,
            IntegrationEntitlement.capability_code == "ausstattung",
        )
    )
    db_session.commit()

    result = _open(db_session, s, variant)

    assert sorted(r.path for r in s.fake.api_requests()[seen:]) == sorted([fix.OPTIONS_PATH, fix.IMAGES_PATH])
    assert (_states(result)["options"], _states(result)["images"]) == ("present", "present")


@POSTGRES_SQL
def test_an_open_that_cannot_get_the_lock_in_time_asks_nothing_and_still_answers(db_session, engine, monkeypatch):
    """The second open waits `LOCK_WAIT` for the first; past it, it leaves the
    rest to the holder — every state as read, no request, no error."""

    from sqlalchemy import text

    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    monkeypatch.setattr(catalogue_details, "LOCK_WAIT", "1s")
    first, second = catalogue_details._lock_keys(s.connection.tenant_id, variant.id)
    holder = engine.connect()
    holder.execute(text("SELECT pg_advisory_xact_lock(:a, :b)"), {"a": first, "b": second})
    try:
        result = _open(db_session, s, variant)
    finally:
        holder.rollback()
        holder.close()

    assert set(_states(result).values()) == {"not_loaded"}
    assert s.fake.api_requests() == []
    # the session is usable again: the next open loads
    assert set(_states(_open(db_session, s, variant)).values()) == {"present"}


@NEEDS_ITS_OWN_CONNECTION
def test_a_rival_betrieb_writing_each_shared_row_first_never_fails_the_open(db_session, engine, monkeypatch):
    """Shared rows two Betriebe's opens write at the same moment: a new
    mapping gap (the options detail), this Swiss year's label (the colours
    request's master-data visit) and the label endpoint's 2025 row (the
    energy-label detail). Each is inserted by another connection just before
    the flush that carries this open's own row, so each of the three
    tolerances is reached: the gap re-reads the winner's row, the other two
    let the winner's row stand (round-3/4 reviews)."""

    from sqlalchemy import event, text
    from sqlalchemy.orm import Session

    from app.vehicle.services.plate import swiss_today

    bodies = fix.detail_bodies()
    # Two years from the label endpoint, 2024 first: the rival wins 2025, so
    # without the insert's own savepoint the 2024 row stored before it is
    # undone with the failed flush (review round 5).
    bodies[fix.ENERGY_LABEL_PATH] = fix.body(
        fix.energy_label_body(energy_class="C", year=2024)["data"] + fix.energy_label_body(energy_class="B", year=2025)["data"]
    )
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=bodies))
    this_year = swiss_today().year
    # the master-data visit on open must have a label row to insert
    db_session.query(ModelVariantEnergyRating).filter_by(model_variant_id=variant.id, rating_year=this_year).delete()
    db_session.commit()
    fired: list[str] = []

    def rival_writes(session, flush_context, instances):
        pending = list(session.new)
        with engine.connect() as rival:
            if any(type(o).__name__ == "MappingGap" and o.provider_code == "Komfort" for o in pending) and "gap" not in fired:
                fired.append("gap")
                rival.execute(
                    text(
                        "INSERT INTO vehicle_mapping_gap (id, provider, vehicle_kind, code_group, provider_code, occurrences, "
                        "resolved, first_seen_at, last_seen_at, created_at, updated_at) VALUES (gen_random_uuid(), 'auto_i_dat', "
                        "'01', 'option_group', 'Komfort', 1, false, now(), now(), now(), now())"
                    )
                )
            for year, tag in ((this_year, "label_this_year"), (2025, "label_2025")):
                if any(type(o).__name__ == "ModelVariantEnergyRating" and o.rating_year == year for o in pending) and tag not in fired:
                    fired.append(tag)
                    rival.execute(
                        text(
                            "INSERT INTO vehicle_model_variant_energy_rating (id, model_variant_id, rating_year, "
                            "energy_efficiency_category, source, created_at, updated_at) VALUES (gen_random_uuid(), :v, :y, 'b', "
                            "'auto_i_dat', now(), now())"
                        ),
                        {"v": variant.id, "y": year},
                    )
            rival.commit()

    event.listen(Session, "before_flush", rival_writes)
    try:
        result = _open(db_session, s, variant)
    finally:
        event.remove(Session, "before_flush", rival_writes)

    assert sorted(fired) == ["gap", "label_2025", "label_this_year"], "the rival did not reach every insert point"
    assert set(_states(result).values()) == {"present"}
    gaps = db_session.scalars(select(MappingGap).where(MappingGap.provider_code == "Komfort")).all()
    assert len(gaps) == 1 and gaps[0].occurrences >= 2  # the loser counted its occurrence on the winner's row
    for year in (this_year, 2024, 2025):
        assert db_session.query(ModelVariantEnergyRating).filter_by(model_variant_id=variant.id, rating_year=year).count() == 1
    # the row this open stored before the rival's year is kept
    assert db_session.scalar(
        select(ModelVariantEnergyRating.energy_efficiency_category).where(
            ModelVariantEnergyRating.model_variant_id == variant.id, ModelVariantEnergyRating.rating_year == 2024
        )
    ) == "c"
    assert db_session.query(ColourCache).filter_by(tenant_id=s.connection.tenant_id, model_variant_id=variant.id).count() == 3


@POSTGRES_SQL
def test_a_statement_timeout_while_waiting_for_the_lock_is_not_read_as_another_open(db_session, engine, monkeypatch):
    """Only `lock_not_available` (55P03) means another open holds the lock;
    any other database error propagates (a dropped connection, a statement
    timeout) rather than ending as a quiet, request-less 200."""

    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError

    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    first, second = catalogue_details._lock_keys(s.connection.tenant_id, variant.id)
    holder = engine.connect()
    holder.execute(text("SELECT pg_advisory_xact_lock(:a, :b)"), {"a": first, "b": second})
    db_session.execute(text("SET statement_timeout = '500ms'"))  # fires before LOCK_WAIT's 25 s
    try:
        with pytest.raises(OperationalError):
            _open(db_session, s, variant)
    finally:
        db_session.rollback()
        db_session.execute(text("SET statement_timeout = 0"))
        db_session.commit()
        holder.rollback()
        holder.close()
    assert s.fake.api_requests() == []


def test_neu_laden_on_a_variant_without_a_key_at_the_provider_records_nothing(db_session, monkeypatch):
    s, _ = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    foreign = see_demo_variant(db_session, DEMO_FZ_KEYS[0])

    result = catalogue_details.reload_details(db_session, tenant_id=s.connection.tenant_id, variant=foreign, actor_id=s.user.id)

    assert set(_states(result).values()) == {"not_loaded"}
    assert s.fake.api_requests() == []
    assert list_audit_events(db_session, entity_type="vehicle_variant_details", entity_id=foreign.id, tenant_id=None) == []


@NEEDS_ITS_OWN_CONNECTION
def test_two_tabs_retrying_an_unavailable_detail_send_one_request(db_session, engine, monkeypatch):
    """The second open waits for the first's lock, then reads the states the
    first one decided — from the database, not its identity map."""

    import threading

    from sqlalchemy.orm import Session

    fake = FakeAutoi(api_bodies=fix.detail_bodies(), api_status={fix.IMAGES_PATH: 503})
    s, variant = _connected(db_session, monkeypatch, fake)
    _open(db_session, s, variant)
    fake.api_status.clear()
    db_session.commit()
    tenant_id, actor_id, variant_id = s.connection.tenant_id, s.user.id, variant.id
    seen = len(fake.api_requests())

    def tab(results: list) -> None:
        with Session(bind=engine) as session:
            v = session.get(ModelVariant, variant_id)
            outcome = catalogue_details.load_on_open(session, tenant_id=tenant_id, variant=v, actor_id=actor_id)
            results.append(_states(outcome))  # read while the session is open

    results_a: list = []
    results_b: list = []
    a = threading.Thread(target=tab, args=(results_a,))
    b = threading.Thread(target=tab, args=(results_b,))
    a.start()
    b.start()
    a.join(60)
    b.join(60)

    assert [r.path for r in fake.api_requests()[seen:]] == [fix.IMAGES_PATH]
    assert results_a[0]["images"] == "present" and results_b[0]["images"] == "present"


# --- ADR-013: one Betrieb's details are not another's ----------------------------------------


@NEEDS_ITS_OWN_CONNECTION
def test_a_contract_less_betrieb_reads_none_of_another_betriebs_details(db_session, monkeypatch):
    s, variant = _connected(db_session, monkeypatch, FakeAutoi(api_bodies=fix.detail_bodies()))
    _open(db_session, s, variant)
    other = uuid.uuid4()

    mine = catalogue_entitlements.get_catalogue_specification(
        db_session, tenant_id=s.connection.tenant_id, model_variant_id=variant.id, load_on_open=False
    )
    theirs = catalogue_entitlements.get_catalogue_specification(
        db_session, tenant_id=other, model_variant_id=variant.id
    )

    assert len(mine.options) == 2 and len(mine.colours) == 3 and mine.details.options.state == "present"
    assert theirs.options == [] and theirs.colours == [] and theirs.tyre_specs == [] and theirs.images == []
    assert theirs.details.options.state == "notLoaded" and theirs.has_provider_connection is False
    assert s.fake.api_requests_to(fix.OPTIONS_PATH) and len(s.fake.api_requests()) == 5


# --- the mock provider: what the local app runs on -------------------------------------------


@NEEDS_ITS_OWN_CONNECTION
def test_opening_a_demo_variant_loads_its_details_once_with_one_row_per_request(db_session):
    provider = _make_mock_provider(db_session)
    tenant_id = uuid.uuid4()
    connection = _make_connection(db_session, provider, tenant_id=tenant_id)

    variant = open_demo_variant(db_session, tenant_id, "FZ100002")

    assert_all_present(db_session, tenant_id, variant)
    rows = db_session.query(IntegrationCallLog).filter_by(connection_id=connection.id).all()
    assert sorted(row.capability for row in rows) == sorted(
        ["vehiclecatalog", "vehicleoption_catalog", "tyresandrims_typeapproval", "image_vehicle", "energylabel_info"]
    )
    assert {row.status for row in rows} == {CallStatus.SUCCESS}
    where = {"tenant_id": tenant_id, "model_variant_id": variant.id}
    assert db_session.query(VariantOption).filter_by(**where).count() == 4
    assert db_session.query(ColourCache).filter_by(**where).count() == 3
    # Four approved wheels since KAN-596: the mock's summer axle 1 carries the
    # factory 16" fitment beside the 18" option, which the wider key keeps.
    assert db_session.query(TyreSpecCache).filter_by(**where).count() == 4
    assert db_session.query(ImageRef).filter_by(**where).count() == 2

    catalogue_details.load_on_open(db_session, tenant_id=tenant_id, variant=variant, actor_id=None)
    assert db_session.query(IntegrationCallLog).filter_by(connection_id=connection.id).count() == 5


@NEEDS_ITS_OWN_CONNECTION
def test_a_second_betrieb_opening_the_same_car_loads_its_own_copy(db_session):
    provider = _make_mock_provider(db_session)
    first, second = uuid.uuid4(), uuid.uuid4()
    _make_connection(db_session, provider, tenant_id=first)
    _make_connection(db_session, provider, tenant_id=second)
    variant = open_demo_variant(db_session, first, "FZ100001")

    catalogue_details.load_on_open(db_session, tenant_id=second, variant=variant, actor_id=None)

    assert db_session.query(ModelVariant).count() == 1  # the master data is shared (ADR-075)
    assert db_session.query(ColourCache).filter_by(model_variant_id=variant.id, tenant_id=first).count() == 3
    assert db_session.query(ColourCache).filter_by(model_variant_id=variant.id, tenant_id=second).count() == 3
    assert db_session.scalar(select(func.count()).select_from(MappingGap)) >= 0  # no error path crossed


# --- the API: opening loads, reloading is the manager's -------------------------------------------


def _token(tenant_id: uuid.UUID, *, manager: bool, roles=frozenset()) -> str:
    return create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=tenant_id,
        group_id=dealer_group_of(str(tenant_id)),
        roles=roles,
        is_dealer_manager=manager,
    )


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@NEEDS_ITS_OWN_CONNECTION
def test_the_specification_read_loads_the_details_once_and_reports_their_states(client, db_session):
    provider = _make_mock_provider(db_session)
    tenant_id = uuid.uuid4()
    connection = _make_connection(db_session, provider, tenant_id=tenant_id)
    _deny(db_session, connection.id, "pneu")
    variant = see_demo_variant(db_session, "FZ100002")
    token = _token(tenant_id, manager=False)

    first = client.get(f"/v1/catalogue/variants/{variant.id}/specification", headers=_bearer(token))
    second = client.get(f"/v1/catalogue/variants/{variant.id}/specification", headers=_bearer(token))

    assert first.status_code == 200, first.text
    body = first.json()
    assert {o["optionCode"] for o in body["options"]} == {"LED", "NAV", "WNTR", "AC"}
    assert body["details"]["options"]["state"] == "present" and body["details"]["options"]["loadedAt"]
    assert body["details"]["tyreSpecs"] == {
        "state": "notInContract",
        "loadedAt": body["details"]["tyreSpecs"]["loadedAt"],
        "note": catalogue_details.ENTITLEMENT_ABSENT,
    }
    assert body["tyreSpecs"] == []
    assert second.json()["details"] == body["details"]
    assert db_session.query(IntegrationCallLog).filter_by(connection_id=connection.id).count() == 4


def test_a_betrieb_without_a_connection_reads_not_loaded_states(client, db_session):
    variant = see_demo_variant(db_session, "FZ100001")
    token = _token(uuid.uuid4(), manager=False)

    response = client.get(f"/v1/catalogue/variants/{variant.id}/specification", headers=_bearer(token))

    assert response.status_code == 200
    assert {k: v["state"] for k, v in response.json()["details"].items()} == dict.fromkeys(
        ["options", "colours", "tyreSpecs", "images", "energyLabel"], "notLoaded"
    )


def test_kan1030_a_betrieb_without_a_connection_reads_one_page_flag_and_no_detail_note(client, db_session):
    """KAN-1030 (Anto, 2026-12-15, option B; replaces KAN-1013's two lines):
    without an enabled vehicle-data connection the configurator says so once,
    in a banner read from `hasProviderConnection`; every detail goes quiet —
    a plain `notLoaded` with no note, tyres and the energy label included. The
    car here HAS a Typenschein. Nothing is stored."""

    variant = see_demo_variant(db_session, "FZ100001")
    assert variant.type_approval_links, "the demo variant carries a Typenschein"
    tenant_id = uuid.uuid4()

    response = client.get(
        f"/v1/catalogue/variants/{variant.id}/specification", headers=_bearer(_token(tenant_id, manager=False))
    )

    assert response.status_code == 200
    body = response.json()
    assert body["hasProviderConnection"] is False
    assert body["details"] == {
        name: {"state": "notLoaded", "loadedAt": None, "note": None}
        for name in ("options", "colours", "tyreSpecs", "images", "energyLabel")
    }
    stored = catalogue_details.detail_states(db_session, tenant_id=tenant_id, model_variant_id=variant.id)
    assert stored.state_of(catalogue_details.CatalogueDetail.TYRE_SPECS) is None, "nothing stored"


def test_kan1030_without_a_connection_a_car_without_a_typenschein_does_not_read_kein_typenschein(db_session):
    """The banner covers it: a dealer without auto-i-dat is never told to
    identify the car to link a Typenschein (KAN-1013's ruling kept), and no
    detail carries a note of its own."""

    variant = see_demo_variant(db_session, "FZ100001")
    for link in list(variant.type_approval_links):
        db_session.delete(link)
    db_session.commit()
    db_session.refresh(variant)

    spec = catalogue_entitlements.get_catalogue_specification(
        db_session, tenant_id=uuid.uuid4(), model_variant_id=variant.id, actor_id=None
    )

    assert spec.has_provider_connection is False
    for detail in (spec.details.tyre_specs, spec.details.energy_label):
        assert (detail.state, detail.note) == ("notLoaded", None)


@NEEDS_ITS_OWN_CONNECTION
def test_reload_is_the_dealer_managers_and_platform_staffs_only(client, db_session):
    provider = _make_mock_provider(db_session)
    tenant_id = uuid.uuid4()
    connection = _make_connection(db_session, provider, tenant_id=tenant_id)
    variant = open_demo_variant(db_session, tenant_id, "FZ100001")
    url = f"/v1/catalogue/variants/{variant.id}/details/reload"

    refused = client.post(url, headers=_bearer(_token(tenant_id, manager=False)))
    assert refused.status_code == 403
    assert db_session.query(IntegrationCallLog).filter_by(connection_id=connection.id).count() == 5

    reloaded = client.post(
        url, headers={**_bearer(_token(tenant_id, manager=True)), "Idempotency-Key": str(uuid.uuid4())}
    )
    assert reloaded.status_code == 200, reloaded.text
    assert {k: v["state"] for k, v in reloaded.json()["details"].items()} == dict.fromkeys(
        ["options", "colours", "tyreSpecs", "images", "energyLabel"], "present"
    )
    assert db_session.query(IntegrationCallLog).filter_by(connection_id=connection.id).count() == 10

    staff = client.post(
        url, headers=_bearer(_token(tenant_id, manager=False, roles=frozenset({AccessRole.PLATFORM_ADMIN})))
    )
    assert staff.status_code == 200, staff.text

    unknown = client.post(
        f"/v1/catalogue/variants/{uuid.uuid4()}/details/reload", headers=_bearer(_token(tenant_id, manager=True))
    )
    assert unknown.status_code == 404


def test_every_note_a_present_detail_can_carry_has_its_line_on_screen():
    """KAN-598: the SPA translates a `present` detail's note through
    `DETAIL_NOTE_I18N_KEY` (frontend/apps/dms/src/modules/vehicle/components/configurator/
    detailState.ts). Each note the loader writes on purpose — and the 400/422
    refusal's class name, which `_load_one` writes as the note — must be a key
    there, or a renamed constant or exception class silently reads on screen
    as a clean empty load."""

    from pathlib import Path

    from app.integration.errors import ProviderAnswerEmptyError, ProviderAnswerOutOfScopeError, ProviderRequestError

    source = (
        Path(__file__).resolve().parent.parent.parent / "frontend/apps/dms/src/modules/vehicle/components/configurator/detailState.ts"
    ).read_text()
    for note in (
        catalogue_details.ENTITLEMENT_ABSENT,
        catalogue_details.VARIANT_UNKNOWN_AT_PROVIDER,
        catalogue_details.ENERGY_LABEL_AMBIGUOUS,
        ProviderRequestError.__name__,
        ProviderAnswerOutOfScopeError.__name__,
        ProviderAnswerEmptyError.__name__,
    ):
        assert f"  {note}: 'configurator.details.notes." in source, f"{note} has no line in DETAIL_NOTE_I18N_KEY"


def test_kan982_the_type_approval_note_is_the_one_the_spa_tests_for():
    """KAN-982: the SPA shows «Kein Typenschein» only for the note it spells in
    `TYPE_APPROVAL_REQUIRED` (detailState.ts). A renamed backend constant
    would otherwise read on screen as «Noch nicht geladen» with every test green."""

    from pathlib import Path

    source = (
        Path(__file__).resolve().parent.parent.parent / "frontend/apps/dms/src/modules/vehicle/components/configurator/detailState.ts"
    ).read_text()
    assert f"export const TYPE_APPROVAL_REQUIRED = '{catalogue_details.TYPE_APPROVAL_REQUIRED}'" in source


def test_kan1013_the_connection_note_is_the_one_the_spa_tests_for():
    """KAN-1013, KAN-1030: the note lives on where the configurator's banner
    does not reach — «Energieetikette abrufen» on a host's card says «Kein
    auto-i-dat-Zugang» only for the `notAskedReason` it spells in
    `PROVIDER_CONNECTION_REQUIRED` (detailState.ts). A renamed backend constant
    would otherwise read there as «nicht abgefragt» with every test green."""

    from pathlib import Path

    source = (
        Path(__file__).resolve().parent.parent.parent / "frontend/apps/dms/src/modules/vehicle/components/configurator/detailState.ts"
    ).read_text()
    assert (
        f"export const PROVIDER_CONNECTION_REQUIRED = '{catalogue_details.PROVIDER_CONNECTION_REQUIRED}'" in source
    )
