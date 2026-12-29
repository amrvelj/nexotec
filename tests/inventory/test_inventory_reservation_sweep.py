"""KAN-122 (with KAN-173, KAN-1587): Stock's nightly orphan-reservation sweep.
A reservation is released when its contract is cancelled, missing, or pending
on another car or none — the last three past the safety margin — and kept for
every open contract that names the car, signed or not (Anto, 2026-12-24).

Since KAN-630 the statuses are Stock's own projection of Sales' contract
facts, so each case first feeds the projection the way the worker does
(`feed_projection`). A case that is not fed keeps its car as
`kept_unsynced` — so each of these tests fails if the projection is not
fed. The sweep reads no Sales row at all (ADR-131)."""

import datetime as dt
import logging
import re
import uuid

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

from app import worker
from app.core.base import utcnow
from app.core.daily_scheduler import _REGISTRY, registered_job_names
from app.core.outbox_model import OutboxMessage, OutboxStatus
from app.inventory import daily_jobs
from app.inventory.daily_jobs import run_daily_reservation_sweep
from app.inventory.models.sales_contract import ProjectedContractStatus
from app.inventory.models.stock_item import ReservationState, StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services import reservation_sweep
from app.inventory.services import sales_contract as projection
from app.inventory.services.reservation import reserve, reserve_for_contract
from app.inventory.services.reservation_sweep import PENDING_MARGIN, release_orphaned_reservations
from app.inventory.services.sales_contract import ContractFact, NamedCar, apply_contract_fact, named_cars
from app.inventory.services.stock_item import create_stock_item, get_stock_item_or_404
from app.platform.organisation.models.dealership import DealerGroup, Dealership, FranchiseType
from app.sales.schemas.offer import OfferUpdate
from app.sales.services.contract import confirm_contract, create_contract
from app.sales.services.offer import create_offer, update_offer
from tests.dealership_support import valid_uid
from tests.sales.test_sales_lifecycle_reservation import _contact
from tests.sales.test_sales_manual_configuration_link import (
    _confirmed_manual_contract,
    _dealership,
    _stock_creates_the_pipeline_item,
)
from tests.sales_contract_projection_support import (
    feed_projection,
    record_backfill_run,
    state_named_car,
    worker_applies_after_the_first_read,
)

_JOB_NAME = "inventory.orphaned_reservations.release"


def _session_factory(engine):
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return lambda: factory()


def _item(db_session, tenant_id, label="Cupra Formentor"):
    return create_stock_item(
        db_session, tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label=label, condition=StockItemCondition.USED),
        actor_id=uuid.uuid4(),
    )


def _betrieb(db_session, tenant_id) -> None:
    """The Betrieb behind `tenant_id`: signing reads its standard texts and language (KAN-1329) and
    writes the contract's document (KAN-955)."""

    if db_session.get(Dealership, tenant_id) is not None:
        return
    group = DealerGroup(name="Gruppe")
    db_session.add(group)
    db_session.flush()
    db_session.add(
        Dealership(
            id=tenant_id, dealer_group_id=group.id, legal_name="Garage AG", franchise_type=FranchiseType.INDEPENDENT,
            address_street="Bahnhofstrasse", address_house_number="1", address_postal_code="8001",
            address_locality="Zürich", address_canton="ZH", phone="+41441234567", uid=valid_uid(),
        )
    )
    db_session.commit()


def _contract_for(db_session, tenant_id, item, group_id=None):
    _betrieb(db_session, tenant_id)
    group_id = group_id or uuid.uuid4()
    offer = create_offer(db_session, tenant_id=tenant_id, actor_id=uuid.uuid4())
    offer = update_offer(
        db_session, offer=offer, group_id=group_id,
        data=OfferUpdate(
            # KAN-307: a contract is never confirmed without a buyer.
            contact_id=_contact(db_session, group_id).id,
            vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label,
        ),
        actor_id=uuid.uuid4(),
    )
    return create_contract(db_session, tenant_id=tenant_id, offer=offer, actor_id=uuid.uuid4())


def _confirmed(db_session, engine, tenant_id, item):
    group_id = uuid.uuid4()
    contract = _contract_for(db_session, tenant_id, item, group_id)
    return confirm_contract(
        db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(),
        session_factory=_session_factory(engine),
    )


