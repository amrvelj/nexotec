"""KAN-892 PR-2 — the catalogue tree cache (`services/catalogue_tree.py`):
auto-i-dat's brand tree and brand list, stored once for every Betrieb, fetched
because a user opened a browse, refreshed after 30 days.

Through the real identAPI adapter over the fake transport
(`tests/identapi_support.py`, the tree fixture of `tests/identapi_fixtures.py`):
fetch and store, zero requests while fresh, the re-fetch after 30 days, a
failed or refused re-fetch, an empty tree, no transaction held across the
provider call, and two requests for the same brand at once (one request).
"""

from __future__ import annotations

import datetime as dt
import threading
import time
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import create_access_token
from app.core.base import utcnow
from app.integration.models.call_log import CallStatus, IntegrationCallLog
from app.integration.models.provider import IntegrationProvider
from app.integration.services import resilience
from app.vehicle.models.catalogue_tree import CatalogueBrandList, CatalogueTreeSnapshot, CatalogueTreeVersion
from app.vehicle.schemas.catalogue import CatalogueBrowseOperation, CatalogueBrowseState
from app.vehicle.services import catalogue_browse, catalogue_tree
from app.vehicle.services.catalogue_sync import find_enabled_vehicle_data_connection
from tests import identapi_fixtures as fix
from tests import identapi_support as fx
from tests.identapi_support import FakeAutoi
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.race_support import LOCK_WAIT_SECONDS, hold_until_released
from tests.vehicle.test_provider_code_map_seed import _seed_migration

KIND_CODE = "01"
BRAND = "Testmarke"
BRANDS_PATH = "/vehiclecatalog/brand/passenger"


@pytest.fixture(autouse=True)
def _fresh_adapter_state():
    yield
    fx.uninstall()
    for connection_id in list(resilience._CIRCUITS):
        resilience.reset_circuit(connection_id)


def _ensure_tree(db: Session, s: fx.Setup, *, brand: str = BRAND) -> catalogue_tree.TreeOutcome:
    found = find_enabled_vehicle_data_connection(db, tenant_id=s.connection.tenant_id)
    assert found is not None
    connection, provider_code = found
    return catalogue_tree.ensure_tree(
        db, connection=connection, provider_code=provider_code, actor_id=s.user.id,
        vehicle_kind_code=KIND_CODE, brand=brand,
    )


def _tree_requests(fake: FakeAutoi) -> list:
    return fake.api_requests_to(fix.TREE_PATH)


def _versions(db: Session, snapshot_id) -> list[CatalogueTreeVersion]:
    return list(
        db.scalars(
            select(CatalogueTreeVersion)
            .where(CatalogueTreeVersion.snapshot_id == snapshot_id)
            .order_by(CatalogueTreeVersion.fz_key)
            .execution_options(populate_existing=True)
        )
    )


def _snapshot(db: Session) -> CatalogueTreeSnapshot:
    (row,) = db.scalars(select(CatalogueTreeSnapshot).execution_options(populate_existing=True)).all()
    return row


def _age(db: Session, model, *, days: int) -> None:
    for row in db.scalars(select(model)).all():
        row.fetched_at = utcnow() - dt.timedelta(days=days)
        row.last_attempt_at = row.fetched_at
        if row.last_failed_at is not None:
            row.last_failed_at = row.fetched_at
    db.commit()


def _end_back_off(db: Session, model) -> None:
    """Time passes beyond `RETRY_AFTER_FAILURE` since the last failure."""

    for row in db.scalars(select(model).execution_options(populate_existing=True)).all():
        if row.last_failed_at is not None:
            row.last_failed_at -= catalogue_tree.RETRY_AFTER_FAILURE + dt.timedelta(seconds=1)
            row.last_attempt_at = row.last_failed_at
    db.commit()


# -- fetch, store, freshness ---------------------------------------------------------------


