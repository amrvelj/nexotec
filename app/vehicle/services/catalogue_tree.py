"""The catalogue tree cache (KAN-892; ADR-112 and ADR-023 as amended
2026-12-01) — auto-i-dat's brand-level catalogue data, fetched because a user
opened a browse, stored once for every Betrieb, refreshed when older than
`FRESH_FOR`.

Two caches, one rule (`_ensure`):

- **the brand tree** of one brand and one vehicle type
  (`ensure_tree` → `CatalogueTreeSnapshot` + its `CatalogueTreeVersion` rows);
- **the brand list** of one vehicle type (`ensure_brand_list` →
  `CatalogueBrandList`; Anto, 2026-12-01: it rarely changes and loads on every
  visit).

**Fresh** → zero provider requests. **Absent or stale** → exactly one, on the
requesting Betrieb's own connection (`call_capability`, one call-log row). The
request goes in three steps so that nothing holds a database connection across
the HTTP call (the gateway rule, `vehicle-gateway.md`):

1. *claim* — a short transaction under a transaction-scoped advisory lock on
   (cache, provider, type, brand): re-read the row, and unless it is fresh now
   or another request's claim is younger than `LEASE`, stamp
   `last_attempt_at` and commit. The lock is released by that commit.
2. *fetch* — with no transaction open on the request's session; the gateway
   writes its rows through its own brief session.
3. *store* — a short transaction under the same lock: the new data replaces
   the old in one transaction, so a reader never sees half a tree.

A request that finds another one fetching serves what is stored (stale or
not); with nothing stored it polls for up to `WAIT_FOR_OTHER` and then answers
`unavailable`. **A failed re-fetch keeps serving the old data as `ok`** — the
provider's 403 aside: the cache is no way around the licence, so the open
whose fetch is refused gets `not_in_contract` whatever is stored (another
Betrieb's open of a fresh tree reads it: the cache is shared, and that
Betrieb's own connection and licence option are checked first). **An empty
tree or brand list is never stored as fresh** (it would hide the brand, or
every brand, for 30 days): it is recorded as a failed attempt, and the next
open asks again. Any other failure after the claim — an unexpected answer, a
store the database refuses — ends the claim the same way, never as a 500 that
leaves other opens waiting on it. Never called by a job: guard 3 of
`test_no_bulk_catalogue_retrieval.py` stays whole.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, TypeVar

from sqlalchemy import delete, insert, select, text
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.text_collation import TextSortKey
from app.core.uuid7 import uuid7
from app.integration.public import (
    CatalogueBrandData,
    CatalogueModelGroupData,
    CatalogueTreeData,
    CatalogueTreeVersionData,
    ConnectionRef,
    ProviderAdapter,
    ProviderGatewayError,
    ProviderNotEntitledError,
    call_capability,
)
from app.vehicle.models.catalogue_tree import CatalogueBrandList, CatalogueTreeSnapshot, CatalogueTreeVersion
from app.vehicle.schemas.catalogue import CatalogueBrowseState

logger = logging.getLogger("app.vehicle.catalogue_tree")

# How long a stored tree or brand list serves without asking the provider again.
FRESH_FOR: Final = dt.timedelta(days=30)
# How long one request's claim to fetch stands: the identAPI's own timeout is
# 10 s per attempt with one retry, plus a token; a claim older than this is a
# request that died, and the next one fetches.
LEASE: Final = dt.timedelta(seconds=60)
# How long a request with nothing stored waits for another one's fetch, and
# how often it looks. Never a provider request: only the row is re-read.
WAIT_FOR_OTHER: Final = 25.0
POLL_EVERY: Final = 0.5

TREE_PURPOSE: Final = "catalogue_tree"
BRANDS_PURPOSE: Final = "catalogue_brands"
EMPTY_TREE: Final = "empty_tree"
EMPTY_BRAND_LIST: Final = "empty_brand_list"

_Row = TypeVar("_Row", CatalogueTreeSnapshot, CatalogueBrandList)
_Data = TypeVar("_Data")


def brand_key(brand: str) -> str:
    """The key a brand's snapshot is found by: spacing collapsed, case folded —
    the brand as asked, never as the provider spelt it back."""

    return " ".join(brand.split()).casefold()


@dataclass(frozen=True)
class TreeOutcome:
    """What a browse may read: `snapshot_id` names the stored tree (None:
    nothing stored for this brand yet, or nothing the provider has); `refused`
    is the provider's 403 on the fetch."""

    state: CatalogueBrowseState
    snapshot_id: uuid.UUID | None
    refused: bool = False


@dataclass(frozen=True)
class BrandListOutcome:
    state: CatalogueBrowseState
    items: list[CatalogueBrandData]
    refused: bool = False


# -- the rule --------------------------------------------------------------------------


