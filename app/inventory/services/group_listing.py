"""ADR-055 group-readable stock listing (WP-7 PR-7).

KAN-121 (rule 2): which Betriebe belong to the group, and their labels, is
platform's answer (`platform.public.list_group_read_dealerships`, plain
data, None while the group's read is off or the group is unknown); this
module — the one ruled caller, `test_group_read_dealerships_callers.py` —
selects only its
own StockItem rows by those ids and never joins or filters on a platform
table. The two checks below — the caller's own group, the group's read
enabled, 404 never 403 — are unchanged.

Stock's tenant scope is the DEALERSHIP, not the group (unlike Contact,
which is natively group-scoped per ADR-014) — so this is a genuine
cross-tenant read, gated the same way app.core.tenancy.
get_group_read_or_404 gates a single-row one: caller's own group only,
behind DealerGroup.group_read_enabled, 404 (never 403) on either check
failing. There is no single "row" to fetch here (this is a roster, not
one entity), so this hand-rolls the same two checks rather than calling
that function directly — see tests/architecture/test_no_ambient_group_read.py,
which polices a literal filter-predicate pattern specifically scoped to
Contact's own native group field; this module's own filter is on
Dealership.dealer_group_id, a structurally different column for a
context that was never group-scoped to begin with.
"""

import uuid
from collections.abc import Callable, Collection

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.orm import Session

from app.core.auth import Principal
from app.core.config import get_settings
from app.core.errors import NotFoundError
from app.core.pagination import SortPageParams, count_capped, paginate_query_sorted
from app.core.sorting import build_page_for_sort
from app.core.text_collation import sort_by_text
from app.inventory.models.stock_item import StockItem
from app.platform.public import DealershipRef, list_group_read_dealerships
from app.vehicle.public import search_targets


def _group_roster(
    db: Session,
    *,
    principal_group_id: uuid.UUID,
    requested_group_id: uuid.UUID,
    is_authorized: Callable[[], bool],
) -> dict[uuid.UUID, DealershipRef]:
    """The group's Betriebe by id, or 404 (never 403) for a caller whose role
    does not grant the read, a group that is not the caller's own, a group
    that does not exist or whose read is off."""

    if not is_authorized() or principal_group_id != requested_group_id:
        raise NotFoundError(f"Dealer group {requested_group_id} was not found.")
    # None for a group that does not exist or whose read is off — the same 404.
    refs = list_group_read_dealerships(db, group_id=requested_group_id)
    if refs is None:
        raise NotFoundError(f"Dealer group {requested_group_id} was not found.")
    return {ref.id: ref for ref in refs}


def list_group_stock_dealerships(
    db: Session,
    *,
    principal_group_id: uuid.UUID,
    requested_group_id: uuid.UUID,
    is_authorized: Callable[[], bool],
) -> list[DealershipRef]:
    """KAN-565: the Betriebe the group stock listing can be filtered by —
    exactly the roster `list_group_stock_items` reads, behind the same
    gate, ordered by label for the filter's options."""

    roster = _group_roster(
        db, principal_group_id=principal_group_id, requested_group_id=requested_group_id, is_authorized=is_authorized
    )
    # By label under the collation (KAN-769), equal labels by id: `sort_by_text` keeps the given order.
    return sort_by_text(db, sorted(roster.values(), key=lambda ref: str(ref.id)), key=lambda ref: ref.label)