def test_an_absent_tree_is_fetched_once_and_stored_and_a_fresh_one_asks_nothing(db_session, monkeypatch):
    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()}))

    first = _ensure_tree(db_session, s)

    assert first.state is CatalogueBrowseState.OK and first.snapshot_id is not None
    (request,) = _tree_requests(s.fake)
    assert sorted(request.query) == sorted(
        [("brand", BRAND), ("vehicleType", "passenger"), ("lang", "de"), ("modelGeneration", "true")]
    )
    snapshot = _snapshot(db_session)
    assert (snapshot.provider_code, snapshot.vehicle_kind_code, snapshot.brand_key, snapshot.brand) == (
        "auto_i_dat", KIND_CODE, "testmarke", BRAND,
    )
    assert snapshot.fetched_at is not None and snapshot.version_count == 3 and snapshot.fetch_duration_ms is not None
    versions = _versions(db_session, snapshot.id)
    assert [v.fz_key for v in versions] == [fix.DEMO_FZ_KEY, fix.DEMO_FZ_KEY_2, fix.DEMO_FZ_KEY_3]
    first_version = versions[0]
    assert (first_version.model, first_version.model_group_key, first_version.fuel_code, first_version.kw) == (
        "Prüfling", fix.DEMO_MODEL_GROUP_KEY, "3", 150,
    )
    assert first_version.type_approval_numbers == [fix.DEMO_TYPE_APPROVAL, "1ZZ912"]
    assert first_version.catalogue_prices == [{"year": 2023, "price": 58900}]
    (row,) = db_session.scalars(
        select(IntegrationCallLog).where(IntegrationCallLog.capability == "vehiclecatalog_brands")
    ).all()
    assert (row.status, row.http_status, row.purpose) == (CallStatus.SUCCESS, 200, "catalogue_tree")

    # fresh: zero requests, the same snapshot — for any spelling of the brand
    again = _ensure_tree(db_session, s, brand="  TESTMARKE ")
    assert again == first
    assert len(_tree_requests(s.fake)) == 1


def test_the_tree_is_shared_by_every_betrieb(db_session, monkeypatch):
    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()}))
    first = _ensure_tree(db_session, s)

    provider = db_session.get(IntegrationProvider, s.connection.provider_id)
    second = fx.make_connection(db_session, provider, tenant_id=uuid.uuid4(), secrets=s.secrets)
    other_user = fx.make_user(db_session, tenant_id=second.tenant_id, email="bea.tester@example.test")
    other = fx.Setup(fake=s.fake, secrets=s.secrets, connection=second, user=other_user)

    shared = _ensure_tree(db_session, other)

    assert shared.snapshot_id == first.snapshot_id, "one cache for every Betrieb (Anto, 2026-12-01)"
    assert len(_tree_requests(s.fake)) == 1


def test_a_tree_older_than_30_days_is_fetched_again_and_replaced_whole(db_session, monkeypatch):
    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()}))
    first = _ensure_tree(db_session, s)
    _age(db_session, CatalogueTreeSnapshot, days=29)
    assert _ensure_tree(db_session, s) == first and len(_tree_requests(s.fake)) == 1, "29 days: still fresh"

    _age(db_session, CatalogueTreeSnapshot, days=31)
    smaller = fix.tree_brand(models=[{
        "model": "Prüfling", "modelFr": None, "modelGroupKey": fix.DEMO_MODEL_GROUP_KEY,
        "productionYearFrom": "2021", "productionYearTo": "0000",
        "versions": [fix.tree_version(fzkey="01911009", version="3.0 neu")],
    }])
    s.fake.api_bodies[fix.TREE_PATH] = fix.tree_body(smaller)

    refreshed = _ensure_tree(db_session, s)

    assert refreshed.state is CatalogueBrowseState.OK and refreshed.snapshot_id == first.snapshot_id
    assert len(_tree_requests(s.fake)) == 2
    assert [v.fz_key for v in _versions(db_session, first.snapshot_id)] == ["01911009"], "the old rows are gone"
    snapshot = _snapshot(db_session)
    assert snapshot.version_count == 1 and utcnow() - snapshot.fetched_at < dt.timedelta(minutes=1)


def _make_shape_one(db: Session) -> None:
    """A tree as stored before KAN-917: asked without the model generations."""

    snapshot = _snapshot(db)
    snapshot.tree_shape = 1
    db.commit()


def test_kan917_a_young_tree_of_an_older_request_shape_is_fetched_again_once(db_session, monkeypatch):
    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()}))
    first = _ensure_tree(db_session, s)
    assert _snapshot(db_session).tree_shape == catalogue_tree.TREE_SHAPE == 2, "a tree fetched now is the new shape"
    assert _ensure_tree(db_session, s) == first and len(_tree_requests(s.fake)) == 1, "a current tree asks nothing"

    _make_shape_one(db_session)
    refetched = _ensure_tree(db_session, s)

    assert (refetched.state, refetched.snapshot_id) == (CatalogueBrowseState.OK, first.snapshot_id)
    assert len(_tree_requests(s.fake)) == 2, "one day old, but of the old shape: asked once more"
    assert _snapshot(db_session).tree_shape == catalogue_tree.TREE_SHAPE
    assert _ensure_tree(db_session, s) == refetched and len(_tree_requests(s.fake)) == 2, "then current: nothing sent"