def _lock_key(*parts: str) -> int:
    """One signed 64-bit key for `pg_advisory_xact_lock(bigint)` — a key space
    apart from the two-integer one the details loader uses. A collision only
    serialises two claims."""

    digest = hashlib.sha256("|".join(parts).encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _lock(db: Session, key: int) -> None:
    """Held until the short transaction it opens commits. The SQLite lane has no
    advisory locks and never counts as verification."""

    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


def _fresh(row: _FetchStateRow, now: dt.datetime) -> bool:
    return row.fetched_at is not None and now - row.fetched_at < FRESH_FOR


def _claimed_by_another(row: _FetchStateRow, now: dt.datetime) -> bool:
    """A claim younger than `LEASE` that has not ended — neither stored
    (`fetched_at`) nor failed (`last_failed_at`) since it was made."""

    claimed = row.last_attempt_at
    if claimed is None or now - claimed >= LEASE:
        return False
    ended = [moment for moment in (row.fetched_at, row.last_failed_at) if moment is not None and moment >= claimed]
    return not ended


_FetchStateRow = CatalogueTreeSnapshot | CatalogueBrandList


@dataclass(frozen=True)
class _Ensured:
    state: CatalogueBrowseState
    row_id: uuid.UUID | None
    has_data: bool
    refused: bool = False


def _ensure(
    db: Session,
    *,
    key: int,
    find: Callable[[], _Row | None],
    create: Callable[[], _Row],
    connection: ConnectionRef,
    actor_id: uuid.UUID | None,
    purpose: str,
    fetch: Callable[[ProviderAdapter], _Data],
    store: Callable[[_Row, _Data, int], bool],
    empty_failure: str,
) -> _Ensured:
    """Claim, fetch, store (the module docstring). `find` reads the row fresh
    from the database; `store` writes the fetched data on the row inside the
    store transaction and answers whether it now holds data (`False`: an
    empty answer, recorded as the failed attempt `empty_failure`, the stored
    data untouched).

    The claim commits the session: the caller has written nothing it would
    not commit (the browse reads only). **Every claim ends** — stored, or
    recorded as failed — whatever goes wrong after it: a provider failure, an
    answer that is not the shape expected, a store that the database refuses
    (a value wider than its column). A failure that is no provider failure is
    logged with its traceback and ends like one: the old data serves, else
    `unavailable` — never a 500 that leaves the claim open for other opens to
    wait on."""

    row = find()
    now = utcnow()
    if row is not None and _fresh(row, now):
        return _Ensured(CatalogueBrowseState.OK, row.id, True)

    # 1. claim
    _lock(db, key)
    row = find() or create()
    now = utcnow()
    if _fresh(row, now):
        db.commit()
        return _Ensured(CatalogueBrowseState.OK, row.id, True)
    if _claimed_by_another(row, now):
        db.commit()
        return _wait_for_other(db, find=find, since=row.last_attempt_at or now)
    claimed_at = now
    row.last_attempt_at = claimed_at
    db.commit()  # the lock goes with it; the request now holds no transaction

    # 2. fetch — no transaction open on `db` across the provider call
    started = time.monotonic()
    try:
        with call_capability(db, connection=connection, capability=purpose, actor_id=actor_id, purpose=purpose) as adapter:
            data = fetch(adapter)
    except ProviderNotEntitledError as exc:
        _record_failure(db, key=key, find=find, failure=type(exc).__name__)
        # The cache is no way around the licence: a refused fetch is refused, stored data or not.
        return _Ensured(CatalogueBrowseState.NOT_IN_CONTRACT, None, False, refused=True)
    except ProviderGatewayError as exc:
        logger.info("catalogue %s fetch failed: %s", purpose, type(exc).__name__)
        return _failed(db, key=key, find=find, failure=type(exc).__name__)
    except Exception as exc:  # an unexpected answer must still end the claim
        logger.exception("catalogue %s fetch failed unexpectedly", purpose)
        return _failed(db, key=key, find=find, failure=type(exc).__name__)
    duration_ms = int((time.monotonic() - started) * 1000)

    # 3. store
    try:
        _lock(db, key)
        row = find() or create()
        has_data = store(row, data, duration_ms)
        now = utcnow()
        if has_data:
            row.fetched_at = now
            row.last_failure = None
        else:
            row.last_failed_at = now
            row.last_failure = empty_failure
        held_data = row.fetched_at is not None
        row_id = row.id
        db.commit()
    except Exception as exc:  # a refused store must still end the claim
        db.rollback()
        logger.exception("catalogue %s store failed", purpose)
        return _failed(db, key=key, find=find, failure=type(exc).__name__)
    return _Ensured(CatalogueBrowseState.OK, row_id if held_data else None, held_data)


def _failed(db: Session, *, key: int, find: Callable[[], _Row | None], failure: str) -> _Ensured:
    """A claim that ended in a failure: recorded on the row; the old data
    serves as `ok`, else `unavailable`."""

    held = _record_failure(db, key=key, find=find, failure=failure)
    if held is not None and held.fetched_at is not None:
        return _Ensured(CatalogueBrowseState.OK, held.id, True)  # the old data serves
    return _Ensured(CatalogueBrowseState.UNAVAILABLE, None, False)


def _record_failure(
    db: Session, *, key: int, find: Callable[[], _Row | None], failure: str
) -> _Row | None:
    _lock(db, key)
    row = find()
    if row is not None:
        row.last_failed_at = utcnow()
        row.last_failure = failure[:64]
    db.commit()
    return row


def _wait_for_other(db: Session, *, find: Callable[[], _Row | None], since: dt.datetime) -> _Ensured:
    """Another request holds the claim: serve what is stored; with nothing
    stored, re-read the row (never the provider) until that request stored or
    failed, for at most `WAIT_FOR_OTHER`."""

    deadline = time.monotonic() + WAIT_FOR_OTHER
    while True:
        row = find()
        db.commit()  # no transaction held while sleeping
        if row is not None and row.fetched_at is not None:
            return _Ensured(CatalogueBrowseState.OK, row.id, True)
        failed = row is not None and row.last_failed_at is not None and row.last_failed_at >= since
        if failed or time.monotonic() >= deadline:
            return _Ensured(CatalogueBrowseState.UNAVAILABLE, None, False)
        time.sleep(POLL_EVERY)


# -- the brand tree ----------------------------------------------------------------------


def ensure_tree(
    db: Session,
    *,
    connection: ConnectionRef,
    provider_code: str,
    actor_id: uuid.UUID | None,
    vehicle_kind_code: str,
    brand: str,
) -> TreeOutcome:
    """The stored tree of one brand and one vehicle type, fetched first when it
    is absent or older than `FRESH_FOR` — at most one provider request. The
    caller has checked the brand (`catalogue_browse._check_scope`) and the
    Betrieb's licence option (`ident_basis`) before."""

    wanted = brand_key(brand)
    if not wanted:
        raise ValueError("A catalogue tree is kept for one brand (KAN-892).")

    def find() -> CatalogueTreeSnapshot | None:
        return db.scalar(
            select(CatalogueTreeSnapshot)
            .where(
                CatalogueTreeSnapshot.provider_code == provider_code,
                CatalogueTreeSnapshot.vehicle_kind_code == vehicle_kind_code,
                CatalogueTreeSnapshot.brand_key == wanted,
            )
            .execution_options(populate_existing=True)
        )

    def create() -> CatalogueTreeSnapshot:
        row = CatalogueTreeSnapshot(
            provider_code=provider_code, vehicle_kind_code=vehicle_kind_code, brand_key=wanted,
            brand=" ".join(brand.split()), version_count=0,
        )
        db.add(row)
        db.flush()
        return row

    def store(row: CatalogueTreeSnapshot, tree: CatalogueTreeData, duration_ms: int) -> bool:
        if not tree.versions:
            return False
        db.execute(delete(CatalogueTreeVersion).where(CatalogueTreeVersion.snapshot_id == row.id))
        db.execute(insert(CatalogueTreeVersion), [_version_row(row.id, version) for version in tree.versions])
        row.brand = tree.brand[:120]
        row.version_count = len(tree.versions)
        row.fetch_duration_ms = duration_ms
        return True

    ensured = _ensure(
        db,
        key=_lock_key("catalogue_tree", provider_code, vehicle_kind_code, wanted),
        find=find,
        create=create,
        connection=connection,
        actor_id=actor_id,
        purpose=TREE_PURPOSE,
        fetch=lambda adapter: adapter.fetch_catalogue_tree(vehicle_kind_code=vehicle_kind_code, brand=brand),
        store=store,
        empty_failure=EMPTY_TREE,
    )
    return TreeOutcome(state=ensured.state, snapshot_id=ensured.row_id if ensured.has_data else None, refused=ensured.refused)


def _version_row(snapshot_id: uuid.UUID, version: CatalogueTreeVersionData) -> dict[str, object]:
    return {
        "id": uuid7(),
        "snapshot_id": snapshot_id,
        "fz_key": version.fz_key,
        "vehicle_type": version.vehicle_type,
        "vehicle_type_nr": version.vehicle_type_nr,
        "brand_nr": version.brand_nr,
        "model_search": version.model_search,
        "model": version.model,
        "model_fr": version.model_fr,
        "model_group_key": version.model_group_key,
        "model_production_year_from": version.model_production_year_from,
        "model_production_year_to": version.model_production_year_to,
        "version": version.version,
        "version_fr": version.version_fr,
        "production_from": version.production_from,
        "production_to": version.production_to,
        "body_code": version.body_code,
        "gearbox_code": version.gearbox_code,
        "drive_code": version.drive_code,
        "fuel_code": version.fuel_code,
        "gears": version.gears,
        "displacement_ccm": version.displacement_ccm,
        "cylinders": version.cylinders,
        "kw": version.kw,
        "ps": version.ps,
        "total_kw": version.total_kw,
        "total_ps": version.total_ps,
        "doors": version.doors,
        "seats": version.seats,
        "weight_empty_kg": version.weight_empty_kg,
        "weight_total_kg": version.weight_total_kg,
        "type_approval_numbers": list(version.type_approval_numbers),
        "catalogue_prices": [{"year": p.year, "price": p.price} for p in version.catalogue_prices],
    }


def model_groups(db: Session, *, snapshot_id: uuid.UUID, in_production: bool) -> list[CatalogueModelGroupData]:
    """The model groups of a stored tree — one per provider model-group key,
    named as the provider's own list names them («Prüfling (2021-)»), the
    production years the model's. `in_production` (the `build` mode, PRD
    `NurNeue`) keeps the models still produced. A model the provider gave no
    key is left out here: a browse page is scoped by the key until it reads
    the tree too (KAN-892 PR-3)."""

    rows = db.execute(
        select(
            CatalogueTreeVersion.model_group_key,
            CatalogueTreeVersion.model,
            CatalogueTreeVersion.model_search,
            CatalogueTreeVersion.model_production_year_from,
            CatalogueTreeVersion.model_production_year_to,
        )
        .where(CatalogueTreeVersion.snapshot_id == snapshot_id, CatalogueTreeVersion.model_group_key.is_not(None))
        .order_by(CatalogueTreeVersion.model_group_key, TextSortKey(CatalogueTreeVersion.model))
    ).all()
    groups: dict[str, CatalogueModelGroupData] = {}
    for key, model, model_search, year_from, year_to in rows:
        if key in groups or (in_production and year_to is not None):
            continue
        years = f" ({year_from}-{year_to or ''})" if year_from is not None else ""
        groups[key] = CatalogueModelGroupData(
            model_group_key=key, description=f"{model}{years}", model_search=model_search,
            production_year_from=year_from, production_year_to=year_to,
        )
    return list(groups.values())


# -- the brand list ----------------------------------------------------------------------


def ensure_brand_list(
    db: Session,
    *,
    connection: ConnectionRef,
    provider_code: str,
    actor_id: uuid.UUID | None,
    vehicle_kind_code: str,
) -> BrandListOutcome:
    """The stored brand list of one vehicle type, fetched first when it is
    absent or older than `FRESH_FOR` — at most one provider request. **An
    empty answer is never stored**, like an empty tree: stored as fresh it
    would empty the dropdown of every Betrieb for 30 days (an answer whose
    items could not be read looks the same); it is a failed attempt, the old
    list keeps serving and the next open asks again."""

    def find() -> CatalogueBrandList | None:
        return db.scalar(
            select(CatalogueBrandList)
            .where(
                CatalogueBrandList.provider_code == provider_code,
                CatalogueBrandList.vehicle_kind_code == vehicle_kind_code,
            )
            .execution_options(populate_existing=True)
        )

    def create() -> CatalogueBrandList:
        row = CatalogueBrandList(provider_code=provider_code, vehicle_kind_code=vehicle_kind_code, items=[])
        db.add(row)
        db.flush()
        return row

    def store(row: CatalogueBrandList, brands: list[CatalogueBrandData], _duration_ms: int) -> bool:
        if not brands:
            return False
        row.items = [{"name": b.name, "brandNr": b.brand_nr, "models": list(b.models)} for b in brands]
        return True

    ensured = _ensure(
        db,
        key=_lock_key("catalogue_brand_list", provider_code, vehicle_kind_code),
        find=find,
        create=create,
        connection=connection,
        actor_id=actor_id,
        purpose=BRANDS_PURPOSE,
        fetch=lambda adapter: adapter.list_catalogue_brands(vehicle_kind_code=vehicle_kind_code),
        store=store,
        empty_failure=EMPTY_BRAND_LIST,
    )
    if not ensured.has_data:
        return BrandListOutcome(state=ensured.state, items=[], refused=ensured.refused)
    row = find()
    db.commit()
    return BrandListOutcome(state=ensured.state, items=_brands(row.items if row is not None else []))


def _brands(items: list[dict[str, object]]) -> list[CatalogueBrandData]:
    brands: list[CatalogueBrandData] = []
    for item in items:
        name = item.get("name")
        if not isinstance(name, str) or not name:
            continue
        number = item.get("brandNr")
        models = item.get("models")
        brands.append(
            CatalogueBrandData(
                name=name,
                brand_nr=number if isinstance(number, str) else None,
                models=[m for m in models if isinstance(m, str)] if isinstance(models, list) else [],
            )
        )
    return brands
