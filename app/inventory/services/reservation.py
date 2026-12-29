"""The reservation service (WP-7 PR-4, ADR-047).

"A write spanning two contexts is a call with a compensating action,
never a shared transaction. It would work today because everything
shares one database. That is exactly why it is forbidden." reserve()/
release() each own their own commit — Pattern B (as the vehicle merge's
party re-point did before it became an event in KAN-634), never Pattern A ("join the caller's
transaction" — the last such call, the contact merge's legacy-transaction
re-point, became an event in KAN-185). A future Sales caller (WP-8) calls this from OUTSIDE its
own contract-write transaction, with its own Idempotency-Key, a timeout
and one retry on its side — this module's only obligation is that ITS
half is atomic and idempotent on its own. Sales asks through
reserve_for_contract(), from the contract's creation on (KAN-1588), idempotent
by (item, contract) rather than by key alone, because a replay may follow a
compensating release (KAN-114).

Reservation is allowed while pipeline (a factory order already sold is
the ordinary case, not an edge case) — no lifecycle_status check here at
all, only ONE active reservation per item, checked under a row lock.
There is no time-based expiry in v1 — only release() (called on contract
cancellation, when a pending contract takes another car or none, or when the
write that asked for the car failed) or the nightly
orphan sweep (app.inventory.services.reservation_sweep, KAN-122: frees a
reservation whose contract is cancelled, missing or on another car, KAN-1587)
clears one.

KAN-158 — a manual configuration's pipeline item is reserved by Stock itself
when its consumer creates the item (reserve_and_flush, in the consumer's
transaction), and released by Stock when it consumes
`sales.contract.cancelled` (record_contract_cancelled), which also records
the cancellation so a confirmation delivered after it never reserves. Sales
never calls reserve() for it. The same consumer then settles the contract's
trade-in car (KAN-1694, app.inventory.services.cancelled_trade_in).
"""

import datetime as dt
import hashlib
import uuid

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import ConflictError, NotFoundError
from app.core.idempotency import find_cached_response, store_response
from app.core.outbox import publish
from app.core.uuid7 import uuid7
from app.inventory.models.cancelled_contract import InventoryCancelledContract
from app.inventory.models.stock_item import ReservationState, StockItem, not_deleted
from app.inventory.services import website_listing
from app.inventory.services.sales_contract import newest_contract_number, newest_life
from app.inventory.services.stock_item_events import stock_item_event


def reserve(
    db: Session, *, tenant_id: uuid.UUID, stock_item_id: uuid.UUID, contract_id: uuid.UUID, idempotency_key: str
) -> dict:
    """Returns {"reservationId": ..., "stockItemId": ...}. 409 if the item
    already carries an active reservation — a second reserve on an
    already-reserved item is a genuine conflict, not something retried
    away by the caller's own retry/timeout policy.

    A replayed key returns the stored response with no side effect, for as
    long as the record lives (a context's own records are not purged). No
    cross-context caller uses it today (Sales confirms through
    reserve_for_contract); the HTTP endpoint calls reserve_without_key.
    """

    return _reserve(
        db, tenant_id=tenant_id, stock_item_id=stock_item_id, contract_id=contract_id, idempotency_key=idempotency_key
    )


def reserve_without_key(db: Session, *, tenant_id: uuid.UUID, stock_item_id: uuid.UUID, contract_id: uuid.UUID) -> dict:
    """reserve() for the HTTP endpoint (KAN-266): its IdempotentRoute holds
    the client's key, and a second record under that key would collide with
    the route's claim, so nothing is stored here."""

    return _reserve(db, tenant_id=tenant_id, stock_item_id=stock_item_id, contract_id=contract_id, idempotency_key=None)


def _reserve(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    stock_item_id: uuid.UUID,
    contract_id: uuid.UUID,
    idempotency_key: str | None,
) -> dict:

    path = f"inventory.reserve:{stock_item_id}"
    body = {"contractId": str(contract_id)}
    if idempotency_key is not None:
        cached = find_cached_response(db, tenant_id=tenant_id, key=idempotency_key, path=path, body=body)
        if cached is not None:
            return cached.response_body

    item = db.scalar(
        select(StockItem)
        .where(StockItem.id == stock_item_id, StockItem.tenant_id == tenant_id, not_deleted())
        .with_for_update()
    )
    if item is None:
        raise NotFoundError(f"Stock item {stock_item_id} was not found.")
    _refuse_if_left_stock(item)
    _refuse_if_reserved(db, item)

    reservation_id = reserve_and_flush(db, item=item, contract_id=contract_id)

    response_body = {"reservationId": str(reservation_id), "stockItemId": str(item.id)}
    if idempotency_key is not None:
        store_response(
            db,
            tenant_id=tenant_id,
            key=idempotency_key,
            path=path,
            body=body,
            response_status=201,
            response_body=response_body,
        )
    db.commit()
    return response_body