def test_kan917_a_failed_fetch_of_an_older_shape_serves_the_old_tree_and_backs_off(db_session, monkeypatch):
    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()}))
    first = _ensure_tree(db_session, s)
    _make_shape_one(db_session)
    s.fake.api_status[fix.TREE_PATH] = 503

    served = _ensure_tree(db_session, s)

    assert (served.state, served.snapshot_id) == (CatalogueBrowseState.OK, first.snapshot_id), "the old tree serves"
    assert len(_versions(db_session, first.snapshot_id)) == 3
    snapshot = _snapshot(db_session)
    assert snapshot.tree_shape == 1 and snapshot.last_failure == "ProviderTransportError", "still the old shape"
    assert _ensure_tree(db_session, s) == served and len(_tree_requests(s.fake)) == 1 + 2, "backing off: none sent"
    _end_back_off(db_session, CatalogueTreeSnapshot)
    s.fake.api_status.pop(fix.TREE_PATH)
    _ensure_tree(db_session, s)
    assert len(_tree_requests(s.fake)) == 1 + 2 + 1 and _snapshot(db_session).tree_shape == catalogue_tree.TREE_SHAPE


def test_a_failed_re_fetch_serves_the_old_tree_and_with_nothing_stored_is_unavailable(db_session, monkeypatch):
    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()}))
    first = _ensure_tree(db_session, s)
    _age(db_session, CatalogueTreeSnapshot, days=31)
    s.fake.api_status[fix.TREE_PATH] = 503

    stale = _ensure_tree(db_session, s)

    assert stale.state is CatalogueBrowseState.OK and stale.snapshot_id == first.snapshot_id, "the old tree serves"
    assert len(_versions(db_session, first.snapshot_id)) == 3
    snapshot = _snapshot(db_session)
    assert snapshot.last_failure == "ProviderTransportError" and snapshot.last_failed_at is not None
    assert utcnow() - snapshot.fetched_at > dt.timedelta(days=30), "still stale: the next open asks again"

    # KAN-892 PR-3: for RETRY_AFTER_FAILURE the old tree serves without asking again
    backed_off = _ensure_tree(db_session, s)
    assert (backed_off.state, backed_off.snapshot_id) == (CatalogueBrowseState.OK, first.snapshot_id)
    assert len(_tree_requests(s.fake)) == 1 + 2, "the failed open was one request and its one retry; none since"
    _end_back_off(db_session, CatalogueTreeSnapshot)
    stale_again = _ensure_tree(db_session, s)
    assert stale_again.snapshot_id == first.snapshot_id
    assert len(_tree_requests(s.fake)) == 1 + 2 * 2, "after the back-off the next open asks again"

    nothing = _ensure_tree(db_session, s, brand="Zweitmarke")
    assert (nothing.state, nothing.snapshot_id) == (CatalogueBrowseState.UNAVAILABLE, None)


def test_a_refused_fetch_is_not_in_contract_even_with_a_tree_stored(db_session, monkeypatch):
    """The cache is no way around the licence."""

    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()}))
    _ensure_tree(db_session, s)
    _age(db_session, CatalogueTreeSnapshot, days=31)
    s.fake.api_status[fix.TREE_PATH] = 403

    refused = _ensure_tree(db_session, s)

    assert (refused.state, refused.snapshot_id, refused.refused) == (CatalogueBrowseState.NOT_IN_CONTRACT, None, True)
    assert _snapshot(db_session).last_failure == "ProviderNotEntitledError"


def test_an_empty_tree_is_never_stored_as_fresh(db_session, monkeypatch):
    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: {"data": [], "meta": {}}}))

    empty = _ensure_tree(db_session, s)

    assert (empty.state, empty.snapshot_id) == (CatalogueBrowseState.OK, None), "nothing for this brand, nothing stored"
    snapshot = _snapshot(db_session)
    assert (snapshot.fetched_at, snapshot.last_failure, snapshot.version_count) == (None, catalogue_tree.EMPTY_TREE, 0)
    _ensure_tree(db_session, s)
    assert len(_tree_requests(s.fake)) == 2, "the next open asks again"