def _projection_learns(db_session, contract, status):
    """The projection holds `status` for the contract — a cancellation fact
    consumed while the car's release failed (a failed compensation, a
    dead-lettered release), or an invoiced contract written by the backfill
    (Sales publishes no fact for INVOICED; Finance sets it, WP-9)."""

    apply_contract_fact(
        db_session,
        ContractFact(tenant_id=contract.tenant_id, contract_id=contract.id, status=status),
        observed_at=utcnow(),
    )
    db_session.commit()


@pytest.fixture
def backfilled(db_session):
    """The projection backfill has run: a contract Stock never heard of is missing."""

    record_backfill_run(db_session)


_THIS_CAR = object()


def _pending_with_reservation(db_session, tenant_id, item, names=_THIS_CAR):
    """A pending contract holding `item`, and the fact that says which car it
    names: this one, another (its id) or none (None)."""

    contract = _contract_for(db_session, tenant_id, item)
    state_named_car(
        db_session, tenant_id=tenant_id, contract_id=contract.id, contract_number=contract.contract_number,
        stock_item_id=item.id if names is _THIS_CAR else names,
    )
    reserve_for_contract(
        db_session, tenant_id=tenant_id, stock_item_id=item.id, contract_id=contract.id,
        idempotency_key=f"sales.contract.confirm:{contract.id}",
    )
    return contract


def _state(db_session, tenant_id, item_id):
    db_session.expire_all()
    return get_stock_item_or_404(db_session, tenant_id, item_id).reservation_state


def _later():
    return utcnow() + PENDING_MARGIN + dt.timedelta(minutes=1)


# --- which reservations are orphans ----------------------------------------------------


def test_a_confirmed_contracts_reservation_is_kept(db_session, engine):
    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    _confirmed(db_session, engine, tenant_id, item)
    feed_projection(db_session)

    result = release_orphaned_reservations(db_session, now=_later())

    assert result.released == [] and result.kept_signed == 1
    assert _state(db_session, tenant_id, item.id) == ReservationState.RESERVED


def test_an_invoiced_contracts_reservation_is_kept(db_session, engine):
    """KAN-173: a sold car never goes back to Frei."""

    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    contract = _confirmed(db_session, engine, tenant_id, item)
    feed_projection(db_session)
    _projection_learns(db_session, contract, ProjectedContractStatus.INVOICED)

    result = release_orphaned_reservations(db_session, now=_later())

    assert result.released == [] and result.kept_signed == 1
    assert _state(db_session, tenant_id, item.id) == ReservationState.RESERVED


def test_a_cancelled_contracts_reservation_is_released(db_session, engine):
    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    contract = _confirmed(db_session, engine, tenant_id, item)
    feed_projection(db_session)
    _projection_learns(db_session, contract, ProjectedContractStatus.CANCELLED)

    # No margin for a cancelled contract: it is released the night it is found.
    result = release_orphaned_reservations(db_session)

    assert result.released == [item.id]
    assert _state(db_session, tenant_id, item.id) == ReservationState.NONE


def test_a_missing_contracts_reservation_is_released(db_session, backfilled):
    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    reserve(db_session, tenant_id=tenant_id, stock_item_id=item.id, contract_id=uuid.uuid4(), idempotency_key="k-1")

    # Inside the margin it may be a contract Sales is still committing (KAN-1587).
    young = release_orphaned_reservations(db_session)
    assert young.released == [] and young.kept_recent == 1

    result = release_orphaned_reservations(db_session, now=_later())

    assert result.released == [item.id]
    assert _state(db_session, tenant_id, item.id) == ReservationState.NONE


def test_a_pending_contract_that_names_the_car_keeps_it(db_session, backfilled):
    """Anto, 2026-12-24: «Ab Erstellen des Vertrags» — until somebody cancels it,
    a week later too."""

    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    _pending_with_reservation(db_session, tenant_id, item)
    feed_projection(db_session)

    for now in (None, _later(), utcnow() + dt.timedelta(days=7)):
        result = release_orphaned_reservations(db_session, now=now)
        assert result.released == [] and (result.kept_pending, result.kept_recent) == (1, 0)
    assert _state(db_session, tenant_id, item.id) == ReservationState.RESERVED