def reserve_for_contract(
    db: Session, *, tenant_id: uuid.UUID, stock_item_id: uuid.UUID, contract_id: uuid.UUID, idempotency_key: str
) -> dict:
    """Sales' confirmation entry (KAN-114): reserve() made idempotent by
    (stock item, contract), not by key alone. Same response and the same
    409 as reserve().

    Sales retries a confirmation under one key per contract, and between
    two attempts its compensation may have released the reservation the
    first one made (its own commit failed — ADR-047). Replaying the cached
    response would then confirm the contract on a car that is no longer
    reserved. So the item answers, under its row lock: the contract's live
    reservation is returned, a free item is reserved again, and an item
    another contract holds is the ordinary 409. The key still guards
    against reuse with another contract (find_cached_response), but a
    reservation made on a replay is not recorded against it — the record is
    write-once — which is why "held by this contract" is what a later
    replay matches on.

    The HTTP endpoint (reserve_without_key, on an IdempotentRoute since
    KAN-266) answers a replayed Idempotency-Key with the stored response and
    no side effect, as the API convention promises, for as long as the HTTP
    record is kept (at least 24 h). Sales only calls this for a PENDING
    contract.
    """

    path = f"inventory.reserve:{stock_item_id}"
    body = {"contractId": str(contract_id)}

    item = db.scalar(
        select(StockItem).where(StockItem.id == stock_item_id, StockItem.tenant_id == tenant_id).with_for_update()
    )
    if item is None:
        raise NotFoundError(f"Stock item {stock_item_id} was not found.")
    # Read under the row lock, not before it: an attempt that reserved,
    # stored the key and was compensated in between would otherwise leave
    # this one storing the same key a second time (a unique violation).
    cached = find_cached_response(db, tenant_id=tenant_id, key=idempotency_key, path=path, body=body)
    if item.reservation_state == ReservationState.RESERVED and item.reserved_by_contract_id == contract_id:
        # KAN-1062 (ADR-313): a retried confirmation touches the reservation it
        # finds, so the orphan sweep's one-hour margin (`updated_at` is its
        # clock) restarts: an attempt is in progress, and the sweep must not
        # free the car before its CONFIRMED commit. No version bump — nothing
        # about the car changed.
        item.updated_at = utcnow()
        db.commit()
        return {"reservationId": str(item.active_reservation_id), "stockItemId": str(item.id)}
    if item.deleted_at is not None:
        # KAN-926: read here, not left out of the read, so that Sales can say why the contract
        # cannot be signed instead of answering 404. A deleted car is never reserved (the CHECK).
        raise ConflictError(
            f"Stock item {item.stock_number} was deleted; it cannot be reserved.",
            details={"reason": "vehicle_removed_from_stock", "stockItemId": str(item.id)},
        )
    _refuse_if_left_stock(item)
    _refuse_if_reserved(db, item)

    reservation_id = reserve_and_flush(db, item=item, contract_id=contract_id)

    response_body = {"reservationId": str(reservation_id), "stockItemId": str(item.id)}
    if cached is None:
        store_response(
            db,
            tenant_id=tenant_id,
            key=idempotency_key,
            path=path,
            body=body,
            response_status=201,
            response_body=response_body,
        )
    db.commit()
    return response_body


def release(db: Session, *, tenant_id: uuid.UUID, reservation_id: uuid.UUID, idempotency_key: str) -> dict:
    """Sales' cancellation and compensation, and the orphan sweep, each pass
    a key of their own; a replay returns the stored response with no side
    effect. The HTTP endpoint calls release_without_key."""

    return _release(db, tenant_id=tenant_id, reservation_id=reservation_id, idempotency_key=idempotency_key)


