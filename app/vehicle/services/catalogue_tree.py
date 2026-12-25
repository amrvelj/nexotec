"""The catalogue tree cache (KAN-892; ADR-112 and ADR-023 as amended
2026-12-01) — auto-i-dat's brand-level catalogue data, fetched because a user
opened a browse or identified a car (KAN-1289), stored once for every Betrieb, refreshed when older than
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
`unavailable`. **A failed re-fetch keeps serving the old data as `ok`** — for
`RETRY_AFTER_FAILURE` without asking again (KAN-892 PR-3) — the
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
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Final, TypeVar

from sqlalchemy import ColumnElement, and_, delete, false, func, insert, or_, select, text
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.sorting import SortField
from app.core.text_collation import TextSortKey
from app.core.uuid7 import uuid7
from app.integration.public import (
    CatalogueBrandData,
    CatalogueTreeData,
    CatalogueTreeVersionData,
    ConnectionRef,
    ProviderAdapter,
    ProviderGatewayError,
    ProviderNotEntitledError,
    VariantMasterData,
    call_capability,
    refused_since,
)
from app.vehicle.models.catalogue_tree import CatalogueBrandList, CatalogueTreeSnapshot, CatalogueTreeVersion
from app.vehicle.schemas.catalogue import CatalogueBrowseState

logger = logging.getLogger("app.vehicle.catalogue_tree")

# How long a stored tree or brand list serves without asking the provider again.
FRESH_FOR: Final = dt.timedelta(days=30)
# KAN-917: the request shape a tree fetched now answers
# (`CatalogueTreeSnapshot.tree_shape`). A stored tree of an older shape is
# stale whatever its age: fetched again on its brand's next open, still served
# while that fetch fails or backs off. 1 = brand, type and language; 2 = with
# the provider's model generations (ADR-112 guard 5 as amended). Raised only
# with a change to what `fetch_catalogue_tree` asks for.
TREE_SHAPE: Final = 2
# How long one request's claim to fetch stands: the identAPI's own timeout is
# 10 s per attempt with one retry, plus a token; a claim older than this is a
# request that died, and the next one fetches.
LEASE: Final = dt.timedelta(seconds=60)
# How long a request with nothing stored waits for another one's fetch, and
# how often it looks. Never a provider request: only the row is re-read.
WAIT_FOR_OTHER: Final = 25.0
# KAN-892 PR-3: after a failed re-fetch, stored data serves for this long
# without asking again — while the provider is down, an open would otherwise
# wait through its timeout and retry only to be served the same old data. Not
# after a 403 (another Betrieb's licence is its own), never with nothing
# stored (asking is then the only way to get anything; the breaker bounds it).
RETRY_AFTER_FAILURE: Final = dt.timedelta(minutes=15)
POLL_EVERY: Final = 0.5
# KAN-1289: identification asks for a brand's missing tree, and runs far more often than a browse.
# After the tree's last fetch failed it waits `RETRY_AFTER_FAILURE`; after its own connection's
# request was refused (403), a day (`identification_may_ask`): a Betrieb whose request auto-i-dat
# declines costs one counted request a day per brand, not one per identification. The browse keeps its own rule (`_backing_off`).
IDENTIFICATION_RETRY_AFTER_REFUSAL: Final = dt.timedelta(days=1)
# The refused attempt's call-log row is written just before `_record_failure` stamps the snapshot
# row; a 403 of this connection this close to the stamp is that brand's refusal.
_REFUSAL_RECORDED_WITHIN: Final = dt.timedelta(minutes=1)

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


def _backing_off(row: _FetchStateRow, now: dt.datetime) -> bool:
    """Stored data, and a failure younger than `RETRY_AFTER_FAILURE` that
    ended the last claim — not a 403."""

    failed = row.last_failed_at
    return (
        row.fetched_at is not None
        and failed is not None
        and now - failed < RETRY_AFTER_FAILURE
        and (row.last_attempt_at is None or failed >= row.last_attempt_at)
        and row.last_failure != ProviderNotEntitledError.__name__
    )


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
    current: Callable[[_Row], bool] = lambda _row: True,
) -> _Ensured:
    """Claim, fetch, store (the module docstring). `find` reads the row fresh
    from the database; `store` writes the fetched data on the row inside the
    store transaction and answers whether it now holds data (`False`: an
    empty answer, recorded as the failed attempt `empty_failure`, the stored
    data untouched). `current` answers whether stored data answers today's
    request (the tree's `TREE_SHAPE`): data that does not is fetched again
    however young — and, like old data, still serves while that fetch fails.

    The claim commits the session: the caller has written nothing it would
    not commit (the browse reads only; identification asks before it stores,
    `identification_common.ensure_generation_tree`). **Every claim ends** — stored, or
    recorded as failed — whatever goes wrong after it: a provider failure, an
    answer that is not the shape expected, a store that the database refuses
    (a value wider than its column). A failure that is no provider failure is
    logged with its traceback and ends like one: the old data serves, else
    `unavailable` — never a 500 that leaves the claim open for other opens to
    wait on."""

    row = find()
    now = utcnow()
    if row is not None and ((_fresh(row, now) and current(row)) or _backing_off(row, now)):
        return _Ensured(CatalogueBrowseState.OK, row.id, True)

    # 1. claim
    _lock(db, key)
    row = find() or create()
    now = utcnow()
    if (_fresh(row, now) and current(row)) or _backing_off(row, now):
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
    except Exception as exc:  # noqa: BLE001 - a refused store must still end the claim
        db.rollback()
        # The class name only: a database error's text carries the refused
        # statement's parameters — provider catalogue rows, never for a log.
        logger.error("catalogue %s store failed: %s", purpose, type(exc).__name__)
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


def identification_may_ask(
    db: Session, *, connection: ConnectionRef, provider_code: str, vehicle_kind_code: str, brand: str
) -> bool:
    """Whether an identification may ask for this brand's tree now (KAN-1289), read from the brand's
    shared snapshot row:

    - its last fetch failed (no 403) less than `RETRY_AFTER_FAILURE` ago: not yet — a provider
      failure is the provider's, for every Betrieb;
    - its last fetch was refused (403) less than `IDENTIFICATION_RETRY_AFTER_REFUSAL` ago: not yet
      only when that refusal was this connection's own (its call log holds a 403 tree request from
      the minute before the row recorded it, `refused_since`) — one Betrieb's refusal never stops
      another's fetch, and one brand's refusal never another brand's;
    - else yes. A fresh tree asks nothing anyway (`ensure_tree`)."""

    row = db.scalar(
        select(CatalogueTreeSnapshot).where(
            CatalogueTreeSnapshot.provider_code == provider_code,
            CatalogueTreeSnapshot.vehicle_kind_code == vehicle_kind_code,
            CatalogueTreeSnapshot.brand_key == brand_key(brand),
        )
    )
    if row is None or row.last_failure is None or row.last_failed_at is None:
        return True
    now = utcnow()
    if row.last_failure != ProviderNotEntitledError.__name__:
        return now - row.last_failed_at >= RETRY_AFTER_FAILURE
    if now - row.last_failed_at >= IDENTIFICATION_RETRY_AFTER_REFUSAL:
        return True
    own = refused_since(
        db, connection=connection, purpose=TREE_PURPOSE,
        since=row.last_failed_at - _REFUSAL_RECORDED_WITHIN, until=row.last_failed_at,
    )
    return not own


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
    is absent, older than `FRESH_FOR` or of an older request shape
    (`TREE_SHAPE`) — at most one provider request. The caller has checked the brand (`catalogue_browse._check_scope`;
    identification passes the provider's own spelling) and the Betrieb's licence option (`ident_basis`) before."""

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
        row.tree_shape = TREE_SHAPE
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
        current=lambda row: row.tree_shape >= TREE_SHAPE,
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
        "latest_list_price": _latest([{"year": p.year, "price": p.price} for p in version.catalogue_prices]),
    }


