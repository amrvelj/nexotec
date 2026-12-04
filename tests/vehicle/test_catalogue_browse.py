"""FR-C-01 catalogue browse, **read from the shared brand tree** (ADR-112 as
amended 2026-12-01, KAN-892) through the real registered adapter over the
fake transport (`tests/identapi_support.py`, bodies from `tests/identapi_fixtures.py`).

Drill-down (vehicle kind → brand → model group → variant), our own pages of
25 over the stored tree, the filters, the sort and the facets read from our
tables, a 403 → `notInContract`, an outage → `unavailable`, a Betrieb
without a connection → `notConfigured` — each a 200 with the state, never an
error. Every variant a page shows is stored once; a fresh tree is asked for
nothing again. The tree's list price is shown on a row and never stored
(Anto, 2026-12-01; KAN-901).
"""

import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import func, select

from app.core.auth import create_access_token
from app.integration.services import resilience
from app.vehicle.models.catalogue import ModelVariant
from app.vehicle.models.provider import MappingGap
from app.vehicle.schemas.catalogue import CatalogueBrowseMode, CatalogueBrowseOperation, CatalogueBrowseState
from app.vehicle.services import catalogue_browse
from app.vehicle.services.catalogue_browse import BrowseSort, VariantFilters
from tests import identapi_fixtures as fix
from tests import identapi_support as fx
from tests.identapi_support import FakeAutoi
from tests.vehicle.test_provider_code_map_seed import _seed_migration

KIND = "passenger_car"
BRAND = "Testmarke"
BRANDS_PATH = "/vehiclecatalog/brand/passenger"
TREE_PATH = fix.TREE_PATH  # KAN-892 PR-2: the model groups come from the brand's stored tree


@pytest.fixture(autouse=True)
def _fresh_adapter_state():
    yield
    fx.uninstall()
    for connection_id in list(resilience._CIRCUITS):
        resilience.reset_circuit(connection_id)


def _connected(db_session, monkeypatch, fake: FakeAutoi | None = None):
    s = fx.connected(db_session, monkeypatch, fake=fake or FakeAutoi())
    _seed_migration()._seed(db_session.connection())
    db_session.commit()
    return s


def _browse(db_session, s, **over):
    args = {
        "tenant_id": s.connection.tenant_id, "actor_id": s.user.id, "vehicle_kind": KIND, "brand": BRAND,
        "model_group_key": None, "filters": VariantFilters(), "sort": [], "page": 1,
    }
    args.update(over)
    return catalogue_browse.browse_variants(db_session, **args)


def _bearer(tenant_id: uuid.UUID, user_id: uuid.UUID | None = None) -> dict[str, str]:
    """The acting user must be a member of the Betrieb: auto-i enrols the
    signed-in user per connection (User Enrollment Grant, KAN-488)."""

    token = create_access_token(
        user_id=user_id or uuid.uuid4(), tenant_id=tenant_id, group_id=uuid.uuid4(), roles=frozenset(), is_dealer_manager=False
    )
    return {"Authorization": f"Bearer {token}"}


# --- drill-down ------------------------------------------------------------------------


def test_brands_and_model_groups_come_from_the_provider_for_the_vehicle_kind(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={BRANDS_PATH: fix.brands_body(), TREE_PATH: fix.tree_two_groups()}))

    brands = catalogue_browse.list_brands(db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND)
    assert brands.state is CatalogueBrowseState.OK
    assert [(b.name, b.models) for b in brands.items] == [("Testmarke", ["Prüfling", "Muster"]), ("Zweitmarke", ["Beispiel"])]

    groups = catalogue_browse.list_model_groups(
        db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND, brand=BRAND, mode=CatalogueBrowseMode.BUILD,
    )
    assert [(m.name, [(g.model_group_key, g.production_year_from, g.production_year_to) for g in m.generations]) for m in groups.items] == [
        ("Prüfling", [(fix.DEMO_MODEL_GROUP_KEY, 2021, None)]),
    ], "build mode lists what is in production (PRD NurNeue); each model once with its generations (KAN-981)"

    every = catalogue_browse.list_model_groups(
        db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND, brand=BRAND, mode=CatalogueBrowseMode.RECORD,
    )
    assert [(m.name, [(g.model_group_key, g.production_year_from, g.production_year_to) for g in m.generations]) for m in every.items] == [
        ("Muster", [("104912", 2015, 2020)]), ("Prüfling", [(fix.DEMO_MODEL_GROUP_KEY, 2021, None)]),
    ], "record mode lists every model, sorted by name"
    (request,) = s.fake.api_requests_to(TREE_PATH)
    assert ("brand", BRAND) in request.query, "one tree request for both modes: the second reads the stored tree"


def _keyless_tree() -> dict:
    """A tree shaped as KAN-917 found it: models without a model-group key
    and without production years — only the versions carry their production."""

    def model(name: str, versions: list[dict]) -> dict:
        return {"model": name, "modelFr": None, "modelGroupKey": None, "productionYearFrom": None,
                "productionYearTo": None, "versions": versions}

    return fix.tree_body(fix.tree_brand(models=[
        model("Prüfling", [
            _v("01911001", "85 Selection", productionFrom="202104", productionTo="000000"),
            _v("01911002", "60 Loft", productionFrom="202003", productionTo="202312"),
        ]),
        model("Oldie", [_v("01912001", "105 S", productionFrom="198201", productionTo="198812")]),
    ]))