def release_without_key(db: Session, *, tenant_id: uuid.UUID, reservation_id: uuid.UUID) -> dict:
    """release() for the HTTP endpoint (KAN-266): its IdempotentRoute holds
    the client's key, so nothing is stored here."""

    return _release(db, tenant_id=tenant_id, reservation_id=reservation_id, idempotency_key=None)


def _release(db: Session, *, tenant_id: uuid.UUID, reservation_id: uuid.UUID, idempotency_key: str | None) -> dict:
    path = f"inventory.release:{reservation_id}"
    body: dict = {}
    if idempotency_key is not None:
        cached = find_cached_response(db, tenant_id=tenant_id, key=idempotency_key, path=path, body=body)
        if cached is not None:
            return cached.response_body

    item = db.scalar(
        select(StockItem)
        .where(StockItem.tenant_id == tenant_id, StockItem.active_reservation_id == reservation_id)
        .with_for_update()
    )
    if item is None:
        raise NotFoundError(f"Reservation {reservation_id} was not found.")

    release_and_flush(db, item=item)

    response_body = {"stockItemId": str(item.id)}
    if idempotency_key is not None:
        store_response(
            db,
            tenant_id=tenant_id,
            key=idempotency_key,
            path=path,
            body=body,
            response_status=200,
            response_body=response_body,
        )
    db.commit()
    return response_body


def _refuse_if_left_stock(item: StockItem) -> None:
    """A car that has left stock (invoiced, or sold in the legacy system —
    ADR-054, FR-I-12) cannot be reserved for a new contract (KAN-147): it
    would be sold a second time. Checked under the row lock, after a
    reserve_for_contract replay for the contract that already holds it."""

    if item.left_stock_at is not None:
        raise ConflictError(
            f"Stock item {item.stock_number} has left stock — it cannot be reserved.",
            details={"reason": "vehicle_left_stock", "stockItemId": str(item.id)},
        )


def _refuse_if_reserved(db: Session, item: StockItem) -> None:
    """One active reservation per car. The refusal names the contract that
    holds it (KAN-1587, ADR-420), so the seller can be told which: its number
    is Stock's own copy, null while Stock has none."""

    if item.reservation_state != ReservationState.RESERVED:
        return
    holder = item.reserved_by_contract_id
    number = newest_contract_number(db, tenant_id=item.tenant_id, contract_id=holder) if holder is not None else None
    raise ConflictError(
        f"Stock item {item.id} already carries an active reservation.",
        details={
            "reason": "vehicle_reserved",
            "stockItemId": str(item.id),
            "reservedByContractId": str(holder) if holder is not None else None,
            "reservedByContractNumber": number,
        },
    )


def reserve_and_flush(db: Session, *, item: StockItem, contract_id: uuid.UUID) -> uuid.UUID:
    """The commit-free core of reserve(), shared with the pipeline consumer
    (KAN-158), whose write must land in the SAME transaction as the consumer
    harness's ProcessedEvent row. The caller has already established that
    the item carries no active reservation.
    """

    reservation_id = uuid7()
    item.reservation_state = ReservationState.RESERVED
    item.reserved_by_contract_id = contract_id
    item.active_reservation_id = reservation_id
    item.version += 1
    db.flush()

    publish(
        db,
        stock_item_event(
            item,
            "inventory.stock_item.reserved",
            {"reservationId": str(reservation_id), "contractId": str(contract_id)},
        ),
    )
    website_listing.restate_if_listed(db, item)  # KAN-225: the website shows «reserviert»
    return reservation_id


def release_and_flush(db: Session, *, item: StockItem) -> None:
    """The commit-free core of release(), shared with the
    `sales.contract.cancelled` consumer (KAN-158) for the same reason."""

    reservation_id = item.active_reservation_id
    # ADR-253 (KAN-926): `released` names the contract whose reservation
    # ended, as `reserved` names the one that took it.
    contract_id = item.reserved_by_contract_id
    item.reservation_state = ReservationState.NONE
    item.reserved_by_contract_id = None
    item.active_reservation_id = None
    item.version += 1
    db.flush()

    publish(
        db,
        stock_item_event(
            item,
            "inventory.stock_item.released",
            {
                "reservationId": str(reservation_id),
                "contractId": str(contract_id) if contract_id is not None else None,
            },
        ),
    )
    website_listing.restate_if_listed(db, item)


