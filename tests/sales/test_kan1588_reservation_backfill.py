"""KAN-1588 (ADR-420 (8)) — the pending contracts from before it ask for their stock car, once and
again; the nightly checks name an open contract that holds none; Bestand and the website say that the
car of an unsigned contract is reserved.
"""

import threading
import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.core.auth import AccessRole
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import find_orphans, find_rows_in_state
from app.inventory.consumers import handle_sales_contract_cancelled_message, handle_sales_contract_fact_message
from app.inventory.models.stock_item import StockItem
from app.inventory.public import release
from app.inventory.services import website_listing
from app.reporting.consumers import handle_website_listing_changed_message
from app.reporting.public import list_public_stock
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.reconciliation import CHECKS as SALES_CHECKS
from app.sales.services import contract_reservation, reservation_backfill
from app.sales.services.reservation_backfill import FAILED, RESERVED, reserve_waiting
from scripts import backfill_pending_contract_reservations as job
from tests.platform.test_dealership import _bearer, _token
from tests.race_support import LOCK_WAIT_SECONDS
from tests.sales.contract_support import from_before_the_rule
from tests.sales.test_kan1588_contract_reservation import _VEHICLE_CHANGED, _Desk
from tests.website_listing_support import ready_item, website_ready_dealership

_HOLDS_NONE = "open sales_contract on a stock car holds no reservation"


@pytest.fixture()
def desk(db_session, engine) -> _Desk:
    return _Desk(db_session, engine)


def _from_before(desk: _Desk, contract: SalesContract) -> uuid.UUID:
    return from_before_the_rule(desk.db, contract).id


def _state(desk: _Desk, contract_id: uuid.UUID) -> tuple[ContractStatus, uuid.UUID | None, int]:
    with desk.factory() as fresh:
        row = fresh.get(SalesContract, contract_id)
        return row.status, row.reservation_id, row.version


def _stock_reads(desk: _Desk, contract_id: uuid.UUID, event_type: str, handler) -> None:
    """Stock's worker reads the contract's one fact of that type."""

    with desk.factory() as worker:
        fact = OutboxMessage.aggregate_id == contract_id, OutboxMessage.event_type == event_type
        handler(worker, worker.scalars(select(OutboxMessage).where(*fact)).one())
        worker.commit()


def _found(desk: _Desk, checks, label: str) -> set[uuid.UUID]:
    [check] = [check for check in checks if check.label == label]
    with desk.factory() as fresh:
        return {row for row, _ in find_rows_in_state(fresh, check)}


# --- criterion 9: the job ---------------------------------------------------------------------------


def test_a_contract_from_before_gets_its_car_and_a_second_run_changes_nothing(desk):
    car = desk.car()
    contract = desk.contract_on(car)
    contract_id = _from_before(desk, contract)
    version = _state(desk, contract_id)[2]

    assert reserve_waiting(desk.factory) == {RESERVED: 1}

    assert desk.holder(car) == contract_id
    after = _state(desk, contract_id)
    assert after == (ContractStatus.PENDING, desk.reservation(car), version), "an open screen stays valid"
    [fact] = desk.payloads(contract, _VEHICLE_CHANGED)
    assert (fact["contractId"], fact["previousStockItemId"], fact["stockItemId"]) == (str(contract_id), None, str(car.id))

    assert reserve_waiting(desk.factory) == {}
    assert _state(desk, contract_id) == after
    assert len(desk.payloads(contract, _VEHICLE_CHANGED)) == 1


def test_of_two_contracts_on_one_car_the_older_gets_it_every_time(desk):
    car = desk.car()
    older = desk.contract_on(car)
    older_id = _from_before(desk, older)
    younger = desk.contract_on(car)
    younger_id = _from_before(desk, younger)

    for expected in ({RESERVED: 1, "vehicle_reserved": 1}, {"vehicle_reserved": 1}):
        assert reserve_waiting(desk.factory) == expected
        assert desk.holder(car) == older_id
        assert _state(desk, younger_id)[:2] == (ContractStatus.PENDING, None)
    assert desk.payloads(younger, _VEHICLE_CHANGED) == []