def test_kan917_models_without_a_provider_key_are_model_groups_under_a_key_of_ours(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _keyless_tree()}))
    scope = {"tenant_id": s.connection.tenant_id, "actor_id": s.user.id, "vehicle_kind": KIND, "brand": BRAND}

    every = catalogue_browse.list_model_groups(db_session, mode=CatalogueBrowseMode.RECORD, **scope)
    generations = [(m.name, g) for m in every.items for g in m.generations]
    assert [(name, g.production_year_from, g.production_year_to) for name, g in generations] == [
        ("Oldie", 1982, 1988), ("Prüfling", 2020, None),
    ], "the years are the versions': the first start, and no end while one is still built"
    keys = [g.model_group_key for _, g in generations]
    assert all(key.startswith("m-") and len(key) <= 32 for key in keys), "a key of ours, in the browse's key shape"
    built = catalogue_browse.list_model_groups(db_session, mode=CatalogueBrowseMode.BUILD, **scope)
    assert [m.name for m in built.items] == ["Prüfling"], "«Neuwagen» offers the model still produced"

    prüfling = keys[1]
    assert [v.name for v in _browse(db_session, s, model_group_key=prüfling, mode=CatalogueBrowseMode.RECORD).rows] == [
        "60 Loft", "85 Selection",
    ], "the key of ours scopes the page to the model's versions"
    assert [v.name for v in _browse(db_session, s, model_group_key=prüfling).rows] == ["85 Selection"]
    assert _browse(db_session, s, model_group_key="m-" + "0" * 20, mode=CatalogueBrowseMode.RECORD).rows == [], (
        "a key of ours no stored model gives: nothing"
    )
    assert len(_tree_requests(s)) == 1


def test_kan917_two_generations_under_one_name_without_a_key_stay_two_model_groups(db_session, monkeypatch):
    def generation(year_from: str, year_to: str, versions: list[dict]) -> dict:
        return {"model": "Prüfling", "modelFr": None, "modelGroupKey": None, "productionYearFrom": year_from,
                "productionYearTo": year_to, "versions": versions}

    tree = fix.tree_body(fix.tree_brand(models=[
        generation("2012", "2019", [_v("01913001", "1.4 alt", productionFrom="201203", productionTo="201911")]),
        generation("2020", "0000", [_v("01913002", "1.5 neu", productionFrom="202001", productionTo="000000")]),
    ]))
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: tree}))
    scope = {"tenant_id": s.connection.tenant_id, "actor_id": s.user.id, "vehicle_kind": KIND, "brand": BRAND}

    (model,) = catalogue_browse.list_model_groups(db_session, mode=CatalogueBrowseMode.RECORD, **scope).items
    groups = model.generations

    assert model.name == "Prüfling", "one name: one model (KAN-981) ..."
    assert [(g.production_year_from, g.production_year_to) for g in groups] == [(2012, 2019), (2020, None)]
    assert len({g.model_group_key for g in groups}) == 2, "... two generations: two keys of ours"
    for group in groups:
        rows = _browse(db_session, s, model_group_key=group.model_group_key, mode=CatalogueBrowseMode.RECORD).rows
        expected = "1.5 neu" if group.production_year_to is None else "1.4 alt"
        assert [v.name for v in rows] == [expected], "each key scopes the page to its own generation"


def test_a_vehicle_kind_the_provider_map_does_not_know_is_422_and_nothing_is_sent(db_session, monkeypatch):
    from app.core.errors import UnprocessableEntityError

    s = _connected(db_session, monkeypatch)
    with pytest.raises(UnprocessableEntityError):
        catalogue_browse.list_brands(db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind="hovercraft")
    assert s.fake.api_requests_to(BRANDS_PATH) == []


def _versions_tree(*models: tuple[str, str | None, list[dict]]) -> dict:
    """The demo brand's tree with the models given: (name, model-group key, versions)."""

    return fix.tree_body(
        fix.tree_brand(
            models=[
                {
                    "model": name, "modelFr": None, "modelGroupKey": key,
                    "productionYearFrom": "2021", "productionYearTo": "0000", "versions": versions,
                }
                for name, key, versions in models
            ]
        )
    )


def _v(fzkey: str, version: str, **overrides) -> dict:
    return fix.tree_version(fzkey=fzkey, version=version, **overrides)


def _browse_tree() -> dict:
    """Five versions under two model groups, each differing in what a filter reads."""

    return _versions_tree(
        ("Prüfling", fix.DEMO_MODEL_GROUP_KEY, [
            _v("01911001", "2.0 TDI Avant quattro", fuel="3", gearbox="5", kw=150, doors=5, displacement=1968),
            _v("01911002", "2.0 TDI Avant", fuel="4", gearbox="1", kw=110, doors=5, displacement=1968),
            _v("01911003", "1.5 TSI", fuel="1", gearbox="5", kw=110, doors=3, displacement=1498),
        ]),
        ("Muster", "104912", [
            _v("01912001", "Basis", fuel="1", gearbox="1", kw=70, doors=3, displacement=999),
            _v("01912002", "Sport Avant", fuel="3", gearbox="5", kw=0, doors=5, displacement=1968),
        ]),
    )


def _tree_requests(s) -> list:
    return s.fake.api_requests_to(TREE_PATH)


# --- the variants list, from the stored tree (KAN-892) ----------------------------------------


def test_variants_of_a_brand_come_from_its_stored_tree_and_are_stored_once(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _browse_tree()}))

    result = _browse(db_session, s)

    assert result.state is CatalogueBrowseState.OK and (result.total, result.next_page) == (5, None)
    assert [v.name for v in result.rows] == ["Basis", "Sport Avant", "1.5 TSI", "2.0 TDI Avant", "2.0 TDI Avant quattro"], (
        "the default order: model, then version, under the collation"
    )
    (request,) = _tree_requests(s)
    assert ("brand", BRAND) in request.query and ("vehicleType", "passenger") in request.query
    stored = db_session.scalars(select(ModelVariant)).all()
    assert len(stored) == 5 and {v.fuel_type for v in stored} == {"diesel", "petrol"}, "stored as master data, codes resolved"
    quattro = next(v for v in stored if v.name == "2.0 TDI Avant quattro")
    assert (quattro.kw, quattro.doors, quattro.displacement_ccm, quattro.transmission) == (150, 5, 1968, "automatic")

    again = _browse(db_session, s)
    assert len(_tree_requests(s)) == 1, "a fresh tree: nothing is asked again"
    assert db_session.scalar(select(func.count()).select_from(ModelVariant)) == 5, "and nothing is duplicated"
    assert [v.id for v in again.rows] == [v.id for v in result.rows]


