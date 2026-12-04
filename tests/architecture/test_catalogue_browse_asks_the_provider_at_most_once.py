"""ADR-112 as amended 2026-12-01 (KAN-892) — catalogue browse **asks the
provider at most once per open**: the brand list and the brand's tree are
the shared cache's (`catalogue_tree`), so a browse page, the filters, the
sort, the paging and the facet panel read our own tables — zero provider
requests while the tree is fresh, exactly one (`GET /vehiclecatalog/brands`,
one brand, one vehicle type) when it is absent or older than 30 days. The
filtered variant list and its distinct facets, which auto-i-dat refuses
external clients, are never asked. The page size is ours, at most 25.

Was `test_catalogue_browse_is_a_bounded_live_query.py` (KAN-548: one provider
request per page and per facet field) — the bound pinned instead of dropped.
Through the real registered identAPI adapter over the fake transport
(`tests/identapi_support.py`), counting the requests the fake saw and the
call-log rows the gateway wrote (KAN-486: one row per request).
"""

import datetime as dt
import uuid

import pytest
from sqlalchemy import func, select

from app.core.base import utcnow
from app.integration.models.call_log import IntegrationCallLog
from app.integration.services import resilience
from app.vehicle.models.catalogue_tree import CatalogueTreeSnapshot
from app.vehicle.schemas.catalogue import CatalogueBrowseMode, CatalogueBrowseState
from app.vehicle.services import catalogue_browse, catalogue_tree
from app.vehicle.services.catalogue_browse import BrowseSort, VariantFilters
from tests import identapi_fixtures as fix
from tests import identapi_support as fx
from tests.identapi_support import FakeAutoi
from tests.vehicle.test_provider_code_map_seed import _seed_migration

KIND = "passenger_car"
BRAND = "Testmarke"


@pytest.fixture(autouse=True)
def _fresh_adapter_state():
    yield
    fx.uninstall()
    for connection_id in list(resilience._CIRCUITS):
        resilience.reset_circuit(connection_id)


def _connected(db_session, monkeypatch, fake: FakeAutoi):
    s = fx.connected(db_session, monkeypatch, fake=fake)
    _seed_migration()._seed(db_session.connection())
    db_session.commit()
    return s


def _catalogue_requests(fake: FakeAutoi) -> list:
    return [r for r in fake.api_requests() if r.path.startswith("/vehiclecatalog")]


def _tree_rows(db_session) -> int:
    return db_session.scalar(
        select(func.count()).select_from(IntegrationCallLog).where(IntegrationCallLog.capability == "vehiclecatalog_brands")
    )


def _many(n: int) -> dict:
    versions = [fix.tree_version(fzkey=f"0191{i:04d}", version=f"Version {i:02d}", kw=60 + i) for i in range(n)]
    return fix.tree_body(fix.tree_brand(models=[{
        "model": "Prüfling", "modelFr": None, "modelGroupKey": fix.DEMO_MODEL_GROUP_KEY,
        "productionYearFrom": "2021", "productionYearTo": "0000", "versions": versions,
    }]))


def _page(db_session, s, **over):
    args = {
        "tenant_id": s.connection.tenant_id, "actor_id": s.user.id, "vehicle_kind": KIND, "brand": BRAND,
        "model_group_key": None, "filters": VariantFilters(), "sort": [], "page": 1,
    }
    args.update(over)
    return catalogue_browse.browse_variants(db_session, **args)


def test_a_browse_page_asks_at_most_the_tree_and_a_fresh_tree_nothing(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={fix.TREE_PATH: _many(37)}))

    first = _page(db_session, s, sort=[BrowseSort("kw", True)])
    assert first.state is CatalogueBrowseState.OK and (first.total, first.next_page) == (37, 2)
    assert len(_catalogue_requests(s.fake)) == 1 and _tree_rows(db_session) == 1, "an absent tree: one request, one row"

    _page(db_session, s, page=2)
    _page(db_session, s, filters=VariantFilters(numeric_min={"kw": 80}, q="Version"))
    _page(db_session, s, model_group_key=fix.DEMO_MODEL_GROUP_KEY, sort=[BrowseSort("doors", False)])
    assert len(_catalogue_requests(s.fake)) == 1, "a fresh tree: another page, filter, sort or scope sends nothing"

    for snapshot in db_session.scalars(select(CatalogueTreeSnapshot)).all():
        snapshot.fetched_at = snapshot.last_attempt_at = utcnow() - dt.timedelta(days=31)
    db_session.commit()
    _page(db_session, s)
    assert len(_catalogue_requests(s.fake)) == 2 and _tree_rows(db_session) == 2, "a stale tree: exactly one request"


def test_the_page_size_is_ours_and_at_most_25(db_session, monkeypatch):
    assert 1 <= catalogue_tree.PAGE_SIZE <= 25
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={fix.TREE_PATH: _many(30)}))

    first = _page(db_session, s)
    second = _page(db_session, s, page=2)

    assert (len(first.rows), first.next_page, first.total) == (catalogue_tree.PAGE_SIZE, 2, 30)
    assert (len(second.rows), second.next_page) == (30 - catalogue_tree.PAGE_SIZE, None)