def lock_contract(db: Session, *, tenant_id: uuid.UUID, contract_id: uuid.UUID) -> None:
    """pg_advisory_xact_lock on a 64-bit key derived from (tenant, contract),
    released by the transaction's commit or rollback. Both KAN-158 consumers
    take it first, so a confirmation and a cancellation for one contract,
    handled by two workers at once, run one after the other: the cancellation
    then sees the item the confirmation created, or the confirmation sees the
    recorded cancellation. SQLite (the fast local lane, ADR-011) has no
    advisory locks and serialises writers on its own, so this is a no-op
    there. Same idiom as
    app.contact.services.vehicle_party_locks._lock_vehicle_role_in_group.
    """

    if db.get_bind().dialect.name != "postgresql":
        return
    digest = hashlib.sha256(f"inventory.contract:{tenant_id}:{contract_id}".encode()).digest()
    key = int.from_bytes(digest[:8], "big", signed=True)
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key})


def record_contract_cancelled(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    contract_id: uuid.UUID,
    contract_label: str,
    cancelled_at: dt.datetime,
    reopen_count: int = 0,
) -> bool:
    """KAN-158 — Stock's side of a contract's cancellation, commit-free (the
    consumer harness commits). Under the contract's lock, Stock first records
    that the contract is cancelled, so a confirmation that reaches it later (a
    retried delivery) never reserves the ordered car (contract_is_cancelled),
    then releases whatever the contract still holds. A manual configuration's
    pipeline item is the case this exists for; a stock car's reservation was
    already released by cancel_contract's own synchronous call, so nothing
    matches it any more and nothing is emitted twice. Matching on the holder,
    under a row lock, never touches a reservation another contract has taken
    since.

    Returns whether this call recorded the cancellation of the contract as it
    stands (KAN-1694): false for a second delivery and for a life that is
    over, which settle nothing about the contract's cars.
    """

    lock_contract(db, tenant_id=tenant_id, contract_id=contract_id)
    record = db.scalar(
        select(InventoryCancelledContract).where(
            InventoryCancelledContract.tenant_id == tenant_id,
            InventoryCancelledContract.contract_id == contract_id,
        )
    )
    recorded = record is None or reopen_count > record.reopen_count
    if record is None:
        db.add(
            InventoryCancelledContract(
                tenant_id=tenant_id,
                contract_id=contract_id,
                contract_label=contract_label,
                contract_denorm_refreshed_at=cancelled_at,
                cancelled_at=cancelled_at,
                reopen_count=reopen_count,
            )
        )
        db.flush()
    elif reopen_count > record.reopen_count:
        # KAN-928: a reopened contract cancelled again — the record now
        # states its later life (a redelivered earlier cancellation never
        # lowers it).
        record.reopen_count = reopen_count
        record.cancelled_at = cancelled_at
        record.contract_label = contract_label
        record.contract_denorm_refreshed_at = cancelled_at
        db.flush()
    if reopen_count < newest_life(db, tenant_id=tenant_id, contract_id=contract_id):
        # KAN-928 (ADR-347): the cancellation of a life that is over,
        # delivered late (a retry after backoff, a replayed dead letter) —
        # the contract was reopened since, and whatever it holds now belongs
        # to its later life. Recorded, never released.
        return False

    items = db.scalars(
        select(StockItem)
        .where(
            StockItem.tenant_id == tenant_id,
            StockItem.reserved_by_contract_id == contract_id,
            StockItem.reservation_state == ReservationState.RESERVED,
        )
        .with_for_update()
    ).all()
    for item in items:
        release_and_flush(db, item=item)
    return recorded


def contract_is_cancelled(db: Session, *, tenant_id: uuid.UUID, contract_id: uuid.UUID, reopen_count: int = 0) -> bool:
    """Whether Stock recorded the contract cancelled in the life
    `reopen_count` names or a later one (KAN-928: a contract cancelled
    before signing can be reopened; its confirmation, of a later life, is
    not cancelled by the first life's record)."""

    return (
        db.scalar(
            select(InventoryCancelledContract.id).where(
                InventoryCancelledContract.tenant_id == tenant_id,
                InventoryCancelledContract.contract_id == contract_id,
                InventoryCancelledContract.reopen_count >= reopen_count,
            )
        )
        is not None
    )