def test_a_model_group_scope_reads_its_versions_and_finds_its_brand(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _browse_tree()}))

    unknown = _browse(db_session, s, brand=None, model_group_key=fix.DEMO_MODEL_GROUP_KEY)
    assert (unknown.state, unknown.rows, unknown.total) == (CatalogueBrowseState.OK, [], 0), (
        "a key no stored tree holds: no brand to fetch for, nothing asked"
    )
    assert _tree_requests(s) == []

    scoped = _browse(db_session, s, model_group_key=fix.DEMO_MODEL_GROUP_KEY)
    assert [v.name for v in scoped.rows] == ["1.5 TSI", "2.0 TDI Avant", "2.0 TDI Avant quattro"]
    by_key = _browse(db_session, s, brand=None, model_group_key="104912")
    assert [v.name for v in by_key.rows] == ["Basis", "Sport Avant"], "the key alone finds its brand's stored tree"
    assert len(_tree_requests(s)) == 1


def test_a_page_is_ours_25_rows_with_the_count(db_session, monkeypatch):
    thirty = _versions_tree(("Prüfling", fix.DEMO_MODEL_GROUP_KEY, [_v(f"0191{n:04d}", f"Version {n:02d}") for n in range(30)]))
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: thirty}))

    first = _browse(db_session, s, page=1)
    assert (first.total, first.next_page, len(first.rows)) == (30, 2, 25)
    assert first.rows[0].name == "Version 00" and first.rows[-1].name == "Version 24"
    second = _browse(db_session, s, page=2)
    assert (second.next_page, [v.name for v in second.rows]) == (None, [f"Version {n:02d}" for n in range(25, 30)])
    beyond = _browse(db_session, s, page=3)
    assert (beyond.rows, beyond.next_page, beyond.total) == ([], None, 30)
    assert len(_tree_requests(s)) == 1, "one tree for every page"


# --- filters, sort, facets -------------------------------------------------------------


def test_each_filter_reads_the_stored_codes_and_figures(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _browse_tree()}))

    def names(**filters) -> list[str]:
        return sorted(v.name for v in _browse(db_session, s, filters=VariantFilters(**filters)).rows)

    assert names(coded={"fuelType": "diesel"}) == ["2.0 TDI Avant", "2.0 TDI Avant quattro", "Sport Avant"], (
        "diesel maps from two auto-i codes for a passenger car (3, 4): both match"
    )
    assert names(coded={"transmission": "automatic"}) == ["1.5 TSI", "2.0 TDI Avant quattro", "Sport Avant"]
    assert names(coded={"fuelType": "petrol", "transmission": "manual"}) == ["Basis"]
    assert names(numeric_min={"kw": Decimal(110)}) == ["1.5 TSI", "2.0 TDI Avant", "2.0 TDI Avant quattro"], (
        "a 0 kW is unknown (NULL), never below a bound"
    )
    assert names(numeric_max={"kw": Decimal(110)}) == ["1.5 TSI", "2.0 TDI Avant", "Basis"]
    assert names(numeric_max={"doors": Decimal(3)}) == ["1.5 TSI", "Basis"]
    assert names(numeric_min={"displacementCcm": Decimal(1500)}) == ["2.0 TDI Avant", "2.0 TDI Avant quattro", "Sport Avant"]
    assert names(numeric_min={"seats": Decimal(5)}, numeric_max={"seats": Decimal(5)}) == [
        "1.5 TSI", "2.0 TDI Avant", "2.0 TDI Avant quattro", "Basis", "Sport Avant",
    ]
    assert names(q="avant") == ["2.0 TDI Avant", "2.0 TDI Avant quattro", "Sport Avant"], "free text over the version"
    assert names(q="muster") == ["Basis", "Sport Avant"], "… and over the model"
    assert names(q="1.5") == ["1.5 TSI"]
    assert names(q="Prüfling avant") == ["2.0 TDI Avant", "2.0 TDI Avant quattro"], (
        "KAN-917: each word matches the model or the version"
    )
    assert names(q="  avant   QUATTRO ") == ["2.0 TDI Avant quattro"], "words in any case, spacing aside"
    assert names(q="muster tsi") == [], "every word must match: no model Muster has a TSI"
    assert names(q="1_5") == [], "«_» is matched as itself, never as any one character (KAN-901)"
    assert names(q="1.5%TSI") == [], "«%» is matched as itself, never as any run of characters"
    assert len(_tree_requests(s)) == 1, "every filter reads the one stored tree"


def _production_tree() -> dict:
    """Three versions of one model: two still built, one whose production ended in 1988."""

    return _versions_tree(
        ("Prüfling", fix.DEMO_MODEL_GROUP_KEY, [
            _v("01911001", "Neu Diesel", fuel="3", productionFrom="202103", productionTo="000000"),
            _v("01911002", "Neu Benzin", fuel="1", productionFrom="202401", productionTo="000000"),
            _v("01911003", "Alt", fuel="4", body="9", productionFrom="198201", productionTo="198812"),
        ]),
    )


def test_kan917_build_mode_pages_only_the_versions_still_produced_and_record_mode_all(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _production_tree()}))

    built = _browse(db_session, s, mode=CatalogueBrowseMode.BUILD)
    assert ([v.name for v in built.rows], built.total) == (["Neu Benzin", "Neu Diesel"], 2), (
        "«Neuwagen» lists what is in production on the page itself, not only on the model-group list"
    )
    recorded = _browse(db_session, s, mode=CatalogueBrowseMode.RECORD)
    assert ([v.name for v in recorded.rows], recorded.total) == (["Alt", "Neu Benzin", "Neu Diesel"], 3), (
        "«Gebrauchtwagen» lists every version"
    )
    assert [v.name for v in _browse(db_session, s).rows] == ["Neu Benzin", "Neu Diesel"], "build is the default, as for model groups"
    assert len(_tree_requests(s)) == 1, "both modes read the one stored tree"


def test_kan917_build_mode_facets_offer_only_the_values_of_versions_still_produced(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _production_tree()}))
    scope = {"tenant_id": s.connection.tenant_id, "actor_id": s.user.id, "vehicle_kind": KIND, "brand": BRAND, "model_group_key": None}

    built = catalogue_browse.compute_facets(db_session, mode=CatalogueBrowseMode.BUILD, **scope)
    recorded = catalogue_browse.compute_facets(db_session, mode=CatalogueBrowseMode.RECORD, **scope)

    assert built.coded["bodyStyle"] == ["estate"], "the 1988 version's body is no «Neuwagen» value"
    assert sorted(recorded.coded["bodyStyle"]) == ["convertible", "estate"]


