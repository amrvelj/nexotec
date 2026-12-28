"""The nightly orphan-reservation sweep (KAN-122; KAN-173; KAN-1587): Stock
frees a car whose reservation no longer has an open contract behind it.

A contract holds its car from the day it is created until somebody cancels
it, signed or not (Anto, 2026-12-24: «Ab Erstellen des Vertrags»; ADR-420).
That replaces the rule of 2026-10-07 ("Contract needs to be signed"), under
which a pending contract's car was free again an hour later. So a
reservation is an orphan when the contract holding it is cancelled, is
missing from Sales altogether, or is still pending and names another stock
car, or none. A confirmed or invoiced contract keeps whatever it holds (KAN-173),
also a car it does not name: the ordered car of a manual configuration, which
Stock creates reserved for the signed contract and Sales links later, or one
whose release failed before the signature. Freeing a signed contract's car is
the one outcome this sweep must never produce (ADR-420, addendum of 2026-12-28). Such a car is free when the contract is cancelled. Since KAN-158
Stock's own `sales.contract.cancelled` consumer releases what a cancelled
contract holds, so this catches what that path and Sales' synchronous calls
left behind: a creation or a change of car whose compensating or following
release failed, an event that dead-lettered, a contract Sales no longer has.

Since KAN-630 (ADR-131: Stock sits below Sales) Stock no longer asks Sales:
the statuses come from its own projection of Sales' contract facts
(app.inventory.services.sales_contract), read with the facts Sales has
committed that the projection has not applied yet. Three steps:

1. Stock lists its own reserved items, and ends that read.
2. Per tenant, the outbox answers which owning contracts have a fact still
   in flight (outbox lag, a dead letter), then the projection their
   statuses and the cars they name — in that order, so a fact applied
   between the reads is seen by one of them (comment in the code).
3. Each orphan is released by `release()` on a session of its own: it
   locks the item, finds it by the reservation id read in step 1, and
   commits — so one failing release never rolls back another. A
   reservation that changed since step 1 (released, or made again under a
   new id) is not found and is skipped. The idempotency key is per
   reservation, as every release's is (KAN-114).

Fail safe where the projection may be behind (KAN-630): a cancelled
contract is released (cancelled is final within one life of the contract,
however late the other facts are) — unless Sales has stated a later life
(KAN-928, ADR-347: a contract cancelled before signing, reopened and
perhaps signed since), which keeps its car until the projection has caught
up; a contract with a fact not applied yet keeps its car this night
(`kept_unsynced`) — its confirmation, or the change to this very car, may be
the fact in flight; a pending contract whose car the projection was never
told keeps it too (`kept_car_unknown`, KAN-1587: unknown is never read as none,
and no later night clears it by itself); and a contract
the projection has never heard of counts as missing only once its backfill
is recorded, because before it a contract older than the consumers (a legacy
sale among them) is simply not in the projection.

Safety margin: a reservation made less than `PENDING_MARGIN` ago, whose
contract the projection does not know or knows pending on another car or
none, is left for the next run (KAN-1587). Sales commits a reservation on a
session of its own before the contract that asked for it, or that moved to
this car, is committed (ADR-047); between the two Stock cannot tell it from
an orphan, and freeing the car then would leave a contract on a car another
one can take (the KAN-114 end state). A pending contract that names the car
needs no margin. The stock item's `updated_at` is the clock: reserving writes the row, and any
later edit only moves it forward, which can delay a release but never
hasten one — and a confirmation retried on a reservation it already holds
touches it too (`reserve_for_contract`'s replay, KAN-1062), so the margin
restarts with every attempt.

A confirmation retried between steps 2 and 3 (KAN-1062, ADR-313): step 3
judges the reservation again inside its own transaction, after the item's
row lock (`_verdict_under_lock`), on the outbox, the projection and the
item's `updated_at` as committed then. The retry has either committed its
fact (kept), or touched the item with its replay (kept as recent), or waits
on the lock and then finds the car free and reserves it again. Sales'
nightly check `sales_contract.reservation_id -> stock_item.active_reservation_id`
(KAN-145, app/sales/reconciliation.py) still reports a signed contract
without its reservation, should one ever arise.

Not reconciliation: app.core.reconciliation detects and never repairs (P-10,
ADR-079). This is the repair ADR-047 gives the nightly run: a daily job of
its own with its own record (app.inventory.daily_jobs; Anto, 2026-10-08:
finding and fixing stay apart), registered after `reconciliation.run_all`
(app/daily_job_registry.py), so that, when reconciliation ran first that day, a
reservation naming a missing contract is recorded as a dangling reference
before it is released. The one-hour margin: Anto, 2026-10-08.
"""

import dataclasses
import datetime as dt
import logging
import uuid

