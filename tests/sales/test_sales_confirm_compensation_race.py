"""KAN-192, KAN-1588: two requests of one contract at once. A pending contract's change of car
reserves the new car, fails its own commit, ends its transaction (which releases the contract's row
lock) and then gives the car back; the second request takes the lock in that gap, is handed the same
reservation (reserve_for_contract is idempotent by item and contract) and commits with it. The first
one's compensation must not then release it: a contract on a car that is no longer reserved is the
double sale ADR-054's reservation axis exists to prevent. Two confirmations meet in the same gap over
the trade-in's valuation: the failed one never takes «used» back from under the signature of the
other. And a confirmation Stock refuses answers at once, whoever waits for the contract.

Row-lock interleaving needs Postgres; SQLite has no row locks.
"""

import os
import threading
import time
import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

import app.sales.services.contract as contract_module
import app.sales.services.contract_reservation as reservation_module
from app.core.errors import ConflictError
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import ReservationState, StockItem
from app.inventory.public import release
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.schemas.contract import ContractUpdate
from app.sales.services.contract import confirm_contract, get_contract_or_404, update_contract
from app.valuation.services.valuation import derive_status
from tests.race_support import LOCK_WAIT_SECONDS
from tests.sales.test_sales_contract_edit import (
    _contact_born_contract,
    _edit,
    _token,
    app_sessions_on_the_test_engine,  # noqa: F401 — fixture, used by name below
)
from tests.sales.test_sales_lifecycle_reservation import _dealership
from tests.sales.test_sales_offer_refinements import _stock_item
from tests.sales.test_sales_trade_in_valuation_use import _reload_valuation, _trade_in_contract, _valuation

pytestmark = pytest.mark.skipif(
    not os.environ.get("DMS_TEST_DATABASE_URL"), reason="row-lock interleaving needs Postgres"
)


def _blocked_on_a_lock_or_done(engine, other: threading.Thread, timeout: float = LOCK_WAIT_SECONDS) -> str:
    """'blocked' once some backend of this database waits on a lock, 'done'
    if `other` finished first, 'timeout' otherwise."""

    deadline = time.monotonic() + timeout
    with engine.connect() as conn:
        while time.monotonic() < deadline:
            if not other.is_alive():
                return "done"
            waiting = conn.execute(
                text("SELECT count(*) FROM pg_stat_activity "
                     "WHERE datname = current_database() AND wait_event_type = 'Lock'")
            ).scalar_one()
            conn.rollback()
            if waiting:
                return "blocked"
            time.sleep(0.05)
    return "timeout"


class _Change:
    """A pending contract without a car, and two requests that both give it this one."""

    def __init__(self, db_session, engine):
        self.dealership_id, self.group_id = _dealership(db_session).id, uuid.uuid4()
        item = _stock_item(db_session, self.dealership_id, with_option=False)
        self.item_id, self.label = item.id, item.vehicle_label
        self.contract_id = _contact_born_contract(db_session, self.dealership_id, self.group_id).id
        self.factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
        self.answer: dict[str, object] = {}
        self.second_holds_the_lock = threading.Event()
        self.second = threading.Thread(target=self._second)

    def name_the_car(self, session, session_factory, *, locked=lambda: None) -> SalesContract:
        held = get_contract_or_404(session, self.dealership_id, self.contract_id, for_update=True)
        locked()
        return update_contract(
            session, contract=held, group_id=self.group_id, actor_id=uuid.uuid4(), session_factory=session_factory,
            data=ContractUpdate(vehicle_source="stock", stock_item_id=self.item_id, vehicle_label=self.label),
        )

    def _second(self) -> None:
        session = self.factory()
        try:
            self.answer["status"] = self.name_the_car(
                session, lambda: self.factory(), locked=self.second_holds_the_lock.set
            ).status
        except BaseException as exc:  # noqa: BLE001 — asserted below, never swallowed
            self.answer["error"] = exc
        finally:
            session.close()

    def is_reserved_for_the_contract(self, db_session) -> None:
        assert not self.second.is_alive()
        assert "error" not in self.answer, self.answer.get("error")
        assert self.answer["status"] == ContractStatus.PENDING
        db_session.expire_all()
        contract = db_session.get(SalesContract, self.contract_id)
        car = db_session.get(StockItem, self.item_id)
        assert contract.stock_item_id == self.item_id and contract.reservation_id is not None
        assert car.reservation_state == ReservationState.RESERVED
        assert car.reserved_by_contract_id == self.contract_id
        assert car.active_reservation_id == contract.reservation_id