def test_the_sort_runs_over_the_figures_with_unknowns_last(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _browse_tree()}))

    by_kw = _browse(db_session, s, sort=[BrowseSort("kw", True)])
    assert [v.name for v in by_kw.rows] == ["2.0 TDI Avant quattro", "1.5 TSI", "2.0 TDI Avant", "Basis", "Sport Avant"], (
        "kW descending, ties by model and version, the unknown kW last"
    )
    by_doors = _browse(db_session, s, sort=[BrowseSort("doors", False), BrowseSort("displacementCcm", True)])
    assert [v.name for v in by_doors.rows] == ["1.5 TSI", "Basis", "Sport Avant", "2.0 TDI Avant", "2.0 TDI Avant quattro"], (
        "doors ascending, then displacement descending; the three 1968 cm³ versions tie and fall back to model, version"
    )


def test_a_filter_value_the_provider_map_does_not_know_is_422_before_anything_is_sent(db_session, monkeypatch):
    """The user's 422 is decided before the gateway block: no request, no
    call-log row, and the breaker is not charged — five typos must not switch
    the Betrieb's connection off (identification included)."""

    from app.core.errors import UnprocessableEntityError
    from app.integration.models.call_log import IntegrationCallLog

    s = _connected(db_session, monkeypatch)
    for _ in range(5):
        with pytest.raises(UnprocessableEntityError) as refused:
            _browse(db_session, s, filters=VariantFilters(coded={"fuelType": "nonsense"}))
        assert refused.value.details == {"reason": "catalogue_filter_value_unknown", "invalid": {"fuelType": "nonsense"}}
    for _ in range(5):
        with pytest.raises(UnprocessableEntityError):
            catalogue_browse.list_brands(db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind="trailer")
    assert s.fake.api_requests_to(TREE_PATH) == [] and s.fake.api_requests_to(BRANDS_PATH) == []
    assert db_session.scalar(select(func.count()).select_from(IntegrationCallLog)) == 0, "no row for a request never sent"
    assert resilience.is_circuit_open(s.connection.id) is False

    ok = _browse(db_session, s)
    assert ok.state is CatalogueBrowseState.OK, "the connection still answers after the user's mistakes"


def test_a_brand_or_model_group_key_that_is_not_a_name_is_422_and_never_reaches_the_provider_path(db_session, monkeypatch):
    """`brand` and `modelGroupKey` end up in the identAPI's path: a «..», a
    slash or a query character is refused here, and the adapter percent-encodes
    what it sends — never another identAPI path on the dealer's credentials."""

    from app.core.errors import UnprocessableEntityError

    s = _connected(db_session, monkeypatch)
    for bad_brand in ("../../vehiclebuild/vrn/123456789", "a/b", "x?y", "100%", "name#1", "..", ".", "..."):
        with pytest.raises(UnprocessableEntityError) as refused:
            _browse(db_session, s, brand=bad_brand)
        assert refused.value.details["reason"] == "catalogue_scope_invalid"
        with pytest.raises(UnprocessableEntityError):
            catalogue_browse.list_model_groups(
                db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND, brand=bad_brand,
                mode=CatalogueBrowseMode.RECORD,
            )
    for bad_key in ("..", "../x", "104 911", "k/1", "a" * 33):
        with pytest.raises(UnprocessableEntityError) as refused:
            _browse(db_session, s, brand=None, model_group_key=bad_key)
        assert refused.value.details["reason"] == "catalogue_scope_invalid"
    assert s.fake.api_requests() == []

    # a brand with a space is a name: since KAN-892 it travels as the tree's
    # `brand` parameter, never in a path
    catalogue_browse.list_model_groups(
        db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND, brand="Alfa Romeo",
        mode=CatalogueBrowseMode.RECORD,
    )
    (request,) = s.fake.api_requests()
    assert request.path == TREE_PATH and ("brand", "Alfa Romeo") in request.query


def test_facets_are_the_stored_trees_codes_in_scope_resolved_to_canonical_values(db_session, monkeypatch):
    tree = _versions_tree(
        ("Prüfling", fix.DEMO_MODEL_GROUP_KEY, [_v("01911001", "A", fuel="3"), _v("01911002", "B", fuel="1")]),
        ("Muster", "104912", [_v("01912001", "C", fuel="77", body="9")]),
    )
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: tree}))
    scope = {"tenant_id": s.connection.tenant_id, "actor_id": s.user.id, "vehicle_kind": KIND, "brand": BRAND}

    facets = catalogue_browse.compute_facets(db_session, model_group_key=None, **scope)

    assert facets.state is CatalogueBrowseState.OK
    assert facets.coded["fuelType"] == ["petrol", "diesel"], "code 77 has no map row: a gap, never offered"
    gap = db_session.scalar(select(MappingGap).where(MappingGap.code_group == "fuel_type", MappingGap.provider_code == "77"))
    assert gap is not None, "an unmapped facet value is a mapping gap (FR-C-10)"
    assert sorted(facets.coded["bodyStyle"]) == ["convertible", "estate"]
    assert facets.coded["transmission"] == ["automatic"] and facets.coded["drivetrain"] == ["awd"]

    in_group = catalogue_browse.compute_facets(db_session, model_group_key=fix.DEMO_MODEL_GROUP_KEY, **scope)
    assert in_group.coded["bodyStyle"] == ["estate"], "scoped to the model group"
    assert len(_tree_requests(s)) == 1, "the panel reads the stored tree: no request per field"


def _motorcycle_tree() -> dict:
    """A motorcycle brand's tree (`vehicleType` moto, `typeNr` 03): its `drive`
    is a stroke count — 2, 4, 9 (R-C-5) — never a drive layout."""

    brand = fix.tree_brand(
        models=[
            {
                "model": "Zweirad", "modelFr": None, "modelGroupKey": fix.DEMO_MODEL_GROUP_KEY,
                "productionYearFrom": "2021", "productionYearTo": "0000",
                "versions": [
                    _v("03911001", "125 Zweitakt", drive="2", fuel="1", body="1", gearbox="1"),
                    _v("03911002", "690 Viertakt", drive="4", fuel="1", body="1", gearbox="1"),
                    _v("03911003", "E-Antrieb", drive="9", fuel="9", body="1", gearbox="1"),
                ],
            }
        ]
    )
    brand["vehicleTypes"][0].update(type="moto", typeNr="03")
    return fix.tree_body(brand)