def test_an_out_of_scope_answer_is_a_failed_attempt_never_stored(db_session, monkeypatch):
    s = fx.connected(
        db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_body(fix.tree_brand("Zweitmarke"))})
    )

    outcome = _ensure_tree(db_session, s)

    assert (outcome.state, outcome.snapshot_id) == (CatalogueBrowseState.UNAVAILABLE, None)
    snapshot = _snapshot(db_session)
    assert (snapshot.fetched_at, snapshot.last_failure) == (None, "ProviderAnswerOutOfScopeError")
    assert db_session.scalar(select(func.count()).select_from(CatalogueTreeVersion)) == 0


# -- the lock and the claim ------------------------------------------------------------------


@dataclass
class _WatchedAutoi(FakeAutoi):
    """Records, for each tree request, whether the request's own session held a
    transaction while the provider answered."""

    watched: Session | None = None
    in_transaction: list[bool] = field(default_factory=list)

    def _ident_api(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == fix.TREE_PATH and self.watched is not None:
            self.in_transaction.append(self.watched.in_transaction())
        return super()._ident_api(request)


def test_no_transaction_is_held_across_the_provider_call(db_session, monkeypatch):
    fake = _WatchedAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()})
    s = fx.connected(db_session, monkeypatch, fake=fake)
    fake.watched = db_session

    _ensure_tree(db_session, s)

    assert fake.in_transaction == [False], "the claim committed before the request left, the store began after"


@dataclass
class _GatedAutoi(FakeAutoi):
    """Holds every tree request until `release` is set."""

    entered: threading.Event = field(default_factory=threading.Event)
    release: threading.Event = field(default_factory=threading.Event)

    def _ident_api(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == fix.TREE_PATH:
            self.entered.set()
            hold_until_released(self.release)
        return super()._ident_api(request)


@NEEDS_ITS_OWN_CONNECTION
def test_two_opens_of_the_same_brand_at_once_send_one_request(db_session, engine, monkeypatch):
    """Two Betriebe's sessions open the same brand together: the first claims
    and fetches; the second finds the claim, sends nothing, waits for the
    first one's tree and serves it."""

    fake = _GatedAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()})
    s = fx.connected(db_session, monkeypatch, fake=fake)
    monkeypatch.setattr(catalogue_tree, "POLL_EVERY", 0.05)
    outcomes: dict[str, catalogue_tree.TreeOutcome] = {}

    def open_in(name: str) -> None:
        with Session(bind=engine, autoflush=False, expire_on_commit=False) as own:
            outcomes[name] = _ensure_tree(own, s)

    first = threading.Thread(target=open_in, args=("first",))
    first.start()
    assert fake.entered.wait(LOCK_WAIT_SECONDS), "the first open reached the provider"

    # KAN-1003: the first is released only once the second is seen polling
    # for its claim — observed, not a 0.5 s timer that a slow start outruns.
    def poll_sleep(seconds: float) -> None:
        polled.append(seconds)
        fake.release.set()
        time.sleep(seconds)

    polled: list[float] = []
    monkeypatch.setattr(catalogue_tree, "time", SimpleNamespace(monotonic=time.monotonic, sleep=poll_sleep))
    open_in("second")  # waits on the first one's claim, polling the row
    assert polled, "the second open never waited on the first one's claim"
    first.join(LOCK_WAIT_SECONDS)

    assert outcomes["first"].state is CatalogueBrowseState.OK and outcomes["first"].snapshot_id is not None
    assert outcomes["second"] == outcomes["first"], "the second open serves the first one's tree"
    assert len(_tree_requests(fake)) == 1, "one request for both"


def test_while_another_open_fetches_a_stale_tree_serves_at_once(db_session, monkeypatch):
    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()}))
    first = _ensure_tree(db_session, s)
    _age(db_session, CatalogueTreeSnapshot, days=31)
    snapshot = _snapshot(db_session)
    snapshot.last_attempt_at = utcnow()  # another open's claim, still running
    db_session.commit()

    outcome = _ensure_tree(db_session, s)

    assert outcome == first and len(_tree_requests(s.fake)) == 1, "the stale tree serves, nothing is sent"