# A model the provider sent without a model-group key is grouped by its name
# under a key of ours (KAN-917): a tree whose models carry none would
# otherwise give the browse no model group at all. The prefix keeps it apart from the
# provider's keys (digits); the key never leaves the browse — master data
# keeps the provider's key, NULL here (`to_master`).
DERIVED_KEY_PREFIX: Final = "m-"


def derived_model_group_key(model: str, year_from: int | None) -> str:
    """Our key for the model group of a model the provider gave no key —
    its name and the model's own first production year: two generations
    sold under one name stay two groups when the provider sends that year;
    without it every version under the name is one group (its years the
    versions' span). Stable across fetches, within `catalogue_browse`'s key
    shape."""

    identity = f"{model}\x1f{year_from if year_from is not None else ''}"
    return DERIVED_KEY_PREFIX + hashlib.blake2s(identity.encode(), digest_size=10).hexdigest()


def _year(yyyymm: int | None) -> int | None:
    return yyyymm // 100 if yyyymm else None


@dataclass
class _Group:
    key: str
    model: str
    model_search: str | None
    year_from: int | None
    year_to: int | None
    versions_from: int | None = None
    versions_to: int | None = None
    versions_open: bool = False


@dataclass(frozen=True)
class TreeModelGroup:
    """One model group of a stored tree: a model in one generation
    (`model_group_key`), its `description` the provider's list's name with
    the years («Prüfling (2021-)»), `model` the model's name without them —
    what the browse lists once, with its generations under it (KAN-981)."""

    model_group_key: str
    model: str
    description: str
    model_search: str | None
    production_year_from: int | None
    production_year_to: int | None