def test_a_motorcycles_drive_is_no_drivetrain_facet_and_files_no_drivetrain_gap(client, db_session, monkeypatch):
    """KAN-899: the panel routes the tree's `drive` by the kind browsed, as
    `catalogue_sync` does by the resolved kind — for a motorcycle it is the
    engine cycle, so codes 2/4/9 are never resolved (nor filed as gaps) under
    `drivetrain`, the facet is offered empty, and a `drivetrain` filter is the
    user's 422 before the tree is read, like any value the map lacks."""

    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _motorcycle_tree()}))
    scope = {"tenant_id": s.connection.tenant_id, "actor_id": s.user.id, "vehicle_kind": "motorcycle", "brand": BRAND}

    facets = catalogue_browse.compute_facets(db_session, model_group_key=None, **scope)

    assert facets.state is CatalogueBrowseState.OK
    assert facets.coded["drivetrain"] == [], "a motorcycle has no drive layout to offer"
    assert sorted(facets.coded["fuelType"]) == ["electric", "petrol"], "the other facets still resolve by kind 03"
    drivetrain_gaps = db_session.scalars(select(MappingGap).where(MappingGap.code_group == "drivetrain")).all()
    assert drivetrain_gaps == [], [(g.vehicle_kind, g.provider_code) for g in drivetrain_gaps]

    headers = _bearer(s.connection.tenant_id, s.user.id)
    filtered = client.get(
        "/v1/catalogue/variants", params={"vehicleKind": "motorcycle", "brand": BRAND, "drivetrain": "awd"}, headers=headers
    )
    assert filtered.status_code == 422, filtered.text
    assert filtered.json()["error"]["details"]["reason"] == "catalogue_filter_value_unknown"
    assert len(_tree_requests(s)) == 1, "the filter is refused before the tree is read again"


# --- states, never errors --------------------------------------------------------------


def test_a_refused_tree_is_not_in_contract_naming_the_tree_for_every_reader(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_status={TREE_PATH: 403, BRANDS_PATH: 403}))
    tree_refused = catalogue_browse.BrowseRefusal(CatalogueBrowseOperation.CATALOGUE_TREE, licence_option=None)

    result = _browse(db_session, s)
    assert (result.state, result.rows, result.total, result.refusal) == (
        CatalogueBrowseState.NOT_IN_CONTRACT, [], None, tree_refused,
    )
    groups = catalogue_browse.list_model_groups(
        db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND, brand=BRAND,
        mode=CatalogueBrowseMode.BUILD,
    )
    facets = catalogue_browse.compute_facets(
        db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND, brand=BRAND, model_group_key=None,
    )
    assert groups.refusal == tree_refused and facets.refusal == tree_refused
    brands = catalogue_browse.list_brands(db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND)
    assert brands.state is CatalogueBrowseState.NOT_IN_CONTRACT and brands.items == []
    assert resilience.is_circuit_open(s.connection.id) is False, "the provider's coherent refusal never charges the breaker"


def test_an_ungranted_ident_basis_option_is_not_in_contract_without_a_request(db_session, monkeypatch):
    """The probed entitlement row says the option is not licensed: the browse
    answers `notInContract` from the row, sending nothing."""

    import datetime as dt

    from app.integration.models.entitlement import EntitlementSource, IntegrationEntitlement

    s = _connected(db_session, monkeypatch)
    db_session.add(
        IntegrationEntitlement(
            connection_id=s.connection.id, capability_code="ident_basis", granted=False,
            source=EntitlementSource.PROBED, checked_at=dt.datetime.now(dt.UTC),
        )
    )
    db_session.commit()

    assert _browse(db_session, s).state is CatalogueBrowseState.NOT_IN_CONTRACT
    brands = catalogue_browse.list_brands(db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND)
    assert brands.state is CatalogueBrowseState.NOT_IN_CONTRACT
    facets = catalogue_browse.compute_facets(
        db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND, brand=BRAND, model_group_key=None,
    )
    assert facets.state is CatalogueBrowseState.NOT_IN_CONTRACT
    assert s.fake.api_requests() == []


def test_an_outage_with_nothing_stored_is_unavailable(db_session, monkeypatch):
    fake = FakeAutoi()
    fake.raise_on_api = httpx.ReadTimeout("slow")
    s = _connected(db_session, monkeypatch, fake)

    result = _browse(db_session, s)
    assert (result.state, result.rows, result.total) == (CatalogueBrowseState.UNAVAILABLE, [], None)
    facets = catalogue_browse.compute_facets(
        db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND, brand=BRAND, model_group_key=None,
    )
    assert facets.state is CatalogueBrowseState.UNAVAILABLE and facets.coded == {}


def test_an_outage_with_a_stale_tree_serves_the_old_tree(db_session, monkeypatch):
    import datetime as dt

    from app.core.base import utcnow
    from app.vehicle.models.catalogue_tree import CatalogueTreeSnapshot

    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _browse_tree()}))
    _browse(db_session, s)
    for snapshot in db_session.scalars(select(CatalogueTreeSnapshot)).all():
        snapshot.fetched_at = snapshot.last_attempt_at = utcnow() - dt.timedelta(days=31)
    db_session.commit()
    s.fake.raise_on_api = httpx.ReadTimeout("slow")

    stale = _browse(db_session, s, filters=VariantFilters(coded={"fuelType": "diesel"}))

    assert stale.state is CatalogueBrowseState.OK and stale.total == 3, "the old tree serves, filtered as ever"