def test_a_failed_change_never_gives_back_the_car_a_concurrent_one_committed(db_session, engine):
    change = _Change(db_session, engine)
    seen: list[str] = []
    real_release = reservation_module.release

    def release_after_letting_the_second_run(*args, **kwargs):
        if change.second.ident is None:
            change.second.start()
            seen.append(_blocked_on_a_lock_or_done(engine, change.second))
        return real_release(*args, **kwargs)

    first = change.factory()
    try:
        with (
            patch.object(first, "commit", side_effect=RuntimeError("the first change's commit fails")),
            patch.object(reservation_module, "release", side_effect=release_after_letting_the_second_run),
        ):
            with pytest.raises(RuntimeError, match="the first change's commit fails"):
                change.name_the_car(first, lambda: change.factory())
            change.second.join(LOCK_WAIT_SECONDS)
    finally:
        first.close()

    change.is_reserved_for_the_contract(db_session)
    # The second change waited on the contract's lock, held by the compensation, instead of
    # committing in between.
    assert seen == ["blocked"]


def test_a_change_queued_behind_a_failing_one_commits_and_the_compensation_undoes_nothing(db_session, engine):
    """The likelier order: the second change already waits on the contract's row lock when the first
    one fails its commit. The first one's rollback hands the lock to the second, which is given the
    same reservation and commits with it. The compensation then waits for the lock, finds that the
    contract names the car and releases nothing."""

    change = _Change(db_session, engine)
    first_sessions: list[object] = []
    seen: list[str] = []
    released: list[object] = []
    real_release = reservation_module.release

    def first_session_factory():
        # The first change's sessions: its reservation, then the compensation's guard. The guard
        # waits until the second change holds the contract's lock, so the order the test is about
        # never depends on which waiter Postgres wakes first.
        first_sessions.append(None)
        if len(first_sessions) >= 2:
            assert change.second_holds_the_lock.wait(LOCK_WAIT_SECONDS), "the second never took the contract's lock"
        return change.factory()

    def commit_failing_once_the_second_waits():
        change.second.start()
        seen.append(_blocked_on_a_lock_or_done(engine, change.second))
        raise RuntimeError("the first change's commit fails")

    def recording_release(*args, **kwargs):
        released.append(kwargs.get("reservation_id"))
        return real_release(*args, **kwargs)

    first = change.factory()
    try:
        with (
            patch.object(first, "commit", side_effect=commit_failing_once_the_second_waits),
            patch.object(reservation_module, "release", side_effect=recording_release),
        ):
            with pytest.raises(RuntimeError, match="the first change's commit fails"):
                change.name_the_car(first, first_session_factory)
            change.second.join(LOCK_WAIT_SECONDS)
    finally:
        change.second_holds_the_lock.set()
        first.close()

    assert seen == ["blocked"]  # the second change was queued on the lock before the first failed
    assert released == []  # the compensation found the contract on this car and undid nothing
    change.is_reserved_for_the_contract(db_session)


def test_a_failed_confirmation_never_reverts_used_under_the_signature_of_a_concurrent_one(db_session, engine):
    """The first confirmation marks the valuation used and fails its commit; the second one, already
    waiting for the contract, signs it on that same valuation. Its own contract is no other signed
    one to `_revert_use`, so only the check of `signed_at` under the lock keeps it «used»."""

    dealership_id, group_id = _dealership(db_session).id, uuid.uuid4()
    valuation_id = _valuation(db_session, dealership_id, group_id).id
    contract, _item = _trade_in_contract(
        db_session, dealership_id, group_id, _reload_valuation(db_session, valuation_id)
    )
    contract_id = contract.id
    db_session.commit()
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    second_holds_the_lock = threading.Event()
    answer: dict[str, object] = {}
    seen: list[str] = []

    def confirm(session, *, locked=lambda: None) -> SalesContract:
        held = get_contract_or_404(session, dealership_id, contract_id, for_update=True)
        locked()
        return confirm_contract(
            session, contract=held, group_id=group_id, actor_id=uuid.uuid4(), session_factory=lambda: factory()
        )

    def second_confirmation() -> None:
        session = factory()
        try:
            answer["status"] = confirm(session, locked=second_holds_the_lock.set).status
        except BaseException as exc:  # noqa: BLE001 — asserted below, never swallowed
            answer["error"] = exc
        finally:
            session.close()

    second = threading.Thread(target=second_confirmation)
    real_compensate = contract_module.compensate_confirmation

    def commit_failing_once_the_second_waits():
        second.start()
        seen.append(_blocked_on_a_lock_or_done(engine, second))
        raise RuntimeError("the first confirmation's commit fails")

    def compensate_once_the_second_holds_the_lock(*args, **kwargs):
        assert second_holds_the_lock.wait(LOCK_WAIT_SECONDS), "the second never took the contract's lock"
        return real_compensate(*args, **kwargs)

    first = factory()
    try:
        with (
            patch.object(first, "commit", side_effect=commit_failing_once_the_second_waits),
            patch.object(
                contract_module, "compensate_confirmation", side_effect=compensate_once_the_second_holds_the_lock
            ),
        ):
            with pytest.raises(RuntimeError, match="the first confirmation's commit fails"):
                confirm(first)
            second.join(LOCK_WAIT_SECONDS)
    finally:
        second_holds_the_lock.set()
        first.close()

    assert not second.is_alive()
    assert "error" not in answer, answer.get("error")
    assert (seen, answer["status"]) == (["blocked"], ContractStatus.CONFIRMED)
    assert derive_status(_reload_valuation(db_session, valuation_id)) == "used"
    reverted = db_session.query(OutboxMessage).filter_by(
        aggregate_id=valuation_id, event_type="valuation.valuation.use_reverted"
    )
    assert reverted.count() == 0