@pytest.mark.parametrize("names", [uuid.uuid4(), None], ids=["another_car", "no_car"])
def test_a_car_its_pending_contract_no_longer_names_is_released_after_the_margin(db_session, names):
    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    _pending_with_reservation(db_session, tenant_id, item, names=names)
    feed_projection(db_session)

    result = release_orphaned_reservations(db_session, now=_later())

    assert result.released == [item.id]
    assert _state(db_session, tenant_id, item.id) == ReservationState.NONE


def test_a_pending_contract_whose_car_stock_was_never_told_keeps_it(db_session, backfilled):
    """Unknown is never read as none: `sales.contract.created` of an older
    version says nothing about the car."""

    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    contract = _contract_for(db_session, tenant_id, item)
    reserve(db_session, tenant_id=tenant_id, stock_item_id=item.id, contract_id=contract.id, idempotency_key="k-u")
    created = db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == "sales.contract.created", OutboxMessage.aggregate_id == contract.id
        )
    ).one()
    created.payload = {key: value for key, value in created.payload.items() if key != "stockItemId"}
    db_session.commit()
    feed_projection(db_session)

    result = release_orphaned_reservations(db_session, now=_later())

    assert result.released == [] and (result.kept_car_unknown, result.kept_unsynced) == (1, 0)
    assert _state(db_session, tenant_id, item.id) == ReservationState.RESERVED


@pytest.mark.parametrize("names", [uuid.uuid4(), None], ids=["another_car", "no_car"])
def test_a_signed_contract_keeps_a_car_it_does_not_name(db_session, engine, names):
    """The release of the car before failed and the contract was signed since:
    the sweep never frees what a signed contract holds (KAN-1587)."""

    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    contract = _confirmed(db_session, engine, tenant_id, item)
    state_named_car(db_session, tenant_id=tenant_id, contract_id=contract.id, stock_item_id=names)
    feed_projection(db_session)

    result = release_orphaned_reservations(db_session, now=_later())

    assert result.released == [] and result.kept_signed == 1


def test_the_ordered_car_of_a_signed_manual_configuration_is_kept(db_session, engine, backfilled):
    """K-12: Stock creates it reserved for the contract, which said at its creation that
    it names no stock car (KAN-1588). Its signature keeps the car, not its name."""

    dealership = _dealership(db_session)
    contract = _confirmed_manual_contract(db_session, engine, dealership)
    item = _stock_creates_the_pipeline_item(db_session, contract)
    db_session.commit()
    feed_projection(db_session)
    named = named_cars(db_session, tenant_id=dealership.id, contract_ids=[contract.id])[contract.id]
    assert named == NamedCar(known=True, stock_item_id=None)

    result = release_orphaned_reservations(db_session, now=_later())

    assert result.released == [] and result.kept_signed == 1
    assert _state(db_session, dealership.id, item.id) == ReservationState.RESERVED


@pytest.mark.parametrize("published", [False, True], ids=["pending", "published_by_an_older_worker"])
def test_a_change_to_this_car_not_applied_yet_keeps_it(db_session, backfilled, published):
    """The projection still names another car; the fact that names this one is
    in the outbox. A worker of the version before marks it published without
    a consumer: it stays unapplied, whatever the backfill record says."""

    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    contract = _pending_with_reservation(db_session, tenant_id, item, names=uuid.uuid4())
    feed_projection(db_session)
    change = state_named_car(db_session, tenant_id=tenant_id, contract_id=contract.id, stock_item_id=item.id)
    if published:
        change.status = OutboxStatus.PUBLISHED
        db_session.commit()

    result = release_orphaned_reservations(db_session, now=_later())

    assert result.released == [] and result.kept_unsynced == 1
    assert _state(db_session, tenant_id, item.id) == ReservationState.RESERVED


@pytest.mark.parametrize("names", [uuid.uuid4(), None], ids=["another_car", "no_car"])
def test_a_reservation_inside_the_margin_is_kept_while_its_contract_names_another_car_or_none(db_session, names):
    """Sales commits the new car's reservation before the contract's own
    change (ADR-047); the sweep must not free it in between."""

    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    _pending_with_reservation(db_session, tenant_id, item, names=names)
    feed_projection(db_session)

    result = release_orphaned_reservations(db_session)

    assert result.released == [] and result.kept_recent == 1
    assert _state(db_session, tenant_id, item.id) == ReservationState.RESERVED