def test_a_betrieb_without_a_connection_is_not_configured(db_session, monkeypatch):
    _connected(db_session, monkeypatch)
    contract_less = uuid.uuid4()
    result = catalogue_browse.browse_variants(
        db_session, tenant_id=contract_less, actor_id=None, vehicle_kind=KIND, brand=BRAND, model_group_key=None,
        filters=VariantFilters(), sort=[], page=1,
    )
    assert result.state is CatalogueBrowseState.NOT_CONFIGURED
    brands = catalogue_browse.list_brands(db_session, tenant_id=contract_less, actor_id=None, vehicle_kind=KIND)
    assert brands.state is CatalogueBrowseState.NOT_CONFIGURED and brands.items == []


# --- the endpoints ---------------------------------------------------------------------


def test_endpoints_return_the_brands_the_grid_the_facets_and_the_model_groups(client, db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={BRANDS_PATH: fix.brands_body(), TREE_PATH: _browse_tree()}))
    headers = _bearer(s.connection.tenant_id, s.user.id)

    brands = client.get("/v1/catalogue/brands?vehicleKind=passenger_car", headers=headers)
    assert brands.status_code == 200, brands.text
    assert brands.json()["state"] == "ok" and [b["name"] for b in brands.json()["items"]] == ["Testmarke", "Zweitmarke"]

    groups = client.get(f"/v1/catalogue/model-groups?brand={BRAND}&mode=record", headers=headers)
    assert groups.status_code == 200, groups.text
    assert [item["name"] for item in groups.json()["items"]] == ["Muster", "Prüfling"], "sorted by name"
    by_name = {item["name"]: item for item in groups.json()["items"]}
    assert by_name["Prüfling"] == {
        "name": "Prüfling", "modelSearch": "PRUEFLING", "productionYearFrom": 2021, "productionYearTo": None,
        "generations": [{"key": fix.DEMO_MODEL_GROUP_KEY, "productionYearFrom": 2021, "productionYearTo": None}],
    }

    variants = client.get(f"/v1/catalogue/variants?brand={BRAND}&sort=kw:desc&kwMin=100&fuelType=diesel", headers=headers)
    assert variants.status_code == 200, variants.text
    body = variants.json()
    assert body["state"] == "ok" and body["browseAvailable"] is True and body["total"] == 2 and body["nextCursor"] is None
    assert [v["variantName"] for v in body["items"]] == ["2.0 TDI Avant quattro", "2.0 TDI Avant"]
    assert body["items"][0]["spec"]["ps"] == 204 and Decimal(body["items"][0]["currentPrice"]["amount"]) == 58900

    page_two = client.get(f"/v1/catalogue/variants?brand={BRAND}&cursor=2", headers=headers)
    assert page_two.status_code == 200 and page_two.json()["items"] == [] and page_two.json()["total"] == 5

    facets = client.get(f"/v1/catalogue/facets?brand={BRAND}", headers=headers)
    assert facets.status_code == 200, facets.text
    assert facets.json()["state"] == "ok" and facets.json()["numeric"] == {}
    assert [f["valueCode"] for f in facets.json()["coded"]["fuelType"]] == ["petrol", "diesel"]
    assert facets.json()["coded"]["fuelType"][0]["count"] is None
    assert len(_tree_requests(s)) == 1, "the grid, the facets and the model groups read one stored tree"

    co2 = client.get(f"/v1/catalogue/variants?brand={BRAND}&co2GkmMax=120", headers=headers)
    assert co2.status_code == 200 and co2.json()["total"] == 5, "the CO₂ filter is gone: the parameter is not read"


def test_kan917_the_variants_and_facets_endpoints_take_the_mode(client, db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _production_tree()}))
    headers = _bearer(s.connection.tenant_id, s.user.id)

    def variants(query: str) -> list[str]:
        answer = client.get(f"/v1/catalogue/variants?brand={BRAND}{query}", headers=headers)
        assert answer.status_code == 200, answer.text
        return [v["variantName"] for v in answer.json()["items"]]

    assert variants("&mode=build") == ["Neu Benzin", "Neu Diesel"]
    assert variants("&mode=record") == ["Alt", "Neu Benzin", "Neu Diesel"]
    assert variants("") == ["Neu Benzin", "Neu Diesel"], "build by default, as /catalogue/model-groups"
    assert client.get(f"/v1/catalogue/variants?brand={BRAND}&mode=everything", headers=headers).status_code == 422

    facets = client.get(f"/v1/catalogue/facets?brand={BRAND}&mode=record", headers=headers)
    assert sorted(f["valueCode"] for f in facets.json()["coded"]["bodyStyle"]) == ["convertible", "estate"]


def test_the_endpoint_states_are_200_answers(client, db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_status={TREE_PATH: 403}))

    refused = client.get(f"/v1/catalogue/variants?brand={BRAND}", headers=_bearer(s.connection.tenant_id, s.user.id))
    assert refused.status_code == 200 and refused.json()["state"] == "notInContract" and refused.json()["items"] == []

    no_connection = client.get(f"/v1/catalogue/variants?brand={BRAND}", headers=_bearer(uuid.uuid4()))
    assert no_connection.status_code == 200 and no_connection.json()["state"] == "notConfigured"
    assert no_connection.json()["browseAvailable"] is False


def test_an_unscoped_query_an_unknown_sort_and_a_bad_cursor_are_422(client, db_session, monkeypatch):
    s = _connected(db_session, monkeypatch)
    headers = _bearer(s.connection.tenant_id, s.user.id)
    assert client.get("/v1/catalogue/variants", headers=headers).status_code == 422
    assert client.get(f"/v1/catalogue/variants?brand={BRAND}&sort=ps:desc", headers=headers).status_code == 422
    assert client.get(f"/v1/catalogue/variants?brand={BRAND}&cursor=abc", headers=headers).status_code == 422
    assert client.get(f"/v1/catalogue/variants?brand={BRAND}&sort=co2Gkm:asc", headers=headers).status_code == 422, (
        "the tree carries no CO₂ (KAN-892)"
    )
    assert s.fake.api_requests_to(TREE_PATH) == []