def model_groups(db: Session, *, snapshot_id: uuid.UUID, in_production: bool) -> list[TreeModelGroup]:
    """The model groups of a stored tree — one per provider model-group key,
    named as the provider's own list names them («Prüfling (2021-)»).
    `in_production` (the `build` mode, PRD `NurNeue`) keeps the groups still
    produced. A model the provider gave no key is one group per name and
    first production year (`derived_model_group_key`, KAN-917). The production years are the
    model's where the provider sent them, else its versions': the first
    start, and the last end — none while any version is still produced."""

    rows = db.execute(
        select(
            CatalogueTreeVersion.model_group_key,
            CatalogueTreeVersion.model,
            CatalogueTreeVersion.model_search,
            CatalogueTreeVersion.model_production_year_from,
            CatalogueTreeVersion.model_production_year_to,
            CatalogueTreeVersion.production_from,
            CatalogueTreeVersion.production_to,
        )
        .where(CatalogueTreeVersion.snapshot_id == snapshot_id)
        .order_by(CatalogueTreeVersion.model_group_key, TextSortKey(CatalogueTreeVersion.model))
    ).all()
    groups: dict[str, _Group] = {}
    for key, model, model_search, year_from, year_to, production_from, production_to in rows:
        group_key = key or derived_model_group_key(model, year_from)
        group = groups.get(group_key)
        if group is None:
            group = groups[group_key] = _Group(group_key, model, model_search, year_from, year_to)
        start, end = _year(production_from), _year(production_to)
        if start is not None:
            group.versions_from = start if group.versions_from is None else min(group.versions_from, start)
        if production_to is None:
            group.versions_open = True
        elif end is not None:
            group.versions_to = end if group.versions_to is None else max(group.versions_to, end)
    result: list[TreeModelGroup] = []
    for group in groups.values():
        if group.year_from is not None:
            year_from, year_to = group.year_from, group.year_to
        else:
            year_from, year_to = group.versions_from, None if group.versions_open else group.versions_to
        if in_production and (year_to is not None or group.year_to is not None):
            # The generation's own end closes it, whatever its versions say (KAN-989).
            continue
        years = f" ({year_from}-{year_to or ''})" if year_from is not None else ""
        result.append(
            TreeModelGroup(
                model_group_key=group.key, model=group.model, description=f"{group.model}{years}",
                model_search=group.model_search, production_year_from=year_from, production_year_to=year_to,
            )
        )
    return result


# -- reading a stored tree (KAN-892 PR-3) ---------------------------------------------------

# Our page size, a constant: the tree is stored, so a page is ours to cut.
PAGE_SIZE: Final = 25

# The coded columns a browse facets on — raw codes as delivered (a filter or sort on any column
# goes through the grid's registry, `catalogue_grid`, KAN-461 PR-4d).
CODED_COLUMNS: Final = {
    "fuel_code": CatalogueTreeVersion.fuel_code,
    "body_code": CatalogueTreeVersion.body_code,
    "drive_code": CatalogueTreeVersion.drive_code,
    "gearbox_code": CatalogueTreeVersion.gearbox_code,
}