def test_with_nothing_stored_an_open_waits_for_another_ones_claim_then_answers_unavailable(db_session, monkeypatch):
    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()}))
    monkeypatch.setattr(catalogue_tree, "WAIT_FOR_OTHER", 0.3)
    monkeypatch.setattr(catalogue_tree, "POLL_EVERY", 0.05)
    db_session.add(CatalogueTreeSnapshot(
        provider_code="auto_i_dat", vehicle_kind_code=KIND_CODE, brand_key="testmarke", brand=BRAND,
        version_count=0, last_attempt_at=utcnow(),
    ))
    db_session.commit()

    outcome = _ensure_tree(db_session, s)

    assert (outcome.state, outcome.snapshot_id) == (CatalogueBrowseState.UNAVAILABLE, None)
    assert _tree_requests(s.fake) == [], "another open holds the claim: nothing is sent"

    # a claim older than the lease is an open that died: the next one fetches
    stale_claim = _snapshot(db_session)
    stale_claim.last_attempt_at = utcnow() - catalogue_tree.LEASE - dt.timedelta(seconds=1)
    db_session.commit()
    assert _ensure_tree(db_session, s).state is CatalogueBrowseState.OK
    assert len(_tree_requests(s.fake)) == 1


# -- the brand list ----------------------------------------------------------------------------


def _connected_with_codes(db_session, monkeypatch, fake: FakeAutoi) -> fx.Setup:
    s = fx.connected(db_session, monkeypatch, fake=fake)
    _seed_migration()._seed(db_session.connection())
    db_session.commit()
    return s


def _brands(db_session, s: fx.Setup):
    return catalogue_browse.list_brands(
        db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind="passenger_car"
    )


def test_the_brand_list_is_fetched_once_and_served_from_the_cache_while_fresh(db_session, monkeypatch):
    s = _connected_with_codes(db_session, monkeypatch, FakeAutoi(api_bodies={BRANDS_PATH: fix.brands_body()}))

    first = _brands(db_session, s)
    second = _brands(db_session, s)

    assert first.state is CatalogueBrowseState.OK and [b.name for b in first.items] == ["Testmarke", "Zweitmarke"]
    assert second.items == first.items and second.items[0].models == ["Prüfling", "Muster"]
    assert len(s.fake.api_requests_to(BRANDS_PATH)) == 1, "fresh: zero requests"
    (row,) = db_session.scalars(select(CatalogueBrandList)).all()
    assert (row.provider_code, row.vehicle_kind_code) == ("auto_i_dat", KIND_CODE)


def test_a_stale_brand_list_is_fetched_again_and_a_failed_re_fetch_serves_the_old_one(db_session, monkeypatch):
    s = _connected_with_codes(db_session, monkeypatch, FakeAutoi(api_bodies={BRANDS_PATH: fix.brands_body()}))
    _brands(db_session, s)
    _age(db_session, CatalogueBrandList, days=31)
    s.fake.api_status[BRANDS_PATH] = 503

    stale = _brands(db_session, s)

    assert stale.state is CatalogueBrowseState.OK and [b.name for b in stale.items] == ["Testmarke", "Zweitmarke"]
    s.fake.api_status.pop(BRANDS_PATH)
    s.fake.api_bodies[BRANDS_PATH] = fix.body([{"brand": "Drittmarke", "brandNr": "913", "models": []}])
    assert [b.name for b in _brands(db_session, s).items] == ["Testmarke", "Zweitmarke"], "backing off: the old list"
    _end_back_off(db_session, CatalogueBrandList)
    fresh = _brands(db_session, s)
    assert [b.name for b in fresh.items] == ["Drittmarke"]


def test_a_refused_brand_list_is_not_in_contract_and_names_the_brands_query(db_session, monkeypatch):
    s = _connected_with_codes(db_session, monkeypatch, FakeAutoi(api_bodies={BRANDS_PATH: fix.brands_body()}))
    _brands(db_session, s)
    _age(db_session, CatalogueBrandList, days=31)
    s.fake.api_status[BRANDS_PATH] = 403

    refused = _brands(db_session, s)

    assert (refused.state, refused.items) == (CatalogueBrowseState.NOT_IN_CONTRACT, [])
    assert refused.refusal is not None and refused.refusal.operation is CatalogueBrowseOperation.BRANDS
    assert refused.refusal.licence_option is None