def test_a_cursor_past_a_bigint_offset_or_in_non_ascii_digits_is_422_not_500(client, db_session, monkeypatch):
    """KAN-900: `cursor` is user input. A page number whose OFFSET does not fit
    Postgres' bigint, a cursor too long for `int()`, or a Unicode digit (`²`,
    for which `str.isdigit()` is true but `int()` raises) is the 422
    `cursor_invalid`, never a 500."""

    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: fix.tree_body()}))
    headers = _bearer(s.connection.tenant_id, s.user.id)
    for cursor in ("100000000000000000000", "9" * 5000, "\u00b2", "\u0663", "0", "-1", "+2", " 2"):
        response = client.get("/v1/catalogue/variants", params={"brand": BRAND, "cursor": cursor}, headers=headers)
        assert response.status_code == 422, (cursor[:30], response.status_code)
        assert response.json()["error"]["details"]["reason"] == "cursor_invalid"

    from app.vehicle.services.catalogue_tree import PAGE_SIZE

    last = (2**63 - 1) // PAGE_SIZE
    assert client.get(f"/v1/catalogue/variants?brand={BRAND}&cursor={last}", headers=headers).json()["items"] == [], (
        "the highest page whose offset fits a bigint is an empty page past the total"
    )
    beyond = client.get(f"/v1/catalogue/variants?brand={BRAND}&cursor={last + 1}", headers=headers)
    assert beyond.status_code == 422 and beyond.json()["error"]["details"]["reason"] == "cursor_invalid"


def test_a_stored_variant_is_read_by_id_without_a_connection(client, db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: fix.tree_body()}))
    variant = next(v for v in _browse(db_session, s).rows if v.name == "2.0 TDI Avant quattro")

    read = client.get(f"/v1/catalogue/variants/{variant.id}", headers=_bearer(uuid.uuid4()))
    assert read.status_code == 200 and read.json()["variantName"] == "2.0 TDI Avant quattro"
    assert len(_tree_requests(s)) == 1, "a stored row, no provider call"


# --- KAN-767: a refusal names the query, and an option only when it is known --------------


def _ungranted_ident_basis(db_session, s):
    import datetime as dt

    from app.integration.models.entitlement import EntitlementSource, IntegrationEntitlement

    db_session.add(
        IntegrationEntitlement(
            connection_id=s.connection.id, capability_code="ident_basis", granted=False,
            source=EntitlementSource.PROBED, checked_at=dt.datetime.now(dt.UTC),
        )
    )
    db_session.commit()


def test_kan767_a_refused_brands_query_names_brands_and_never_ident_basis(db_session, monkeypatch):
    from app.vehicle.schemas.catalogue import CatalogueBrowseOperation

    s = _connected(db_session, monkeypatch, FakeAutoi(api_status={BRANDS_PATH: 403}))

    brands = catalogue_browse.list_brands(db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND)

    assert brands.refusal == catalogue_browse.BrowseRefusal(CatalogueBrowseOperation.BRANDS, licence_option=None)
    assert "ident_basis" not in repr(brands.refusal)


def test_kan767_an_ungranted_ident_basis_names_the_option_and_the_query_asked(db_session, monkeypatch):
    from app.vehicle.schemas.catalogue import CatalogueBrowseOperation

    s = _connected(db_session, monkeypatch)
    _ungranted_ident_basis(db_session, s)

    assert _browse(db_session, s).refusal == catalogue_browse.BrowseRefusal(
        CatalogueBrowseOperation.VARIANTS, licence_option="ident_basis"
    )
    brands = catalogue_browse.list_brands(db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND)
    assert brands.refusal == catalogue_browse.BrowseRefusal(CatalogueBrowseOperation.BRANDS, licence_option="ident_basis")
    assert s.fake.api_requests() == []


def test_kan767_the_endpoints_carry_the_refusal_and_other_states_carry_none(client, db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_status={TREE_PATH: 403}))
    headers = _bearer(s.connection.tenant_id, s.user.id)

    refused = client.get(f"/v1/catalogue/variants?brand={BRAND}", headers=headers).json()
    assert refused["state"] == "notInContract"
    assert refused["refusal"] == {"operation": "catalogueTree", "licenceOption": None}

    brands = client.get("/v1/catalogue/brands", headers=headers).json()
    assert brands["state"] == "ok" and brands["refusal"] is None

    facets = client.get(f"/v1/catalogue/facets?brand={BRAND}", headers=headers).json()
    assert facets["refusal"] == {"operation": "catalogueTree", "licenceOption": None}

    no_connection = client.get(f"/v1/catalogue/variants?brand={BRAND}", headers=_bearer(uuid.uuid4())).json()
    assert no_connection["state"] == "notConfigured" and no_connection["refusal"] is None


def test_kan767_the_refused_tree_call_log_row_holds_the_403_and_its_purpose(db_session, monkeypatch):
    from app.integration.models.call_log import IntegrationCallLog

    s = _connected(db_session, monkeypatch, FakeAutoi(api_status={TREE_PATH: 403}))

    _browse(db_session, s)

    db_session.expire_all()
    row = db_session.scalars(
        select(IntegrationCallLog).where(IntegrationCallLog.connection_id == s.connection.id)
        .order_by(IntegrationCallLog.created_at.desc(), IntegrationCallLog.id.desc())
    ).first()
    assert (row.capability, row.purpose, row.http_status, row.provider_error) == (
        "vehiclecatalog_brands", "catalogue_tree", 403, "Forbidden",
    )


# --- the tree's list price: shown, never stored (Anto, 2026-12-01; KAN-901) -----------------


def test_a_browsed_rows_tree_price_is_shown_with_no_net_flag_and_never_stored(client, db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _browse_tree()}))
    headers = _bearer(s.connection.tenant_id, s.user.id)

    response = client.get(f"/v1/catalogue/variants?brand={BRAND}", headers=headers)
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert len(items) == 5
    for item in items:
        price = item["currentPrice"]
        assert (Decimal(price["amount"]), price["year"], price["isNet"]) == (Decimal(58900), 2023, None), (
            "the tree's latest priced model year, its net/gross flag unknown until the car is opened"
        )

    stored = db_session.scalars(select(ModelVariant).execution_options(populate_existing=True)).all()
    assert len(stored) == 5
    assert all(v.base_price is None and v.base_price_year is None and v.price_is_net is None for v in stored), (
        "a browse stores no price: the tree's price is shown only"
    )