def test_another_tenants_contract_counts_as_missing(db_session, engine, backfilled):
    """The projection answers within the item's tenant only: a contract of
    another dealership is no contract of this one."""

    tenant_a, tenant_b = uuid.uuid4(), uuid.uuid4()
    foreign = _confirmed(db_session, engine, tenant_a, _item(db_session, tenant_a))
    feed_projection(db_session)
    item = _item(db_session, tenant_b)
    reserve(db_session, tenant_id=tenant_b, stock_item_id=item.id, contract_id=foreign.id, idempotency_key="k-2")

    assert projection.contract_statuses(db_session, tenant_id=tenant_b, contract_ids=[foreign.id]) == {}
    result = release_orphaned_reservations(db_session, now=_later())

    assert result.released == [item.id] and result.kept_signed == 1


# --- KAN-630: the projection is late by the outbox's delay -----------------------------


def _confirm(db_session, engine, contract, group_id):
    return confirm_contract(
        db_session, contract=contract, group_id=group_id, actor_id=uuid.uuid4(),
        session_factory=_session_factory(engine),
    )


def test_a_confirmation_still_in_the_outbox_keeps_the_car_past_the_margin(db_session, engine):
    """The timing window: Sales signed (CONFIRMED and its fact committed
    together) but Stock's consumer has not applied the fact yet, so the
    projection still says pending. Past the margin the pending rule alone
    would free a signed contract's car; the fact in flight keeps it."""

    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    group_id = uuid.uuid4()
    contract = _contract_for(db_session, tenant_id, item, group_id)
    feed_projection(db_session)  # sales.contract.created: the projection says pending
    _confirm(db_session, engine, contract, group_id)
    assert projection.contract_statuses(db_session, tenant_id=tenant_id, contract_ids=[contract.id]) == {
        contract.id: ProjectedContractStatus.PENDING
    }

    result = release_orphaned_reservations(db_session, now=_later())

    assert result.released == [] and result.kept_unsynced == 1
    assert _state(db_session, tenant_id, item.id) == ReservationState.RESERVED


@pytest.mark.parametrize("backfill", [False, True], ids=["before_backfill", "after_backfill"])
def test_a_confirmation_applied_between_the_sweeps_reads_still_keeps_the_car(db_session, engine, backfill):
    """KAN-630 review: «projection plus unapplied facts» is two statements.
    Read projection first, a worker committing the confirmation (projection
    row and processed-event row together) before the outbox read hides the
    fact from both: pending past the margin, the signed contract's car freed.
    Read the outbox first, the fact is either still unapplied there or its
    projection row is visible to the later read."""

    if backfill:
        record_backfill_run(db_session)
    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    group_id = uuid.uuid4()
    contract = _contract_for(db_session, tenant_id, item, group_id)
    feed_projection(db_session)  # sales.contract.created: the projection says pending
    _confirm(db_session, engine, contract, group_id)
    db_session.close()

    with worker_applies_after_the_first_read(engine) as applied:
        result = release_orphaned_reservations(db_session, now=_later())

    assert applied == [1], "the worker applied the confirmation while the sweep read"
    assert result.released == [] and result.kept_unsynced + result.kept_signed == 1
    assert _state(db_session, tenant_id, item.id) == ReservationState.RESERVED


def test_a_dead_lettered_confirmation_keeps_the_car_until_it_is_replayed(db_session, engine, backfilled):
    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    group_id = uuid.uuid4()
    contract = _contract_for(db_session, tenant_id, item, group_id)
    feed_projection(db_session)
    _confirm(db_session, engine, contract, group_id)
    confirmed = db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == "sales.contract.confirmed", OutboxMessage.aggregate_id == contract.id
        )
    ).one()
    confirmed.status = OutboxStatus.DEAD
    db_session.commit()

    assert release_orphaned_reservations(db_session, now=_later()).kept_unsynced == 1

    confirmed.status = OutboxStatus.PENDING  # replayed
    db_session.commit()
    feed_projection(db_session)
    result = release_orphaned_reservations(db_session, now=_later())

    assert result.kept_signed == 1 and result.released == []
    assert _state(db_session, tenant_id, item.id) == ReservationState.RESERVED