def test_a_betrieb_without_a_connection_reads_no_cached_brand_list(db_session, monkeypatch):
    """The cache is no way around a missing connection either."""

    s = _connected_with_codes(db_session, monkeypatch, FakeAutoi(api_bodies={BRANDS_PATH: fix.brands_body()}))
    _brands(db_session, s)

    contract_less = catalogue_browse.list_brands(
        db_session, tenant_id=uuid.uuid4(), actor_id=None, vehicle_kind="passenger_car"
    )
    assert (contract_less.state, contract_less.items) == (CatalogueBrowseState.NOT_CONFIGURED, [])


def _stored_brands(db_session, s: fx.Setup):
    return catalogue_browse.list_brands(
        db_session, tenant_id=s.connection.tenant_id, actor_id=s.user.id, vehicle_kind="passenger_car", stored_only=True
    )


def test_the_stored_brand_list_is_read_without_ever_asking_the_provider(db_session, monkeypatch):
    """KAN-948: «Marke» in the valuation proposes the catalogue's brands. Using a form field sends no
    counted request, whatever is stored: nothing, a fresh list, one older than 30 days."""

    s = _connected_with_codes(db_session, monkeypatch, FakeAutoi(api_bodies={BRANDS_PATH: fix.brands_body()}))

    absent = _stored_brands(db_session, s)
    assert (absent.state, absent.items) == (CatalogueBrowseState.UNAVAILABLE, [])
    assert s.fake.api_requests() == [] and db_session.scalars(select(CatalogueBrandList)).all() == []

    _brands(db_session, s)  # a browse stores the list, for every Betrieb
    assert [b.name for b in _stored_brands(db_session, s).items] == ["Testmarke", "Zweitmarke"]
    _age(db_session, CatalogueBrandList, days=31)
    stale = _stored_brands(db_session, s)

    assert stale.state is CatalogueBrowseState.OK and [b.name for b in stale.items] == ["Testmarke", "Zweitmarke"]
    assert len(s.fake.api_requests_to(BRANDS_PATH)) == 1, "the browse's own request and no other"


def test_a_failed_first_fetch_leaves_no_stored_brand_list_to_read(db_session, monkeypatch):
    """The row of a fetch that failed holds no list: it is not read as an empty one."""

    s = _connected_with_codes(db_session, monkeypatch, FakeAutoi(api_bodies={BRANDS_PATH: fix.brands_body()}))
    s.fake.api_status[BRANDS_PATH] = 403
    _brands(db_session, s)
    asked = len(s.fake.api_requests_to(BRANDS_PATH))

    refused = _stored_brands(db_session, s)

    assert (refused.state, refused.items) == (CatalogueBrowseState.UNAVAILABLE, [])
    assert len(s.fake.api_requests_to(BRANDS_PATH)) == asked


def test_the_stored_brand_list_needs_the_betriebs_own_connection(client, db_session, monkeypatch):
    """Over HTTP, `storedOnly=true`: the shared list is no way around a missing connection, and a
    Betrieb that never looked up a brand itself reads what another one's browse stored."""

    s = _connected_with_codes(db_session, monkeypatch, FakeAutoi(api_bodies={BRANDS_PATH: fix.brands_body()}))
    _brands(db_session, s)
    contract_less = catalogue_browse.list_brands(
        db_session, tenant_id=uuid.uuid4(), actor_id=None, vehicle_kind="passenger_car", stored_only=True
    )
    assert (contract_less.state, contract_less.items) == (CatalogueBrowseState.NOT_CONFIGURED, [])

    provider = db_session.get(IntegrationProvider, s.connection.provider_id)
    newcomer = fx.make_connection(db_session, provider, tenant_id=uuid.uuid4(), secrets=s.secrets)
    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=newcomer.tenant_id, group_id=uuid.uuid4(), roles=frozenset(), is_dealer_manager=False
    )
    answer = client.get(
        "/v1/catalogue/brands", params={"storedOnly": "true"}, headers={"Authorization": f"Bearer {token}"}
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["state"] == "ok"
    assert [b["name"] for b in answer.json()["items"]] == ["Testmarke", "Zweitmarke"]
    assert len(s.fake.api_requests_to(BRANDS_PATH)) == 1, "the first Betrieb's browse and no other request"


# -- every claim ends (review of PR-2, F1/F2) ------------------------------------------------------


def test_a_store_that_fails_ends_the_claim_and_the_old_tree_serves(db_session, monkeypatch):
    """A store the database refuses (a value wider than its column, say) is
    no 500 and leaves no claim open: the failure is recorded, the old tree
    serves, and the next open asks again at once."""

    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()}))
    first = _ensure_tree(db_session, s)
    _age(db_session, CatalogueTreeSnapshot, days=31)

    def refused(*_args, **_kwargs):
        raise ValueError("the database refused the row")

    monkeypatch.setattr(catalogue_tree, "_version_row", refused)
    stale = _ensure_tree(db_session, s)

    assert (stale.state, stale.snapshot_id) == (CatalogueBrowseState.OK, first.snapshot_id), "the old tree serves"
    assert len(_versions(db_session, first.snapshot_id)) == 3, "the old rows are untouched"
    snapshot = _snapshot(db_session)
    assert snapshot.last_failure == "ValueError" and snapshot.last_failed_at >= snapshot.last_attempt_at
    monkeypatch.undo()
    fx.install(monkeypatch, s.fake, s.secrets)
    assert _ensure_tree(db_session, s).snapshot_id == first.snapshot_id
    assert len(_tree_requests(s.fake)) == 2, "the claim ended; backing off, the old tree serves without a request"
    _end_back_off(db_session, CatalogueTreeSnapshot)
    assert _ensure_tree(db_session, s).snapshot_id == first.snapshot_id
    assert len(_tree_requests(s.fake)) == 3, "after the back-off the next open asks again"