@dataclass(frozen=True)
class TreeQuery:
    """A variants query over one stored tree, in its own columns: `text` is words, each of which must
    match the model or the version name, in either (KAN-917);
    `in_production` keeps the versions without a
    production end, their generation's included (`build`, PRD `NurNeue`,
    KAN-917, KAN-989); `order` (the grid's sort, KAN-461 PR-4d) comes
    before the default order (model, version, FzKey).
    `model` is a model's exact name, every generation of it (the
    drill-down's «Alle», KAN-981); `year_min` / `year_max` keep a version
    produced in any year of the range, inclusive (`_produced_in`)."""

    model_group_key: str | None = None
    model: str | None = None
    year_min: int | None = None
    year_max: int | None = None
    in_production: bool = False
    text: str | None = None
    # KAN-461 PR-4d: the grid's column filters and sort, over the registry
    # (`catalogue_grid`, the list-query layer) — clauses ANDed with the above,
    # the sort before the default order.
    clauses: list[ColumnElement[bool]] = field(default_factory=list)
    order: list[SortField] = field(default_factory=list)


def _produced_in(year_min: int | None, year_max: int | None) -> list[ColumnElement[bool]]:
    """KAN-981's year filter, over the production range: a version is kept
    when it was produced in some year from `year_min` to `year_max`. Its
    start is its own (YYYYMM), else its model's first year; its end, the
    same way, is its own, else its model's last year (the generation's years,
    as `model_groups` reads them); no end at all means still produced. A
    version with no start at all is dropped once a year
    is asked, as a version without `kw` is by a power bound: a filter keeps
    what is known to match."""

    conditions: list[ColumnElement[bool]] = []
    start = func.coalesce(
        CatalogueTreeVersion.production_from, CatalogueTreeVersion.model_production_year_from * 100 + 1
    )
    if year_min is not None and year_max is not None and year_min > year_max:
        return [false()]  # an empty range keeps nothing, as `kw` bounds the wrong way round do
    if year_min is not None or year_max is not None:
        conditions.append(start.is_not(None))
    if year_max is not None:
        conditions.append(start <= year_max * 100 + 12)
    if year_min is not None:
        end = func.coalesce(
            CatalogueTreeVersion.production_to, CatalogueTreeVersion.model_production_year_to * 100 + 12
        )
        conditions.append(or_(end.is_(None), end >= year_min * 100 + 1))
    return conditions


def _still_produced() -> ColumnElement[bool]:
    """«Neuwagen» (`in_production`): a version still produced has no end of
    its own and its generation none either — a version with no end of its
    own ends with its generation (Anto, 2026-12-05, KAN-989), as
    `model_groups` drops the generation's chip and `_produced_in` reads the
    generation's last year for the year filter."""

    return and_(
        CatalogueTreeVersion.production_to.is_(None), CatalogueTreeVersion.model_production_year_to.is_(None)
    )


def _scoped(db: Session, snapshot_id: uuid.UUID, query: TreeQuery) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = [CatalogueTreeVersion.snapshot_id == snapshot_id]
    if query.model_group_key is not None and query.model_group_key.startswith(DERIVED_KEY_PREFIX):
        # Our key for a model without the provider's (KAN-917): its versions are
        # the keyless rows of the model whose name and first year give that
        # key — none when no stored model does.
        keyless = db.execute(
            select(CatalogueTreeVersion.model, CatalogueTreeVersion.model_production_year_from)
            .where(CatalogueTreeVersion.snapshot_id == snapshot_id, CatalogueTreeVersion.model_group_key.is_(None))
            .distinct()
        ).all()
        year_from = CatalogueTreeVersion.model_production_year_from
        matching = [
            and_(CatalogueTreeVersion.model == model, year_from.is_(None) if year is None else year_from == year)
            for model, year in keyless
            if derived_model_group_key(model, year) == query.model_group_key
        ]
        conditions.append(CatalogueTreeVersion.model_group_key.is_(None))
        conditions.append(or_(*matching) if matching else false())
    elif query.model_group_key is not None:
        conditions.append(CatalogueTreeVersion.model_group_key == query.model_group_key)
    if query.model is not None:
        conditions.append(CatalogueTreeVersion.model == query.model)
    conditions.extend(_produced_in(query.year_min, query.year_max))
    conditions.extend(query.clauses)
    if query.in_production:
        conditions.append(_still_produced())
    for word in (query.text or "").split():
        pattern = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        conditions.append(
            or_(
                CatalogueTreeVersion.model.ilike(pattern, escape="\\"),
                CatalogueTreeVersion.version.ilike(pattern, escape="\\"),
            )
        )
    return conditions