from sqlalchemy import Connection, Engine, select
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import NotFoundError
from app.core.own_session import own_bind
from app.inventory.models.sales_contract import ProjectedContractStatus
from app.inventory.models.stock_item import ReservationState, StockItem
from app.inventory.services.reservation import release
from app.inventory.services.sales_contract import (
    NamedCar,
    backfill_recorded,
    contract_statuses,
    contracts_with_unapplied_facts,
    lives_in_outbox,
    named_cars,
    projected_lives,
)

logger = logging.getLogger(__name__)

PENDING_MARGIN = dt.timedelta(hours=1)

# A signed contract keeps whatever it holds.
_SIGNED = frozenset({ProjectedContractStatus.CONFIRMED, ProjectedContractStatus.INVOICED})


@dataclasses.dataclass(frozen=True)
class _Reservation:
    tenant_id: uuid.UUID
    stock_item_id: uuid.UUID
    reservation_id: uuid.UUID
    contract_id: uuid.UUID | None
    reserved_at: dt.datetime


@dataclasses.dataclass
class SweepResult:
    """What one run did. `released` holds stock item ids; the rest count
    reservations: kept for a signed contract, kept for a pending contract
    that names the car (KAN-1587) or whose car Stock was never told, kept
    inside the margin, kept while the projection may be behind (KAN-630),
    changed since they were read (skipped), or failed to release."""

    released: list[uuid.UUID] = dataclasses.field(default_factory=list)
    kept_signed: int = 0
    kept_pending: int = 0
    kept_car_unknown: int = 0
    kept_recent: int = 0
    kept_unsynced: int = 0
    changed: int = 0
    failed: list[uuid.UUID] = dataclasses.field(default_factory=list)


def release_orphaned_reservations(db: Session, *, now: dt.datetime | None = None) -> SweepResult:
    """Runs the sweep over every tenant. `db` only supplies the database:
    each step opens a session of its own on `db`'s bind, and nothing is
    read or written on `db` itself."""

    now = now or utcnow()
    bind = own_bind(db)
    result = SweepResult()

    with Session(bind=bind, autoflush=False, expire_on_commit=False) as stock_db:
        reservations = _list_reservations(stock_db)

    by_tenant: dict[uuid.UUID, list[_Reservation]] = {}
    for reservation in reservations:
        by_tenant.setdefault(reservation.tenant_id, []).append(reservation)

    for tenant_id, tenant_reservations in by_tenant.items():
        contract_ids = [r.contract_id for r in tenant_reservations if r.contract_id is not None]
        with Session(bind=bind, autoflush=False, expire_on_commit=False) as projection_db:
            # The order is the safety (KAN-630). Each statement sees what was
            # committed when it began (READ COMMITTED), and a consumer commits
            # its projection row with its processed-event row. Outbox first:
            # a fact it sees as applied had its projection row committed
            # before, so the projection read after it holds that row; a fact
            # applied in between is still counted in flight. Projection first
            # would let a fact applied in between escape both reads. The
            # backfill record is read before both for the same reason: once it
            # is seen, the rows its run wrote are visible to the projection read.
            backfilled = backfill_recorded(projection_db)
            in_flight = contracts_with_unapplied_facts(projection_db, tenant_id=tenant_id, contract_ids=contract_ids)
            stated = lives_in_outbox(projection_db, tenant_id=tenant_id, contract_ids=contract_ids)
            # KAN-928: the projection's life before its status — a reopen
            # applied between the two reads then shows as a later life
            # stated than projected (kept), never as an old «cancelled»
            # beside the new life.
            projected = projected_lives(projection_db, tenant_id=tenant_id, contract_ids=contract_ids)
            statuses = contract_statuses(projection_db, tenant_id=tenant_id, contract_ids=contract_ids)
            cars = named_cars(projection_db, tenant_id=tenant_id, contract_ids=contract_ids)

        for reservation in tenant_reservations:
            contract_id = reservation.contract_id
            verdict = _verdict(
                reservation,
                status=statuses.get(contract_id) if contract_id is not None else None,
                car=cars.get(contract_id) if contract_id is not None else None,
                in_flight=contract_id in in_flight,
                later_life=_later_life(contract_id, stated, projected),
                reserved_at=reservation.reserved_at,
                now=now,
                backfilled=backfilled,
            )
            if verdict == _RELEASE:
                _release_one(bind, reservation, result, now=now, backfilled=backfilled)
            else:
                _count_kept(result, verdict)

    return result


_RELEASE = "release"


def _later_life(contract_id: uuid.UUID | None, stated: dict[uuid.UUID, int], projected: dict[uuid.UUID, int]) -> bool:
    """KAN-928: Sales stated a life of the contract the projection has not
    caught up with — its «cancelled» may be an earlier life's."""

    return contract_id is not None and stated.get(contract_id, 0) > projected.get(contract_id, 0)