def test_with_nothing_stored_a_failed_store_or_an_unexpected_answer_is_unavailable_and_ends_the_claim(
    db_session, monkeypatch
):
    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()}))
    monkeypatch.setattr(catalogue_tree, "WAIT_FOR_OTHER", 0.2)
    monkeypatch.setattr(catalogue_tree, "POLL_EVERY", 0.05)

    def refused(*_args, **_kwargs):
        raise ValueError("the database refused the row")

    monkeypatch.setattr(catalogue_tree, "_version_row", refused)
    outcome = _ensure_tree(db_session, s)
    assert (outcome.state, outcome.snapshot_id) == (CatalogueBrowseState.UNAVAILABLE, None)
    assert _snapshot(db_session).last_failure == "ValueError"

    from app.integration.adapters import identapi_parse

    def unexpected(*_args, **_kwargs):
        raise TypeError("an answer of another shape")

    monkeypatch.setattr(identapi_parse, "parse_catalogue_tree", unexpected)
    outcome = _ensure_tree(db_session, s)
    assert (outcome.state, outcome.snapshot_id) == (CatalogueBrowseState.UNAVAILABLE, None)
    assert _snapshot(db_session).last_failure == "TypeError"
    assert len(_tree_requests(s.fake)) == 2, "each open asked once: no claim was left open to wait on"


def test_an_empty_brand_list_is_never_stored_and_the_old_list_serves(db_session, monkeypatch):
    s = _connected_with_codes(db_session, monkeypatch, FakeAutoi(api_bodies={BRANDS_PATH: {"data": [], "meta": {}}}))

    empty = _brands(db_session, s)
    assert (empty.state, empty.items) == (CatalogueBrowseState.OK, [])
    (row,) = db_session.scalars(select(CatalogueBrandList).execution_options(populate_existing=True)).all()
    assert (row.fetched_at, row.last_failure) == (None, catalogue_tree.EMPTY_BRAND_LIST)

    s.fake.api_bodies[BRANDS_PATH] = fix.brands_body()
    assert [b.name for b in _brands(db_session, s).items] == ["Testmarke", "Zweitmarke"], "the next open asked again"
    _age(db_session, CatalogueBrandList, days=31)
    s.fake.api_bodies[BRANDS_PATH] = {"data": [], "meta": {}}

    stale = _brands(db_session, s)

    assert [b.name for b in stale.items] == ["Testmarke", "Zweitmarke"], "an empty answer never replaces a stored list"
    assert len(s.fake.api_requests_to(BRANDS_PATH)) == 3


# -- the back-off after a failed re-fetch (KAN-892 PR-3) --------------------------------------------