def list_group_stock_items(
    db: Session,
    *,
    principal_group_id: uuid.UUID,
    requested_group_id: uuid.UUID,
    actor_id: uuid.UUID,
    tenant_id: uuid.UUID,
    is_authorized: Callable[[], bool],
    q: str | None,
    params: SortPageParams,
    dealership_ids: Collection[uuid.UUID] | None = None,
    dealership_ids_not: Collection[uuid.UUID] | None = None,
) -> tuple[list[tuple[StockItem, DealershipRef]], str | None, int, bool]:
    """Returns one page of (item, dealership) pairs so the caller can build
    dealershipLabel without a second round trip, plus the next cursor and
    the capped total — sorted, searched and paged server-side exactly like
    the tenant grid's list_stock_items (KAN-152: UI/UX Core Principles,
    "every column sortable server-side, cursor-based lazy loading").
    404s — never 403s — on: a group_id the caller doesn't belong to, a
    group with group_read_enabled still off, or a caller whose role
    doesn't grant this read at all (is_authorized, supplied by the API
    layer, same shape as get_group_read_or_404's own parameter).

    KAN-565 (ADR-055 «the dealership as a filter»): `dealership_ids` keeps
    only those Betriebe, `dealership_ids_not` drops them. Both only ever
    narrow the group's own roster — an id that is not a Betrieb of the
    caller's group (while its read is on) matches nothing, so it yields an
    empty page, never a 403 or 404 that would say whether it exists.
    """

    dealerships = _group_roster(
        db, principal_group_id=principal_group_id, requested_group_id=requested_group_id, is_authorized=is_authorized
    )
    selected = set(dealerships)
    if dealership_ids:
        selected &= set(dealership_ids)
    if dealership_ids_not:
        selected -= set(dealership_ids_not)

    stmt = select(StockItem).where(StockItem.tenant_id.in_(sorted(selected)), StockItem.left_stock_at.is_(None))
    if q:
        # `icontains(autoescape=True)` as the own view: a typed % or _ is a character, not a wildcard.
        matches: list[ColumnElement[bool]] = [
            StockItem.stock_number.icontains(q, autoescape=True),
            StockItem.vin.icontains(q, autoescape=True),
            StockItem.vehicle_label.icontains(q, autoescape=True),
        ]
        # KAN-941 (option A, recorded on Anto's «for all your recommendation», 2026-12-03): a Stammnummer or a current Kontrollschild finds a
        # car by its vehicle-mdm record (vehicle identity is global), in every Betrieb of the
        # group; asked only after the roster check, so a refused group reads no plate. A pipeline
        # car is found through its configuration only in the caller's own Betrieb: Vehicle names
        # the caller's configurations alone, a sister's stay private (no group read of them).
        # A plate that names a car is an audited, counted plate read (ADR-085).
        targets = search_targets(db, q, actor_id=actor_id, tenant_id=tenant_id, group_id=principal_group_id)
        if targets.vehicle_ids:
            matches.append(StockItem.vehicle_id.in_(targets.vehicle_ids))
        if targets.configuration_ids:
            matches.append(
                (StockItem.tenant_id == tenant_id) & StockItem.configuration_id.in_(targets.configuration_ids)
            )
        stmt = stmt.where(or_(*matches))

    total, total_is_estimate = count_capped(db, stmt, threshold=get_settings().count_exact_threshold)
    rows = list(db.scalars(paginate_query_sorted(stmt, model=StockItem, params=params)).all())
    items, next_cursor = build_page_for_sort(rows, params)

    # The label is attached in Python from platform's answer above, never
    # joined into the paged statement (rule 2; build_page_for_sort also reads
    # the cursor's sort values off a StockItem, not a row tuple).
    return [(item, dealerships[item.tenant_id]) for item in items], next_cursor, total, total_is_estimate


def get_stock_items_for_vehicles(
    db: Session, *, principal: Principal, vehicle_ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict]:
    """KAN-49 / FR-19 amendment — "is this vehicle sitting in the group's
    own stock, and what's its stock item" for a batch of vehicles at once
    (the contact 360's Vehicles tab, one lookup for the whole page).
    Same cross-tenant shape as list_group_stock_items above (Stock is
    dealership-scoped, not group-scoped — this module exists specifically
    for that group-wide read, see the module docstring; since KAN-121 the
    group's Betriebe come from platform.public.list_group_read_dealerships),
    so it lives here rather than in stock_item.py.

    A plain dict per match, never an ORM row — matching
    get_stock_item_pricing's own "plain dict, not an ORM row" posture so
    the caller cannot hold or mutate an inventory object across the
    context boundary.

    No is_authorized parameter, unlike list_group_stock_items: that gate
    is for the bulk group-stock-browsing FEATURE (a role check on top of
    group_read_enabled); this is a passive "is this specific, already-
    known vehicle already in stock" fact on someone else's own screen, so
    only group_read_enabled applies. Returns {} rather than raising when
    the flag is off — the stock-item link is a nicety, not something a
    missing group setting should break the tab over.

    Keyed by vehicle_id; a car can leave and re-enter stock over its life,
    so `left_stock_at IS NULL` (currently in stock) is required — a link
    to a car that has already left is not "currently in the group's own
    stock" — and the newest match wins if more than one somehow qualifies.

    KAN-538 (rule 7): the group is the caller's token's, never an id it
    passes — this function authorises its own group read, as
    list_group_stock_items does, so no caller can ask about another
    group's stock (tests/inventory/test_inventory_group_stock_for_vehicles.py).
    """

    if not vehicle_ids:
        return {}

    refs = list_group_read_dealerships(db, group_id=principal.group_id)
    if not refs:
        return {}
    dealership_ids = [ref.id for ref in refs]

    rows = list(
        db.scalars(
            select(StockItem)
            .where(
                StockItem.vehicle_id.in_(vehicle_ids),
                StockItem.tenant_id.in_(dealership_ids),
                StockItem.left_stock_at.is_(None),
            )
            .order_by(StockItem.updated_at.desc())
        ).all()
    )
    by_vehicle: dict[uuid.UUID, dict] = {}
    for item in rows:
        # vehicle_id is nullable on the column (pre-VIN pipeline items,
        # ADR-045) but the .in_(vehicle_ids) filter above already excludes
        # every None row.
        assert item.vehicle_id is not None
        # first seen = newest, due to order_by above
        by_vehicle.setdefault(item.vehicle_id, {"id": item.id, "stockNumber": item.stock_number})
    return by_vehicle