def _verdict(
    reservation: _Reservation,
    *,
    status: ProjectedContractStatus | None,
    car: NamedCar | None,
    in_flight: bool,
    reserved_at: dt.datetime,
    now: dt.datetime,
    backfilled: bool,
    later_life: bool = False,
) -> str:
    """`_RELEASE`, or the SweepResult counter that keeps the car. Judged at
    step 2 on what was read then, and again in step 3 under the item's lock
    on what is committed then (KAN-1062)."""

    if later_life:
        # KAN-928: the projection's status is of an earlier life; the
        # contract was reopened since and may be signed. Never freed on it.
        return "kept_unsynced"
    if status == ProjectedContractStatus.CANCELLED:
        return _RELEASE
    if in_flight:
        return "kept_unsynced"
    if status in _SIGNED:
        return "kept_signed"
    if reservation.contract_id is None:
        return _RELEASE
    if status == ProjectedContractStatus.PENDING:
        if car is None or not car.known:
            # KAN-1587: nobody told Stock which car the contract names, which
            # is never «it names none».
            return "kept_car_unknown"
        if car.stock_item_id == reservation.stock_item_id:
            return "kept_pending"
    elif not backfilled:
        return "kept_unsynced"
    # Missing, or pending on another car or none: an orphan, unless Sales may
    # still be committing the contract that asked for this reservation.
    return "kept_recent" if now - reserved_at < PENDING_MARGIN else _RELEASE


def _count_kept(result: SweepResult, verdict: str) -> None:
    setattr(result, verdict, getattr(result, verdict) + 1)


def _verdict_under_lock(
    db: Session, reservation: _Reservation, *, item: StockItem, now: dt.datetime, backfilled: bool
) -> str:
    """KAN-1062: step 2's verdict again, inside the release's transaction and
    after the item's row lock — so on the contract's state as committed now,
    not as it was when step 2 read it. A confirmation retried in between
    either committed its fact (in flight, or signed in the projection: kept),
    or its reservation replay touched the item (`updated_at`, the margin's
    clock, read here under the lock: kept as recent), or it waits on this lock
    and finds the car free (`reserve_for_contract` reserves it again). Outbox
    before projection, as in step 2."""

    if reservation.contract_id is None:
        return _RELEASE
    ids = [reservation.contract_id]
    in_flight = contracts_with_unapplied_facts(db, tenant_id=reservation.tenant_id, contract_ids=ids)
    stated = lives_in_outbox(db, tenant_id=reservation.tenant_id, contract_ids=ids)
    projected = projected_lives(db, tenant_id=reservation.tenant_id, contract_ids=ids)  # before the status (step 2)
    status = contract_statuses(db, tenant_id=reservation.tenant_id, contract_ids=ids).get(reservation.contract_id)
    car = named_cars(db, tenant_id=reservation.tenant_id, contract_ids=ids).get(reservation.contract_id)
    return _verdict(
        reservation,
        status=status,
        car=car,
        in_flight=reservation.contract_id in in_flight,
        later_life=_later_life(reservation.contract_id, stated, projected),
        reserved_at=item.updated_at,
        now=now,
        backfilled=backfilled,
    )


def _list_reservations(db: Session) -> list[_Reservation]:
    rows = db.execute(
        select(
            StockItem.tenant_id,
            StockItem.id,
            StockItem.active_reservation_id,
            StockItem.reserved_by_contract_id,
            StockItem.updated_at,
        )
        .where(
            StockItem.reservation_state == ReservationState.RESERVED,
            StockItem.active_reservation_id.is_not(None),
        )
        .order_by(StockItem.tenant_id, StockItem.id)
    ).all()
    return [
        _Reservation(
            tenant_id=row.tenant_id,
            stock_item_id=row.id,
            reservation_id=row.active_reservation_id,
            contract_id=row.reserved_by_contract_id,
            reserved_at=row.updated_at,
        )
        for row in rows
    ]


def _release_one(
    bind: Engine | Connection, reservation: _Reservation, result: SweepResult, *, now: dt.datetime, backfilled: bool
) -> None:
    with Session(bind=bind, autoflush=False, expire_on_commit=False) as release_db:
        try:
            item = release_db.scalar(
                select(StockItem)
                .where(
                    StockItem.tenant_id == reservation.tenant_id,
                    StockItem.active_reservation_id == reservation.reservation_id,
                )
                .with_for_update()
            )
            if item is None:
                raise NotFoundError(f"Reservation {reservation.reservation_id} was not found.")
            verdict = _verdict_under_lock(release_db, reservation, item=item, now=now, backfilled=backfilled)
            if verdict != _RELEASE:
                release_db.rollback()
                _count_kept(result, verdict)
                return
            release(
                release_db,
                tenant_id=reservation.tenant_id,
                reservation_id=reservation.reservation_id,
                idempotency_key=f"inventory.reservation_sweep:{reservation.reservation_id}",
            )
        except NotFoundError:
            release_db.rollback()
            result.changed += 1
        except Exception:
            release_db.rollback()
            logger.exception(
                "inventory.reservation_sweep: release failed",
                extra={
                    "stockItemId": str(reservation.stock_item_id),
                    "reservationId": str(reservation.reservation_id),
                },
            )
            result.failed.append(reservation.stock_item_id)
        else:
            result.released.append(reservation.stock_item_id)