def test_a_stored_price_wins_over_the_tree_price_on_a_browsed_row(client, db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _browse_tree()}))
    headers = _bearer(s.connection.tenant_id, s.user.id)
    assert client.get(f"/v1/catalogue/variants?brand={BRAND}", headers=headers).status_code == 200

    opened = db_session.scalars(select(ModelVariant).where(ModelVariant.name == "Basis")).one()
    opened.base_price, opened.base_price_year, opened.price_is_net = Decimal(31000), 2025, False
    db_session.commit()

    items = client.get(f"/v1/catalogue/variants?brand={BRAND}", headers=headers).json()["items"]
    by_name = {item["variantName"]: item["currentPrice"] for item in items}
    assert (Decimal(by_name["Basis"]["amount"]), by_name["Basis"]["year"], by_name["Basis"]["isNet"]) == (
        Decimal(31000), 2025, False,
    ), "the price stored when the car was opened, with its flag"
    assert by_name["1.5 TSI"]["isNet"] is None, "an unopened row still shows the tree's price"
    db_session.refresh(opened)
    assert (opened.base_price, opened.base_price_year) == (Decimal(31000), 2025), "a browse never rewrites a stored price"


# --- KAN-932: the «Nur aktuelle Modelle» toggle (Anto, 2026-12-03, option A) ------------


def test_kan932_the_toggle_overrides_the_mode_on_the_page_in_both_modes(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _production_tree()}))

    def names(**over) -> list[str]:
        return [v.name for v in _browse(db_session, s, **over).rows]

    assert names(mode=CatalogueBrowseMode.BUILD, current_only=False) == ["Alt", "Neu Benzin", "Neu Diesel"], (
        "«Neuwagen» with the toggle off finds the run-out version, still in build mode"
    )
    assert names(mode=CatalogueBrowseMode.BUILD, current_only=True) == ["Neu Benzin", "Neu Diesel"]
    assert names(mode=CatalogueBrowseMode.RECORD, current_only=True) == ["Neu Benzin", "Neu Diesel"], (
        "«Gebrauchtwagen» with the toggle on keeps what is still produced"
    )
    assert names(mode=CatalogueBrowseMode.RECORD, current_only=False) == ["Alt", "Neu Benzin", "Neu Diesel"]
    assert names(mode=CatalogueBrowseMode.BUILD) == ["Neu Benzin", "Neu Diesel"], "absent, build defaults to on"
    assert names(mode=CatalogueBrowseMode.RECORD) == ["Alt", "Neu Benzin", "Neu Diesel"], "absent, record defaults to off"
    assert len(_tree_requests(s)) == 1, "the toggle reads the one stored tree"


def test_kan932_the_toggle_overrides_the_mode_on_the_model_groups(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: fix.tree_two_groups()}))
    scope = {"tenant_id": s.connection.tenant_id, "actor_id": s.user.id, "vehicle_kind": KIND, "brand": BRAND}

    def groups(mode: CatalogueBrowseMode, current_only: bool | None) -> list[str]:
        result = catalogue_browse.list_model_groups(db_session, mode=mode, current_only=current_only, **scope)
        return [g.model_group_key for m in result.items for g in m.generations]

    assert groups(CatalogueBrowseMode.BUILD, False) == ["104912", fix.DEMO_MODEL_GROUP_KEY], "a group ended in 2020 is offered"
    assert groups(CatalogueBrowseMode.BUILD, None) == [fix.DEMO_MODEL_GROUP_KEY]
    assert groups(CatalogueBrowseMode.RECORD, True) == [fix.DEMO_MODEL_GROUP_KEY]
    assert groups(CatalogueBrowseMode.RECORD, None) == ["104912", fix.DEMO_MODEL_GROUP_KEY]
    assert groups(CatalogueBrowseMode.BUILD, True) == [fix.DEMO_MODEL_GROUP_KEY]
    assert groups(CatalogueBrowseMode.RECORD, False) == ["104912", fix.DEMO_MODEL_GROUP_KEY]


def test_kan932_the_toggle_overrides_the_mode_on_the_facets(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _production_tree()}))
    scope = {"tenant_id": s.connection.tenant_id, "actor_id": s.user.id, "vehicle_kind": KIND, "brand": BRAND, "model_group_key": None}

    def bodies(mode: CatalogueBrowseMode, current_only: bool | None) -> list[str]:
        return sorted(catalogue_browse.compute_facets(db_session, mode=mode, current_only=current_only, **scope).coded["bodyStyle"])

    assert bodies(CatalogueBrowseMode.BUILD, False) == ["convertible", "estate"]
    assert bodies(CatalogueBrowseMode.RECORD, True) == ["estate"]
    assert bodies(CatalogueBrowseMode.BUILD, True) == ["estate"]
    assert bodies(CatalogueBrowseMode.RECORD, False) == ["convertible", "estate"]


def test_kan932_the_three_endpoints_take_current_only(client, db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={TREE_PATH: _production_tree()}))
    headers = _bearer(s.connection.tenant_id, s.user.id)

    def variants(query: str) -> list[str]:
        answer = client.get(f"/v1/catalogue/variants?brand={BRAND}{query}", headers=headers)
        assert answer.status_code == 200, answer.text
        return [v["variantName"] for v in answer.json()["items"]]

    assert variants("&mode=build&currentOnly=false") == ["Alt", "Neu Benzin", "Neu Diesel"]
    assert variants("&mode=record&currentOnly=true") == ["Neu Benzin", "Neu Diesel"]
    assert variants("&mode=build") == ["Neu Benzin", "Neu Diesel"]
    assert client.get(f"/v1/catalogue/variants?brand={BRAND}&currentOnly=maybe", headers=headers).status_code == 422

    facets = client.get(f"/v1/catalogue/facets?brand={BRAND}&mode=build&currentOnly=false", headers=headers)
    assert facets.status_code == 200, facets.text
    assert sorted(f["valueCode"] for f in facets.json()["coded"]["bodyStyle"]) == ["convertible", "estate"]

    groups = client.get(f"/v1/catalogue/model-groups?brand={BRAND}&mode=build&currentOnly=false", headers=headers)
    assert groups.status_code == 200, groups.text
    assert [g["key"] for m in groups.json()["items"] for g in m["generations"]] == [fix.DEMO_MODEL_GROUP_KEY]