def variant_page(
    db: Session, *, snapshot_id: uuid.UUID, query: TreeQuery, page: int
) -> tuple[list[CatalogueTreeVersion], int]:
    """One page (`PAGE_SIZE`) of a stored tree's versions and the count of
    all that match — a read of our own tables, no provider request."""

    conditions = _scoped(db, snapshot_id, query)
    total = db.scalar(select(func.count()).select_from(CatalogueTreeVersion).where(*conditions)) or 0
    ordering = [
        (item.column.desc() if item.direction == "desc" else item.column.asc()).nulls_last() for item in query.order
    ]
    rows = db.scalars(
        select(CatalogueTreeVersion)
        .where(*conditions)
        .order_by(
            *ordering,
            TextSortKey(CatalogueTreeVersion.model),
            TextSortKey(CatalogueTreeVersion.version),
            CatalogueTreeVersion.fz_key,
            CatalogueTreeVersion.id,
        )
        .offset((page - 1) * PAGE_SIZE)
        .limit(PAGE_SIZE)
    ).all()
    return list(rows), int(total)


def facet_codes(
    db: Session, *, snapshot_id: uuid.UUID, model_group_key: str | None, column: str, in_production: bool = False,
    model: str | None = None,
) -> list[str]:
    """The raw codes a stored tree holds for one coded column in the scope —
    the facet values before the code map resolves them."""

    target = CODED_COLUMNS[column]
    conditions = _scoped(
        db, snapshot_id, TreeQuery(model_group_key=model_group_key, model=model, in_production=in_production)
    )
    codes = db.scalars(select(target).where(*conditions, target.is_not(None)).distinct().order_by(target)).all()
    return [code for code in codes if code is not None]


def brand_for_model_group(
    db: Session, *, provider_code: str, vehicle_kind_code: str, model_group_key: str
) -> str | None:
    """The brand whose stored tree holds a model-group key — for a query
    scoped by the key alone (the tree is kept per brand). A key of ours
    (`derived_model_group_key`) is no stored value: it is found with its brand
    only, which the browse always sends with it."""

    return db.scalar(
        select(CatalogueTreeSnapshot.brand)
        .join(CatalogueTreeVersion, CatalogueTreeVersion.snapshot_id == CatalogueTreeSnapshot.id)
        .where(
            CatalogueTreeSnapshot.provider_code == provider_code,
            CatalogueTreeSnapshot.vehicle_kind_code == vehicle_kind_code,
            CatalogueTreeVersion.model_group_key == model_group_key,
        )
        .order_by(CatalogueTreeSnapshot.fetched_at.desc().nulls_last())
        .limit(1)
    )


def snapshot_brand(db: Session, *, snapshot_id: uuid.UUID) -> str:
    return db.scalar(select(CatalogueTreeSnapshot.brand).where(CatalogueTreeSnapshot.id == snapshot_id)) or ""


def latest_price(row: CatalogueTreeVersion) -> tuple[Decimal, int] | None:
    """The latest model year's list price the tree carries for a version, as
    (amount, year) — **shown, never stored** (Anto, 2026-12-01): the tree has
    no net/gross flag, and a stored year is never rewritten; the price with
    its flag is stored when the car is opened (ADR-123)."""

    latest = _latest_entry(row.catalogue_prices or [])
    return (Decimal(latest[1]), latest[0]) if latest else None


def _latest_entry(history: list) -> tuple[int, int] | None:
    """(year, price) of the latest model year's positive whole price in a price history, the
    highest price of that year first — `latest_price`'s rules, which `latest_list_price` keeps
    on the row (KAN-461 PR-4d) and the column's migration backfilled the same way."""

    prices = [
        (p["year"], p["price"])
        for p in history
        if isinstance(p, dict) and type(p.get("year")) is int and type(p.get("price")) is int
        # The bounds the backfill's patterns read (9 and 15 digits, 5b8e2d4a7c91): one rule for both.
        and 0 <= p["year"] < 10**9 and 0 < p["price"] < 10**15
    ]
    return max(prices) if prices else None


def _latest(history: list) -> int | None:
    latest = _latest_entry(history)
    return latest[1] if latest else None


def end_year(row: CatalogueTreeVersion) -> int | None:
    """The year a tree row's version ends: its own end, else its generation's (KAN-989); None
    while it is still produced («Laufend»). The catalogue grid shows, filters and sorts by it
    (KAN-1257), and the stored master's `model_year_to` holds it (KAN-1283; Anto, 2026-12-21,
    option 1): `to_master` for a browsed row, `stored_end_year` for an identified one."""

    if row.production_to:
        return row.production_to // 100
    return row.model_production_year_to or None