def test_a_fact_published_before_the_consumers_existed_counts_until_the_backfill(db_session):
    """A published message Stock's consumer never processed was delivered
    before the consumers were deployed. Until the backfill is recorded it is
    treated as in flight; after it, the backfilled projection is trusted."""

    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    contract = _contract_for(db_session, tenant_id, item)
    reserve(db_session, tenant_id=tenant_id, stock_item_id=item.id, contract_id=contract.id, idempotency_key="k-old")
    for message in db_session.scalars(select(OutboxMessage)).all():
        message.status = OutboxStatus.PUBLISHED  # by the old worker, without Stock's consumers
    db_session.commit()

    before = release_orphaned_reservations(db_session, now=_later())
    assert before.released == [] and before.kept_unsynced == 1

    _projection_learns(db_session, contract, ProjectedContractStatus.CONFIRMED)  # the backfill's merge
    record_backfill_run(db_session)
    after = release_orphaned_reservations(db_session, now=_later())

    assert after.released == [] and after.kept_signed == 1


def test_a_contract_the_projection_never_heard_of_waits_for_the_backfill(db_session):
    """Before the backfill, a contract older than the consumers — a legacy
    sale, which published nothing — is simply not in the projection; it
    counts as missing only once the backfill has run."""

    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    reserve(db_session, tenant_id=tenant_id, stock_item_id=item.id, contract_id=uuid.uuid4(), idempotency_key="k-nb")

    assert release_orphaned_reservations(db_session, now=_later()).kept_unsynced == 1
    assert _state(db_session, tenant_id, item.id) == ReservationState.RESERVED
    record_backfill_run(db_session)
    assert release_orphaned_reservations(db_session, now=_later()).released == [item.id]


# --- one commit per release ------------------------------------------------------------


def test_one_failing_release_does_not_roll_back_the_others(db_session, monkeypatch, backfilled):
    tenant_id = uuid.uuid4()
    items = [_item(db_session, tenant_id, label=f"Car {n}") for n in range(3)]
    for n, item in enumerate(items):
        reserve(
            db_session, tenant_id=tenant_id, stock_item_id=item.id, contract_id=uuid.uuid4(),
            idempotency_key=f"k-fail-{n}",
        )
    broken = items[1]
    broken_reservation = get_stock_item_or_404(db_session, tenant_id, broken.id).active_reservation_id

    real_release = reservation_sweep.release

    def flaky_release(db, *, tenant_id, reservation_id, idempotency_key):
        if reservation_id == broken_reservation:
            raise RuntimeError("induced failure")
        return real_release(db, tenant_id=tenant_id, reservation_id=reservation_id, idempotency_key=idempotency_key)

    monkeypatch.setattr(reservation_sweep, "release", flaky_release)
    result = release_orphaned_reservations(db_session, now=_later())

    assert sorted(result.released) == sorted([items[0].id, items[2].id])
    assert result.failed == [broken.id]
    assert _state(db_session, tenant_id, items[0].id) == ReservationState.NONE
    assert _state(db_session, tenant_id, broken.id) == ReservationState.RESERVED
    assert _state(db_session, tenant_id, items[2].id) == ReservationState.NONE


def test_a_second_run_releases_nothing_and_emits_nothing(db_session, backfilled):
    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    reserve(db_session, tenant_id=tenant_id, stock_item_id=item.id, contract_id=uuid.uuid4(), idempotency_key="k-3")

    first = release_orphaned_reservations(db_session, now=_later())
    second = release_orphaned_reservations(db_session, now=_later())

    assert first.released == [item.id] and second.released == [] and second.failed == []
    released_events = db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.event_type == "inventory.stock_item.released", OutboxMessage.aggregate_id == item.id
        )
    ).all()
    assert len(released_events) == 1