def test_a_refused_fetch_holds_no_other_betrieb_back_and_nothing_stored_holds_nothing_back(db_session, monkeypatch):
    """A 403 is one Betrieb's licence answer: the back-off never follows it.
    With nothing stored there is no back-off either: asking is the only way."""

    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()}))
    _ensure_tree(db_session, s)
    _age(db_session, CatalogueTreeSnapshot, days=31)
    s.fake.api_status[fix.TREE_PATH] = 403
    assert _ensure_tree(db_session, s).state is CatalogueBrowseState.NOT_IN_CONTRACT
    assert _ensure_tree(db_session, s).state is CatalogueBrowseState.NOT_IN_CONTRACT, "asked again: no back-off after a 403"
    assert len(_tree_requests(s.fake)) == 3

    s.fake.api_status[fix.TREE_PATH] = 503
    for _ in range(2):
        assert _ensure_tree(db_session, s, brand="Zweitmarke").state is CatalogueBrowseState.UNAVAILABLE
    assert len(_tree_requests(s.fake)) == 3 + 2 * 2, "nothing stored: each open asks (one request and its retry)"


# -- the mapper: what a browsed row stores and shows (KAN-901) --------------------------------


def _tree_row(**overrides) -> CatalogueTreeVersion:
    values: dict = {
        "fz_key": "01911001", "brand_nr": "019", "model": "Prüfling", "model_group_key": "104911",
        "model_production_year_from": 2019, "version": "2.0 TDI", "production_from": 202103, "production_to": None,
        "fuel_code": "3", "catalogue_prices": [],
    }
    values.update(overrides)
    return CatalogueTreeVersion(**values)


def test_to_master_stores_no_price_and_maps_the_years_and_the_asked_kind():
    row = _tree_row(catalogue_prices=[{"year": 2023, "price": 58900}])
    master = catalogue_tree.to_master(row, brand="Testmarke", vehicle_kind_code=KIND_CODE)

    assert master.base_price is None, "the tree's price is shown, never stored (Anto, 2026-12-01)"
    assert (master.model_year_from, master.model_year_to) == (2021, None), "YYYYMM → year; no end = in production"
    assert (master.vehicle_kind_code, master.brand_display_name, master.brand_code) == (KIND_CODE, "Testmarke", "019")
    assert (master.fz_key, master.model_group_name, master.variant_name) == ("01911001", "Prüfling", "2.0 TDI")

    ended = catalogue_tree.to_master(_tree_row(production_to=202412), brand="Testmarke", vehicle_kind_code=KIND_CODE)
    assert ended.model_year_to == 2024
    no_start = catalogue_tree.to_master(_tree_row(production_from=None), brand="Testmarke", vehicle_kind_code=KIND_CODE)
    assert no_start.model_year_from == 2019, "without a production start, the model's first year"


def test_latest_price_is_the_latest_priced_year_and_ignores_zero_and_malformed_entries():
    assert catalogue_tree.latest_price(_tree_row()) is None, "no prices: nothing shown"
    assert catalogue_tree.latest_price(_tree_row(catalogue_prices=[{"year": 2024, "price": 0}])) is None, (
        "a price of 0 is no price"
    )
    row = _tree_row(
        catalogue_prices=[
            {"year": 2022, "price": 51000},
            {"year": 2023, "price": 58900},
            {"year": 2024, "price": 0},
            {"year": "2025", "price": 60000},
            {"year": 2026},
            "garbage",
        ]
    )
    assert catalogue_tree.latest_price(row) == (Decimal(58900), 2023)


def test_a_refused_store_logs_the_exception_class_only(db_session, monkeypatch, caplog):
    """The database's error text carries the refused statement's parameters —
    provider catalogue rows: the log names the class, never the text nor a
    traceback (KAN-892 PR-2 review; KAN-901)."""

    s = fx.connected(db_session, monkeypatch, fake=FakeAutoi(api_bodies={fix.TREE_PATH: fix.tree_body()}))
    monkeypatch.setattr(catalogue_tree, "WAIT_FOR_OTHER", 0.2)
    monkeypatch.setattr(catalogue_tree, "POLL_EVERY", 0.05)
    marker = "PROVIDER-ROW-58900-Prüfling"

    def refused(*_args, **_kwargs):
        raise ValueError(f"the database refused the row: {marker}")

    monkeypatch.setattr(catalogue_tree, "_version_row", refused)
    with caplog.at_level("DEBUG", logger=catalogue_tree.logger.name):
        _ensure_tree(db_session, s)

    store_logs = [r for r in caplog.records if r.name == catalogue_tree.logger.name and "store failed" in r.getMessage()]
    assert len(store_logs) == 1
    (record,) = store_logs
    assert record.getMessage().endswith(": ValueError")
    assert record.exc_info is None and record.exc_text is None, "no traceback: it would carry the text"
    assert all(marker not in r.getMessage() and not r.exc_info for r in caplog.records), "the text reaches no log line"