def test_it_asks_for_nothing_but_an_unsigned_contracts_stock_car(desk):
    held, cancelled = desk.contract_on(desk.car()), desk.contract_on(desk.car())
    signed_id = _from_before(desk, desk.confirm(desk.contract_on(desk.car())))
    _from_before(desk, cancelled)
    cancelled_id = desk.cancel(cancelled).id
    without_id = desk.contract_without_car().id

    assert reserve_waiting(desk.factory) == {}

    assert _state(desk, held.id)[1] is not None
    assert _state(desk, cancelled_id)[1] is None
    assert _state(desk, signed_id)[:2] == (ContractStatus.CONFIRMED, None)
    assert _state(desk, without_id)[1] is None


def test_one_that_fails_is_counted_and_the_next_one_still_gets_its_car(desk):
    first_id = _from_before(desk, desk.contract_on(desk.car()))
    second_car = desk.car()
    second_id = _from_before(desk, desk.contract_on(second_car))
    take = contract_reservation.take

    def fails_for_the_first(session_factory, *, contract):
        if contract.id == first_id:
            raise RuntimeError("boom")
        return take(session_factory, contract=contract)

    with patch.object(contract_reservation, "take", fails_for_the_first):
        assert reserve_waiting(desk.factory) == {FAILED: 1, RESERVED: 1}

    assert desk.holder(second_car) == second_id
    assert reserve_waiting(desk.factory) == {RESERVED: 1}


def test_a_run_cut_off_after_stock_reserved_is_finished_by_the_next_one(desk):
    car = desk.car()
    contract_id = _from_before(desk, desk.contract_on(car))

    with patch.object(reservation_backfill, "publish", side_effect=RuntimeError("cut off before Sales commits")):
        assert reserve_waiting(desk.factory) == {FAILED: 1}
    held = desk.reservation(car)
    assert (desk.holder(car), _state(desk, contract_id)[1]) == (contract_id, None)
    assert held is not None

    assert reserve_waiting(desk.factory) == {RESERVED: 1}
    assert _state(desk, contract_id)[1] == held == desk.reservation(car)


def test_two_runs_at_the_same_moment_reserve_once(desk):
    car = desk.car()
    contract = desk.contract_on(car)
    contract_id = _from_before(desk, contract)
    both_have_the_list = threading.Barrier(2, timeout=LOCK_WAIT_SECONDS)
    waiting = reservation_backfill.waiting
    counted: list[dict[str, int]] = []

    def read_together(db):
        ids = waiting(db)
        both_have_the_list.wait()
        return ids

    with patch.object(reservation_backfill, "waiting", read_together):
        runs = [threading.Thread(target=lambda: counted.append(reserve_waiting(desk.factory))) for _ in range(2)]
        for run in runs:
            run.start()
        for run in runs:
            run.join(LOCK_WAIT_SECONDS)

    assert sorted(counted, key=len) == [{}, {RESERVED: 1}]
    assert desk.holder(car) == contract_id
    assert len(desk.payloads(contract, _VEHICLE_CHANGED)) == 1


def test_one_run_is_one_correlation_id(desk):
    contracts = [_from_before(desk, desk.contract_on(desk.car())) for _ in range(2)]

    assert reserve_waiting(desk.factory) == {RESERVED: 2}

    with desk.factory() as fresh:
        ids = fresh.scalars(
            select(OutboxMessage.correlation_id).where(
                OutboxMessage.aggregate_id.in_(contracts), OutboxMessage.event_type == _VEHICLE_CHANGED
            )
        ).all()
    assert (len(ids), len(set(ids))) == (2, 1)


def test_the_script_writes_only_with_commit_and_names_no_contract(desk, monkeypatch, capsys):
    monkeypatch.setattr(job, "SessionLocal", desk.factory)
    car = desk.car()
    contract_id = _from_before(desk, desk.contract_on(car))

    assert job.main([]) == 1
    dry = capsys.readouterr().out
    assert "would ask Stock: 1" in dry
    assert desk.holder(car) is None

    assert job.main(["--commit"]) == 0
    done = capsys.readouterr().out
    assert "reserved: 1" in done
    assert "vehicle_reserved: 0" in done
    assert str(contract_id) not in dry + done
    assert desk.holder(car) == contract_id
    assert job.main([]) == 0


# --- criterion 10: the nightly checks -----------------------------------------------------------------


def test_an_open_contract_that_holds_no_car_is_named(desk):
    held, signed = desk.contract_on(desk.car()), desk.confirm(desk.contract_on(desk.car()))
    without = desk.contract_without_car()
    assert _found(desk, SALES_CHECKS, _HOLDS_NONE).isdisjoint({held.id, signed.id, without.id})

    waiting_id, signed_id = _from_before(desk, held), _from_before(desk, signed)
    cancelled = desk.contract_on(desk.car())
    _from_before(desk, cancelled)
    cancelled_id = desk.cancel(cancelled).id

    found = _found(desk, SALES_CHECKS, _HOLDS_NONE)
    assert {waiting_id, signed_id} <= found
    assert cancelled_id not in found