def test_the_facet_panel_asks_at_most_the_tree_and_nothing_before_a_brand(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()}))
    scope = {"tenant_id": s.connection.tenant_id, "actor_id": s.user.id, "vehicle_kind": KIND, "model_group_key": None}

    before = catalogue_browse.compute_facets(db_session, brand=None, **scope)
    assert before.state is CatalogueBrowseState.OK and before.coded == {}
    assert _catalogue_requests(s.fake) == [], "no brand chosen: nothing is asked"

    first = catalogue_browse.compute_facets(db_session, brand=BRAND, **scope)
    again = catalogue_browse.compute_facets(db_session, brand=BRAND, **scope)
    assert first.coded == again.coded and set(first.coded) == set(catalogue_browse.FACET_FIELDS)
    requests = _catalogue_requests(s.fake)
    assert [r.path for r in requests] == [fix.TREE_PATH], "the tree once, never a request per field"


def test_the_filtered_variant_list_and_its_distinct_facets_are_never_requested(db_session, monkeypatch):
    """What auto-i-dat refuses external clients (its mail of 2026-12-01) is
    never asked, whatever the screen does: no `/vehiclecatalog` list, no model-
    group list path, no `exfilter`, `fields` or `page[number]` parameter."""

    s = _connected(
        db_session, monkeypatch,
        FakeAutoi(api_bodies={"/vehiclecatalog/brand/passenger": fix.brands_body(), fix.TREE_PATH: _many(30)}),
    )
    scope = {"tenant_id": s.connection.tenant_id, "actor_id": s.user.id, "vehicle_kind": KIND}

    catalogue_browse.list_brands(db_session, **scope)
    catalogue_browse.list_model_groups(db_session, brand=BRAND, mode=CatalogueBrowseMode.BUILD, **scope)
    _page(db_session, s, filters=VariantFilters(coded={"fuelType": "diesel"}, numeric_max={"doors": 5}, q="Version"))
    _page(db_session, s, page=2, sort=[BrowseSort("kw", True)])
    catalogue_browse.compute_facets(db_session, brand=BRAND, model_group_key=fix.DEMO_MODEL_GROUP_KEY, **scope)

    paths = [r.path for r in _catalogue_requests(s.fake)]
    assert sorted(paths) == sorted(["/vehiclecatalog/brand/passenger", fix.TREE_PATH])
    keys = {key for r in s.fake.api_requests() for key, _ in r.query}
    assert not keys & {"exfilter", "fields", "page[number]", "filter[brand]", "filter[type]"}


def test_brands_and_model_groups_are_one_request_each_and_cached_ones_none(db_session, monkeypatch):
    """KAN-892 PR-2: the brand list and a brand's tree (the model groups' source)
    are the shared cache's — one request each when absent or stale, none while
    fresh."""

    s = _connected(
        db_session, monkeypatch,
        FakeAutoi(api_bodies={
            "/vehiclecatalog/brand/passenger": fix.brands_body(),
            fix.TREE_PATH: fix.tree_two_groups(),
        }),
    )

    brands = catalogue_browse.list_brands(db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND)
    groups = catalogue_browse.list_model_groups(
        db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND, brand=BRAND,
        mode=CatalogueBrowseMode.BUILD,
    )

    assert [b.name for b in brands.items] == ["Testmarke", "Zweitmarke"]
    assert [g.model_group_key for m in groups.items for g in m.generations] == [fix.DEMO_MODEL_GROUP_KEY], (
        "build mode: in production (each model once with its generations, KAN-981)"
    )
    assert len(_catalogue_requests(s.fake)) == 2, "one brand list, one tree"

    again = catalogue_browse.list_brands(db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND)
    groups_again = catalogue_browse.list_model_groups(
        db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND, brand=BRAND,
        mode=CatalogueBrowseMode.RECORD,
    )
    assert again.items == brands.items and len(groups_again.items) == 2
    assert len(_catalogue_requests(s.fake)) == 2, "a fresh brand list and a fresh tree send nothing"


def test_an_unscoped_variant_query_is_refused_before_anything_is_sent(db_session, monkeypatch):
    from app.core.errors import UnprocessableEntityError

    s = _connected(db_session, monkeypatch, FakeAutoi())
    with pytest.raises(UnprocessableEntityError):
        catalogue_browse.browse_variants(
            db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind=KIND, brand=None,
            model_group_key=None, filters=VariantFilters(), sort=[], page=1,
        )
    assert s.fake.api_requests() == []


def test_a_betrieb_without_a_connection_sends_nothing(db_session, monkeypatch):
    s = _connected(db_session, monkeypatch, FakeAutoi())
    result = catalogue_browse.browse_variants(
        db_session, tenant_id=uuid.uuid4(), actor_id=None, vehicle_kind=KIND, brand=BRAND, model_group_key=None,
        filters=VariantFilters(), sort=[], page=1,
    )
    assert result.state is CatalogueBrowseState.NOT_CONFIGURED and result.rows == []
    assert s.fake.api_requests() == []