def _stock_contract(db_session):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    item = _stock_item(db_session, dealership.id, with_option=False)
    contract = _edit(
        db_session, _contact_born_contract(db_session, dealership.id, group_id),
        vehicle_source="stock", stock_item_id=item.id, vehicle_label=item.vehicle_label,
    )
    return dealership.id, group_id, contract, item.id


@pytest.mark.usefixtures("app_sessions_on_the_test_engine")
def test_a_refused_reservation_through_the_route_answers_at_once(client, db_session):
    """The route holds the contract's row lock; the compensation takes it on
    a session of its own. So the reserve-refusal path ends the request's
    transaction before compensating — without that, the compensation waited
    on its own request's lock for ever (Postgres cannot see that wait as a
    deadlock) and the request never answered."""

    dealership_id, group_id, contract, _item_id = _stock_contract(db_session)
    headers = {**_token(dealership_id, group_id), "If-Match": str(contract.version)}
    result: dict[str, object] = {}

    def refused(*args, **kwargs):
        raise ConflictError("Reservation refused.", details={"reason": "already_reserved"})

    def confirm() -> None:
        result["response"] = client.post(f"/v1/sales/contracts/{contract.id}/confirm", headers=headers)

    with patch.object(reservation_module, "reserve_for_contract", side_effect=refused):
        sender = threading.Thread(target=confirm, daemon=True)
        sender.start()
        sender.join(LOCK_WAIT_SECONDS)

    assert not sender.is_alive(), "the confirmation hung on its own contract lock"
    response = result["response"]
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["reason"] == "already_reserved"
    db_session.expire_all()
    assert db_session.get(SalesContract, contract.id).status == ContractStatus.PENDING


@pytest.mark.usefixtures("app_sessions_on_the_test_engine")
def test_two_confirmations_of_a_car_held_elsewhere_are_both_refused_promptly(client, db_session, engine):
    """A double submit on a car another contract holds: the first request's
    reservation is refused while the second is queued on the contract's
    lock. The refused reservation still held the stock item's row lock, so
    compensating before ending it left the first request's guard waiting on
    the second (which held the contract and waited on the item) and the
    second waiting on the first — a wait Postgres cannot see, so both hung
    for ever. Both must answer 409."""

    from tests.sales.test_sales_lifecycle_reservation import _session_factory

    dealership_id, group_id, contract, item_id = _stock_contract(db_session)
    # The first contract lost its hold and another one took the car (KAN-1588: neither can happen
    # through Sales, whose contracts hold their car from their creation on).
    release(db_session, tenant_id=dealership_id, reservation_id=contract.reservation_id, idempotency_key="lost")
    holder = _edit(
        db_session, _contact_born_contract(db_session, dealership_id, group_id),
        vehicle_source="stock", stock_item_id=item_id, vehicle_label="VW Golf GTI",
    )
    confirm_contract(
        db_session, contract=holder, group_id=group_id, actor_id=uuid.uuid4(),
        session_factory=_session_factory(engine),
    )
    headers = {**_token(dealership_id, group_id), "If-Match": str(contract.version)}
    responses: dict[str, object] = {}

    def confirm(name: str) -> None:
        responses[name] = client.post(f"/v1/sales/contracts/{contract.id}/confirm", headers=headers)

    second = threading.Thread(target=confirm, args=("second",), daemon=True)
    seen: list[str] = []
    real_reserve = reservation_module.reserve_for_contract

    def reserve_once_the_second_is_queued(*args, **kwargs):
        if second.ident is None:
            second.start()
            seen.append(_blocked_on_a_lock_or_done(engine, second))
        return real_reserve(*args, **kwargs)

    with patch.object(reservation_module, "reserve_for_contract", side_effect=reserve_once_the_second_is_queued):
        first = threading.Thread(target=confirm, args=("first",), daemon=True)
        first.start()
        first.join(LOCK_WAIT_SECONDS)
        if second.ident is not None:
            second.join(LOCK_WAIT_SECONDS)

    assert seen == ["blocked"]  # the second request was queued on the contract's lock
    assert not first.is_alive() and not second.is_alive(), "the two confirmations hung on each other"
    assert responses["first"].status_code == 409, responses["first"].text
    assert responses["second"].status_code == 409, responses["second"].text
    db_session.expire_all()
    assert db_session.get(SalesContract, contract.id).status == ContractStatus.PENDING
    car = db_session.get(StockItem, item_id)
    assert car.active_reservation_id == db_session.get(SalesContract, holder.id).reservation_id