def test_a_reservation_changed_since_the_read_is_skipped(db_session, monkeypatch, backfilled):
    """Released (or made again under a new id) between the sweep's read and
    its release: the release finds no such reservation and leaves the item."""

    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    reserve(db_session, tenant_id=tenant_id, stock_item_id=item.id, contract_id=uuid.uuid4(), idempotency_key="k-4")

    real_list = reservation_sweep._list_reservations

    def list_then_rereserve(db):
        listed = real_list(db)
        reservation_sweep.release(
            db_session, tenant_id=tenant_id, reservation_id=listed[0].reservation_id, idempotency_key="k-4-r"
        )
        reserve(db_session, tenant_id=tenant_id, stock_item_id=item.id, contract_id=uuid.uuid4(), idempotency_key="k-5")
        return listed

    monkeypatch.setattr(reservation_sweep, "_list_reservations", list_then_rereserve)
    result = release_orphaned_reservations(db_session, now=_later())

    assert result.released == [] and result.changed == 1
    assert _state(db_session, tenant_id, item.id) == ReservationState.RESERVED


# --- ADR-131 / ADR-047: Stock reads no Sales row; each release commits alone ------------

_WRITES_STOCK_ITEM = re.compile(r"^\s*UPDATE\s+stock_item\b", re.IGNORECASE)
_READS_SALES_CONTRACT = re.compile(r"\bsales_contract\b", re.IGNORECASE)


def test_the_sweep_reads_no_sales_row_and_commits_each_release_alone(db_session, engine, backfilled):
    """Every statement the sweep runs, grouped by the database transaction it
    ran in: none names a Sales table (KAN-630), and each release is a
    transaction of its own."""

    tenant_id = uuid.uuid4()
    cancelled_item, missing_item, kept_item = (_item(db_session, tenant_id, label=n) for n in ("A", "B", "C"))
    cancelled = _confirmed(db_session, engine, tenant_id, cancelled_item)
    reserve(
        db_session, tenant_id=tenant_id, stock_item_id=missing_item.id, contract_id=uuid.uuid4(),
        idempotency_key="k-6",
    )
    _confirmed(db_session, engine, tenant_id, kept_item)
    feed_projection(db_session)
    _projection_learns(db_session, cancelled, ProjectedContractStatus.CANCELLED)
    db_session.close()

    transactions: list[list[str]] = []
    open_by_connection: dict[object, list[str]] = {}

    def on_begin(conn):
        open_by_connection[conn] = []
        transactions.append(open_by_connection[conn])

    def on_end(conn):
        open_by_connection.pop(conn, None)

    def on_execute(conn, cursor, statement, parameters, context, executemany):
        if conn not in open_by_connection:
            on_begin(conn)
        open_by_connection[conn].append(statement)

    listeners = [("begin", on_begin), ("commit", on_end), ("rollback", on_end), ("before_cursor_execute", on_execute)]
    for name, fn in listeners:
        event.listen(engine, name, fn)
    try:
        result = release_orphaned_reservations(db_session, now=_later())
    finally:
        for name, fn in listeners:
            event.remove(engine, name, fn)

    assert sorted(result.released) == sorted([cancelled_item.id, missing_item.id]) and result.kept_signed == 1

    def writes(tx):
        return any(_WRITES_STOCK_ITEM.search(s) for s in tx)

    assert len([tx for tx in transactions if writes(tx)]) == 2, "each release commits on its own"
    assert not [s for tx in transactions for s in tx if _READS_SALES_CONTRACT.search(s)]


# --- the daily job ---------------------------------------------------------------------


@pytest.fixture
def _clean_registry():
    _REGISTRY.clear()
    yield
    _REGISTRY.clear()


def test_the_worker_registers_the_sweep_after_reconciliation(_clean_registry):
    """By name, so deleting the registration fails the build. After
    reconciliation, which records a reservation's missing contract before
    the sweep releases it."""

    worker.register_daily_jobs()
    names = registered_job_names()

    assert _JOB_NAME in names
    assert names.index("reconciliation.run_all") < names.index(_JOB_NAME)


def _aged(db_session, item) -> None:
    """The job judges by the clock: this reservation is older than the margin."""

    held = get_stock_item_or_404(db_session, item.tenant_id, item.id)
    held.updated_at = utcnow() - PENDING_MARGIN - dt.timedelta(minutes=5)
    db_session.commit()