def stored_end_year(db: Session, *, provider_code: str, master: VariantMasterData) -> int | None:
    """The end year (`end_year`) a stored brand tree holds for a master's FzKey (KAN-1283), found
    by provider, vehicle type and FzKey — the provider's own key, never the brand's spelling.
    Identification's answer names the version's own end only, never its generation's: a version
    whose generation ended reads its year here. One query over the stored trees, never a provider
    request; None when no stored tree holds the key or the version is still produced."""

    row = db.execute(
        select(CatalogueTreeVersion.production_to, CatalogueTreeVersion.model_production_year_to)
        .join(CatalogueTreeSnapshot, CatalogueTreeSnapshot.id == CatalogueTreeVersion.snapshot_id)
        .where(
            CatalogueTreeSnapshot.provider_code == provider_code,
            CatalogueTreeSnapshot.vehicle_kind_code == master.vehicle_kind_code,
            CatalogueTreeVersion.fz_key == master.fz_key,
        )
        .order_by(CatalogueTreeSnapshot.fetched_at.desc().nulls_last())
        .limit(1)
    ).first()
    if row is None:
        return None
    production_to, generation_to = row
    return production_to // 100 if production_to else (generation_to or None)


def to_master(row: CatalogueTreeVersion, *, brand: str, vehicle_kind_code: str) -> VariantMasterData:
    """A tree row as the master data `store_seen_variants` keeps (fill-NULL):
    what the tree carries, nothing it does not — no trim, CO₂ or euro norm,
    and **no price** (`latest_price` is shown, not stored). The licensed
    details and the full master record load on open, unchanged (ADR-123).
    `vehicle_kind_code` is the asked raw code the code map keys on."""

    year_from = row.production_from // 100 if row.production_from else row.model_production_year_from
    year_to = end_year(row)
    return VariantMasterData(
        fz_key=row.fz_key,
        brand_code=row.brand_nr or "",
        brand_display_name=brand,
        model_group_name=row.model,
        variant_name=row.version,
        model_year_from=year_from or None,
        model_year_to=year_to,
        vehicle_kind_code=vehicle_kind_code,
        fuel_type_code=row.fuel_code,
        body_style_code=row.body_code,
        drivetrain_code=row.drive_code,
        transmission_code=row.gearbox_code,
        base_price=None,
        type_approval_numbers=list(row.type_approval_numbers or []),
        displacement_ccm=row.displacement_ccm,
        cylinders=row.cylinders,
        gears=row.gears,
        ps=row.ps,
        kw=row.kw,
        total_ps=row.total_ps,
        total_kw=row.total_kw,
        doors=row.doors,
        seats=row.seats,
        weight_empty_kg=row.weight_empty_kg,
        weight_total_kg=row.weight_total_kg,
        production_from=row.production_from,
        production_to=row.production_to,
        model_group_key=row.model_group_key,
    )


# -- the brand list ----------------------------------------------------------------------


def _brand_list_row(db: Session, *, provider_code: str, vehicle_kind_code: str) -> CatalogueBrandList | None:
    return db.scalar(
        select(CatalogueBrandList)
        .where(
            CatalogueBrandList.provider_code == provider_code,
            CatalogueBrandList.vehicle_kind_code == vehicle_kind_code,
        )
        .execution_options(populate_existing=True)
    )


def stored_brand_list(db: Session, *, provider_code: str, vehicle_kind_code: str) -> BrandListOutcome:
    """The brand list as some Betrieb's browse stored it, however old — **never a provider request**
    (KAN-948: a form field that proposes brands is no reason to send a counted one). Nothing stored
    yet, or only a failed fetch: `unavailable`."""

    row = _brand_list_row(db, provider_code=provider_code, vehicle_kind_code=vehicle_kind_code)
    if row is None or row.fetched_at is None:
        return BrandListOutcome(state=CatalogueBrowseState.UNAVAILABLE, items=[])
    return BrandListOutcome(state=CatalogueBrowseState.OK, items=_brands(row.items))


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
        return _brand_list_row(db, provider_code=provider_code, vehicle_kind_code=vehicle_kind_code)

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