def test_an_unsigned_contract_whose_hold_stock_no_longer_has_is_named(desk):
    contract = desk.contract_on(desk.car())
    label = "sales_contract.reservation_id -> stock_item.active_reservation_id"
    assert contract.id not in _dangling(desk, label)

    with desk.factory() as side:
        release(side, tenant_id=desk.tenant_id, reservation_id=contract.reservation_id, idempotency_key="lost")

    assert contract.id in _dangling(desk, label)


def test_a_cancellation_read_during_the_reopening_frees_the_car_and_the_contract_is_named(desk):
    """Stock holds the car a moment before Sales commits the reopening. The earlier life's cancellation,
    read by Stock in that moment, frees it: the nightly check names the contract, and the confirmation
    asks again. Read a moment later it touches nothing: the reopening is in the outbox by then."""

    car = desk.car()
    contract = desk.cancel(desk.contract_on(car))
    contract_id = contract.id
    label = "sales_contract.reservation_id -> stock_item.active_reservation_id"
    take = contract_reservation.take

    def stock_reads_the_cancellation() -> None:
        _stock_reads(desk, contract_id, "sales.contract.cancelled", handle_sales_contract_cancelled_message)

    def take_and_be_overtaken(session_factory, *, contract):
        hold = take(session_factory, contract=contract)
        assert desk.holder(car) == contract_id
        stock_reads_the_cancellation()
        return hold

    with patch.object(contract_reservation, "take", take_and_be_overtaken):
        reopened = desk.reopen(contract)

    assert (reopened.status, desk.holder(car)) == (ContractStatus.PENDING, None)
    assert contract_id in _dangling(desk, label)

    signed = desk.confirm(reopened)
    assert (signed.reservation_id, desk.holder(car)) == (desk.reservation(car), contract_id)
    assert contract_id not in _dangling(desk, label)
    stock_reads_the_cancellation()
    assert desk.holder(car) == contract_id


def _dangling(desk: _Desk, label: str) -> set[uuid.UUID]:
    [check] = [check for check in SALES_CHECKS if check.label == label]
    with desk.factory() as fresh:
        return {row for row, _ in find_orphans(fresh, check)}


# --- criterion 11: what Bestand and the website say -----------------------------------------------------


def _bestand(client, desk: _Desk, car: StockItem) -> dict:
    read = client.get(f"/v1/inventory/stock-items/{car.id}", headers=_bearer(_token(AccessRole.SALES, desk.tenant_id)))
    assert read.status_code == 200, read.text
    return read.json()


def _website_says_reserved(desk: _Desk, car: StockItem) -> bool:
    messages = desk.db.scalars(
        select(OutboxMessage)
        .where(OutboxMessage.event_type == website_listing.EVENT_TYPE, OutboxMessage.aggregate_id == car.id)
        .order_by(OutboxMessage.created_at, OutboxMessage.id)
    ).all()
    for message in messages:
        handle_website_listing_changed_message(desk.db, message)
    desk.db.commit()
    [listed] = [row for row in list_public_stock(desk.db, dealership_id=desk.tenant_id) if row.stock_item_id == car.id]
    return listed.listing["reserved"]


def test_bestand_and_the_website_say_reserved_while_the_contract_is_open(client, desk):
    dealership = website_ready_dealership(desk.db)
    desk.tenant_id = dealership.id
    car = ready_item(desk.db, dealership)
    website_listing.list_on_website(desk.db, item=car, actor_id=uuid.uuid4())
    desk.db.commit()
    assert _bestand(client, desk, car)["reservationState"] == "none"
    assert _website_says_reserved(desk, car) is False

    contract = desk.contract_on(car)
    number = contract.contract_number
    _stock_reads(desk, contract.id, "sales.contract.created", handle_sales_contract_fact_message)
    read = _bestand(client, desk, car)
    assert (read["reservationState"], read["reservedByContractId"]) == ("reserved", str(contract.id))
    assert read["reservedByContractNumber"] == number
    assert _website_says_reserved(desk, car) is True

    desk.cancel(contract)
    assert _bestand(client, desk, car)["reservationState"] == "none"
    assert _website_says_reserved(desk, car) is False