def test_the_daily_job_records_its_counts(db_session, engine, caplog, backfilled):
    """In the message text, so the counts read the same in any log format
    (and as `extra` fields in the worker's JSON lines)."""

    tenant_id = uuid.uuid4()
    orphan = _item(db_session, tenant_id, label="Orphan")
    reserve(db_session, tenant_id=tenant_id, stock_item_id=orphan.id, contract_id=uuid.uuid4(), idempotency_key="k-7")
    _aged(db_session, orphan)
    _confirmed(db_session, engine, tenant_id, _item(db_session, tenant_id, label="Sold"))
    _pending_with_reservation(db_session, tenant_id, _item(db_session, tenant_id, label="Promised"))
    feed_projection(db_session)

    with caplog.at_level(logging.INFO, logger=daily_jobs.__name__):
        run_daily_reservation_sweep(db_session)

    [record] = [r for r in caplog.records if r.name == daily_jobs.__name__]
    assert record.levelno == logging.INFO
    assert record.getMessage() == (
        "inventory.reservation_sweep: released=1 kept_signed=1 kept_pending=1 kept_car_unknown=0 kept_recent=0 kept_unsynced=0 "
        "changed=0 failed=0"
    )


def test_a_failed_release_alarms_without_failing_the_job(db_session, caplog, monkeypatch, backfilled):
    """Logged at ERROR (the alarm) and returned normally: a raised error
    would re-run the whole sweep on every scheduler retry."""

    tenant_id = uuid.uuid4()
    item = _item(db_session, tenant_id)
    reserve(db_session, tenant_id=tenant_id, stock_item_id=item.id, contract_id=uuid.uuid4(), idempotency_key="k-8")
    _aged(db_session, item)

    def broken_release(db, **kwargs):
        raise RuntimeError("induced failure")

    monkeypatch.setattr(reservation_sweep, "release", broken_release)
    with caplog.at_level(logging.INFO, logger=daily_jobs.__name__):
        run_daily_reservation_sweep(db_session)

    [record] = [r for r in caplog.records if r.name == daily_jobs.__name__]
    assert record.levelno == logging.ERROR
    assert record.getMessage() == (
        "inventory.reservation_sweep: released=0 kept_signed=0 kept_pending=0 kept_car_unknown=0 kept_recent=0 kept_unsynced=0 "
        f"changed=0 failed=1 failed_stock_item_ids={item.id}"
    )
    assert _state(db_session, tenant_id, item.id) == ReservationState.RESERVED


# --- the projection's reads ------------------------------------------------------------


def test_the_projection_is_read_in_chunks(db_session, engine, monkeypatch):
    """More contracts than one query binds: every one is still answered, and
    an unknown id is simply absent."""

    tenant_id = uuid.uuid4()
    contracts = [_confirmed(db_session, engine, tenant_id, _item(db_session, tenant_id, label=f"C{n}")) for n in range(5)]
    monkeypatch.setattr(projection, "_CHUNK", 2)
    ids = [c.id for c in contracts] + [uuid.uuid4()]

    assert projection.contracts_with_unapplied_facts(db_session, tenant_id=tenant_id, contract_ids=ids) == {
        c.id for c in contracts
    }
    feed_projection(db_session)

    assert projection.contract_statuses(db_session, tenant_id=tenant_id, contract_ids=ids) == {
        c.id: ProjectedContractStatus.CONFIRMED for c in contracts
    }
    assert projection.contracts_with_unapplied_facts(db_session, tenant_id=tenant_id, contract_ids=ids) == set()


# --- KAN-1062: a confirmation retried between the sweep's read and its release ------------


def _orphaned_pending(db_session, tenant_id):
    """A pending contract holding a car since before the margin, while the
    projection says it names another one (KAN-1587)."""

    item = _item(db_session, tenant_id)
    group_id = uuid.uuid4()
    contract = _contract_for(db_session, tenant_id, item, group_id)
    state_named_car(db_session, tenant_id=tenant_id, contract_id=contract.id, stock_item_id=uuid.uuid4())
    reserve_for_contract(
        db_session, tenant_id=tenant_id, stock_item_id=item.id, contract_id=contract.id,
        idempotency_key=f"sales.contract.confirm:{contract.id}",
    )
    held = get_stock_item_or_404(db_session, tenant_id, item.id)
    held.updated_at = utcnow() - PENDING_MARGIN - dt.timedelta(minutes=5)
    db_session.commit()
    feed_projection(db_session)  # the projection says pending, on another car
    return item, contract, group_id


def _between_read_and_release(monkeypatch, step, at="contract_statuses"):
    """Runs `step` once, after the sweep's step-2 read `at` and before its first release."""

    real = getattr(reservation_sweep, at)
    done = []

    def statuses_then_step(db, **kwargs):
        answer = real(db, **kwargs)
        if not done:
            done.append(True)
            step()
        return answer

    monkeypatch.setattr(reservation_sweep, at, statuses_then_step)
    return done


def test_a_confirmation_retried_after_the_sweeps_read_keeps_its_car(db_session, engine, monkeypatch, backfilled):
    """KAN-1062: the sweep read PENDING past the margin; the seller's retry
    then confirmed (its reservation replayed, CONFIRMED and its fact
    committed). Releasing the reservation id step 1 read would leave a signed
    contract without its car. The release judges again under the item lock."""

    tenant_id = uuid.uuid4()
    item, contract, group_id = _orphaned_pending(db_session, tenant_id)

    def seller_retries():
        with Session(bind=engine, autoflush=False, expire_on_commit=False) as sales_db:
            retried = sales_db.get(type(contract), contract.id)
            _confirm(sales_db, engine, retried, group_id)

    ran = _between_read_and_release(monkeypatch, seller_retries)
    result = release_orphaned_reservations(db_session)

    assert ran == [True]
    assert result.released == [] and result.kept_unsynced == 1
    assert _state(db_session, tenant_id, item.id) == ReservationState.RESERVED
    db_session.expire_all()
    assert get_stock_item_or_404(db_session, tenant_id, item.id).reserved_by_contract_id == contract.id


def test_a_replayed_reservation_restarts_the_margin_before_the_contract_commits(
    db_session, engine, monkeypatch, backfilled
):
    """KAN-1062: the narrower window — the retry's reservation replay has
    committed, its CONFIRMED commit has not. Nothing about the contract has
    changed yet; the replay touching the item (the margin's clock) is what
    keeps the car until the contract commits."""

    tenant_id = uuid.uuid4()
    item, contract, _ = _orphaned_pending(db_session, tenant_id)

    def replay_only():
        with Session(bind=engine, autoflush=False, expire_on_commit=False) as sales_db:
            reserve_for_contract(
                sales_db, tenant_id=tenant_id, stock_item_id=item.id, contract_id=contract.id,
                idempotency_key=f"sales.contract.confirm:{contract.id}",
            )

    ran = _between_read_and_release(monkeypatch, replay_only)
    result = release_orphaned_reservations(db_session)

    assert ran == [True]
    assert result.released == [] and result.kept_recent == 1
    assert _state(db_session, tenant_id, item.id) == ReservationState.RESERVED


@pytest.mark.parametrize("applied", [False, True], ids=["in_flight", "applied"])
def test_a_contract_moved_to_the_car_after_the_sweeps_read_keeps_it(db_session, engine, monkeypatch, applied, backfilled):
    """KAN-1587: the sweep read «names another car»; the seller's change to this
    very car was committed since. Judged again under the item lock: kept."""

    tenant_id = uuid.uuid4()
    item, contract, _ = _orphaned_pending(db_session, tenant_id)

    def seller_chooses_this_car():
        with Session(bind=engine, autoflush=False, expire_on_commit=False) as sales_db:
            state_named_car(sales_db, tenant_id=tenant_id, contract_id=contract.id, stock_item_id=item.id)
            if applied:
                feed_projection(sales_db)

    ran = _between_read_and_release(monkeypatch, seller_chooses_this_car, at="named_cars")
    result = release_orphaned_reservations(db_session)

    assert ran == [True]
    assert result.released == [] and (result.kept_pending, result.kept_unsynced) == ((1, 0) if applied else (0, 1))
    assert _state(db_session, tenant_id, item.id) == ReservationState.RESERVED


def test_an_orphan_nobody_retried_is_still_released_after_the_recheck(db_session, monkeypatch, backfilled):
    """The re-check under the lock changes nothing for a real orphan."""

    tenant_id = uuid.uuid4()
    item, _, _ = _orphaned_pending(db_session, tenant_id)

    result = release_orphaned_reservations(db_session)

    assert result.released == [item.id]
    assert _state(db_session, tenant_id, item.id) == ReservationState.NONE
