"""KAN-1588 (ADR-420; Anto, 2026-12-24) — a contract holds its stock car from its creation on.

Creation, a pending contract's change of car and «Wieder öffnen» reserve it before Sales commits, on a
session of their own (ADR-047); a car another contract holds refuses the write and leaves nothing behind;
the change, the cancellation and a failed commit give the car back. A confirmation that fails keeps it.
"""

import threading
import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.core.base import utcnow
from app.core.errors import ConflictError
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import ReservationState, StockItem
from app.inventory.public import release, reserve_for_contract
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.schemas.contract import ContractUpdate
from app.sales.services import contract as contract_module
from app.sales.services import contract_reopen as reopen_module
from app.sales.services.contract import cancel_contract, confirm_contract, create_contract, update_contract
from app.sales.services.contract_reopen import reopen_contract
from tests.race_support import LOCK_WAIT_SECONDS
from tests.sales.test_sales_contract_edit import _contact_born_contract
from tests.sales.test_sales_lifecycle_reservation import _contact, _dealership, _session_factory
from tests.sales.test_sales_offer_refinements import _stock_item

_CREATED = "sales.contract.created"
_VEHICLE_CHANGED = "sales.contract.vehicle_changed"


class _Desk:
    """One Betrieb, its cars and its contracts; every write on a real second session where Sales uses one."""

    def __init__(self, db, engine):
        self.db, self.factory = db, _session_factory(engine)
        self.tenant_id, self.group_id = _dealership(db).id, uuid.uuid4()

    def car(self) -> StockItem:
        return _stock_item(self.db, self.tenant_id, with_option=False)

    def contract_on(self, car: StockItem) -> SalesContract:
        return create_contract(
            self.db, tenant_id=self.tenant_id, offer=None, actor_id=uuid.uuid4(), group_id=self.group_id,
            contact_id=_contact(self.db, self.group_id).id, stock_item_id=car.id, vehicle_label=car.vehicle_label,
            session_factory=self.factory,
        )

    def contract_without_car(self) -> SalesContract:
        return _contact_born_contract(self.db, self.tenant_id, self.group_id)

    def name(self, contract: SalesContract, car: StockItem | None) -> SalesContract:
        fields = (
            {"vehicle_source": "stock", "stock_item_id": car.id, "vehicle_label": car.vehicle_label}
            if car is not None
            else {"vehicle_source": None, "stock_item_id": None, "vehicle_label": None}
        )
        return update_contract(
            self.db, contract=contract, group_id=self.group_id, data=ContractUpdate(**fields),
            actor_id=uuid.uuid4(), session_factory=self.factory,
        )

    def cancel(self, contract: SalesContract) -> SalesContract:
        return cancel_contract(
            self.db, contract=contract, reason="Kunde verzichtet.", actor_id=uuid.uuid4(), session_factory=self.factory
        )

    def reopen(self, contract: SalesContract) -> SalesContract:
        return reopen_contract(
            self.db, contract=contract, version_seen=contract.version, group_id=self.group_id,
            actor_id=uuid.uuid4(), session_factory=self.factory,
        )

    def confirm(self, contract: SalesContract) -> SalesContract:
        return confirm_contract(
            self.db, contract=contract, group_id=self.group_id, actor_id=uuid.uuid4(), session_factory=self.factory
        )

    def holder(self, car: StockItem) -> uuid.UUID | None:
        """The contract that holds the car, as committed."""

        with self.factory() as fresh:
            row = fresh.get(StockItem, car.id)
            assert (row.reservation_state == ReservationState.RESERVED) == (row.reserved_by_contract_id is not None)
            return row.reserved_by_contract_id

    def reservation(self, car: StockItem) -> uuid.UUID | None:
        with self.factory() as fresh:
            return fresh.get(StockItem, car.id).active_reservation_id

    def contracts(self) -> int:
        with self.factory() as fresh:
            return fresh.scalar(
                select(func.count()).select_from(SalesContract).where(SalesContract.tenant_id == self.tenant_id)
            )

    def payloads(self, contract: SalesContract, event_type: str) -> list[dict]:
        with self.factory() as fresh:
            return [
                row.payload
                for row in fresh.scalars(
                    select(OutboxMessage)
                    .where(OutboxMessage.aggregate_id == contract.id, OutboxMessage.event_type == event_type)
                    .order_by(OutboxMessage.occurred_at)
                )
            ]


@pytest.fixture()
def desk(db_session, engine) -> _Desk:
    return _Desk(db_session, engine)


def _refused_by(refusal: pytest.ExceptionInfo[ConflictError], holder_id: uuid.UUID, number: str) -> None:
    details = refusal.value.details
    assert details["reason"] == "vehicle_reserved"
    assert details["reservedByContractId"] == str(holder_id)
    assert details["reservedByContractNumber"] == number


# --- criterion 1, 2, 4, 5: creation ---------------------------------------------------------------


def test_a_contract_holds_its_car_from_its_creation_on(desk):
    car = desk.car()

    contract = desk.contract_on(car)

    assert contract.status == ContractStatus.PENDING
    assert desk.holder(car) == contract.id
    assert contract.reservation_id == desk.reservation(car) is not None
    [created] = desk.payloads(contract, _CREATED)
    assert created["stockItemId"] == str(car.id)


def test_a_contract_without_a_stock_car_reserves_nothing(desk):
    contract = desk.contract_without_car()

    assert contract.reservation_id is None
    [created] = desk.payloads(contract, _CREATED)
    assert created["stockItemId"] is None


def test_a_second_contract_on_the_car_is_refused_and_leaves_nothing(desk):
    car = desk.car()
    first = desk.contract_on(car)
    first_id, number, hold = first.id, first.contract_number, first.reservation_id

    with pytest.raises(ConflictError) as refusal:
        desk.contract_on(car)
    desk.db.rollback()

    _refused_by(refusal, first_id, number)
    assert desk.contracts() == 1
    assert (desk.holder(car), desk.reservation(car)) == (first_id, hold)
    # The refused one used no number up.
    after = desk.contract_on(desk.car()).contract_number
    assert int(after.rsplit("-", 1)[-1]) == int(number.rsplit("-", 1)[-1]) + 1


def test_no_contract_is_made_on_a_car_that_left_stock(desk):
    car = desk.car()
    car.left_stock_at = utcnow()
    desk.db.commit()

    with pytest.raises(ConflictError) as refusal:
        desk.contract_on(car)
    desk.db.rollback()

    assert refusal.value.details == {"reason": "vehicle_left_stock", "stockItemId": str(car.id)}
    assert desk.contracts() == 0 and desk.holder(car) is None


def test_two_sellers_at_the_same_moment_get_one_contract(desk, engine):
    car = desk.car()
    buyers = [_contact(desk.db, desk.group_id).id for _ in range(2)]
    car_id, label = car.id, car.vehicle_label
    desk.db.commit()
    own = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    start, outcomes = threading.Barrier(2), []

    def create(buyer: uuid.UUID) -> None:
        session = own()
        try:
            assert start.wait(LOCK_WAIT_SECONDS) in (0, 1)
            made = create_contract(
                session, tenant_id=desk.tenant_id, offer=None, actor_id=uuid.uuid4(), group_id=desk.group_id,
                contact_id=buyer, stock_item_id=car_id, vehicle_label=label, session_factory=lambda: own(),
            )
            outcomes.append(made.id)
        except Exception as refused:  # noqa: BLE001 — asserted below, never swallowed
            outcomes.append(refused)
        finally:
            session.close()

    sellers = [threading.Thread(target=create, args=(buyer,)) for buyer in buyers]
    for seller in sellers:
        seller.start()
    for seller in sellers:
        seller.join(LOCK_WAIT_SECONDS)
    assert not any(seller.is_alive() for seller in sellers)

    [made] = [o for o in outcomes if isinstance(o, uuid.UUID)]
    [refused] = [o for o in outcomes if not isinstance(o, uuid.UUID)]
    assert isinstance(refused, ConflictError) and refused.details["reason"] == "vehicle_reserved"
    assert refused.details["reservedByContractId"] == str(made)
    assert desk.contracts() == 1 and desk.holder(car) == made


def test_a_creation_whose_commit_fails_gives_the_car_back(desk):
    car = desk.car()

    with (
        patch.object(contract_module, "commit_carrying", side_effect=RuntimeError("boom")),
        pytest.raises(RuntimeError),
    ):
        desk.contract_on(car)

    assert desk.contracts() == 0
    assert desk.holder(car) is None


# --- criterion 3: a pending contract's car changes ------------------------------------------------


def test_the_car_a_pending_contract_is_given_is_held(desk):
    contract, car = desk.contract_without_car(), desk.car()

    contract = desk.name(contract, car)

    assert desk.holder(car) == contract.id
    assert contract.reservation_id == desk.reservation(car)
    [changed] = desk.payloads(contract, _VEHICLE_CHANGED)
    assert (changed["previousStockItemId"], changed["stockItemId"]) == (None, str(car.id))
    assert changed["contractId"] == str(contract.id) and changed["contractNumber"] == contract.contract_number
    assert changed["reopenCount"] == 0
    assert set(changed) == {"contractId", "contractNumber", "reopenCount", "previousStockItemId", "stockItemId"}


def test_another_car_is_held_and_the_first_one_is_free(desk):
    first, second = desk.car(), desk.car()
    contract = desk.contract_on(first)

    contract = desk.name(contract, second)

    assert (desk.holder(first), desk.holder(second)) == (None, contract.id)
    assert contract.reservation_id == desk.reservation(second)
    [changed] = desk.payloads(contract, _VEHICLE_CHANGED)
    assert (changed["previousStockItemId"], changed["stockItemId"]) == (str(first.id), str(second.id))


def test_a_car_taken_away_is_free(desk):
    car = desk.car()
    contract = desk.contract_on(car)

    contract = desk.name(contract, None)

    assert desk.holder(car) is None
    assert contract.reservation_id is None
    [changed] = desk.payloads(contract, _VEHICLE_CHANGED)
    assert (changed["previousStockItemId"], changed["stockItemId"]) == (str(car.id), None)


def test_a_car_another_contract_holds_refuses_the_change_and_changes_nothing(desk):
    mine, theirs = desk.car(), desk.car()
    contract, other = desk.contract_on(mine), desk.contract_on(theirs)
    contract_id, version, hold = contract.id, contract.version, contract.reservation_id
    other_id, number = other.id, other.contract_number

    with pytest.raises(ConflictError) as refusal:
        desk.name(contract, theirs)
    desk.db.rollback()

    _refused_by(refusal, other_id, number)
    kept = desk.db.get(SalesContract, contract_id)
    assert (kept.stock_item_id, kept.version, kept.reservation_id) == (mine.id, version, hold)
    assert (desk.holder(mine), desk.holder(theirs)) == (contract_id, other_id)
    assert desk.payloads(kept, _VEHICLE_CHANGED) == []


def test_a_change_whose_commit_fails_gives_the_new_car_back_and_keeps_the_old_one(desk):
    first, second = desk.car(), desk.car()
    contract = desk.contract_on(first)
    contract_id = contract.id

    with patch.object(desk.db, "commit", side_effect=RuntimeError("boom")), pytest.raises(RuntimeError):
        desk.name(contract, second)

    assert (desk.holder(first), desk.holder(second)) == (contract_id, None)
    assert desk.db.get(SalesContract, contract_id).stock_item_id == first.id


def test_a_release_that_fails_after_the_commit_is_logged_and_the_change_stands(desk, caplog):
    first, second = desk.car(), desk.car()
    contract = desk.contract_on(first)

    with patch("app.sales.services.contract_reservation.release", side_effect=RuntimeError("boom")):
        contract = desk.name(contract, second)

    assert contract.stock_item_id == second.id and desk.holder(second) == contract.id
    assert desk.holder(first) == contract.id  # Stock's nightly sweep frees it (KAN-1587)
    assert "contract_reservation_release_failed" in caplog.text


def test_an_edit_that_leaves_the_car_alone_says_nothing_to_stock(desk):
    car = desk.car()
    contract = desk.contract_on(car)
    hold = contract.reservation_id

    with patch("app.sales.services.contract_reservation.reserve_for_contract") as asked:
        contract = update_contract(
            desk.db, contract=contract, group_id=desk.group_id, data=ContractUpdate(deposit_amount="500.00"),
            actor_id=uuid.uuid4(), session_factory=desk.factory,
        )

    asked.assert_not_called()
    assert contract.reservation_id == hold
    assert desk.payloads(contract, _VEHICLE_CHANGED) == []


# --- criterion 6: the confirmation ----------------------------------------------------------------


def test_the_confirmation_keeps_the_reservation_of_the_creation(desk):
    car = desk.car()
    contract = desk.contract_on(car)
    hold = contract.reservation_id

    confirmed = desk.confirm(contract)

    assert confirmed.status == ContractStatus.CONFIRMED
    assert confirmed.reservation_id == hold == desk.reservation(car)


def test_a_confirmation_whose_commit_fails_keeps_the_car(desk):
    car = desk.car()
    contract = desk.contract_on(car)
    contract_id, hold = contract.id, contract.reservation_id

    with (
        patch.object(contract_module, "upsert_deal_projection", side_effect=RuntimeError("boom")),
        pytest.raises(RuntimeError),
    ):
        desk.confirm(contract)

    kept = desk.db.get(SalesContract, contract_id)
    assert kept.status == ContractStatus.PENDING
    assert (desk.holder(car), desk.reservation(car)) == (contract_id, hold)


def test_a_lost_reservation_is_made_again_at_the_confirmation(desk):
    car = desk.car()
    contract = desk.contract_on(car)
    with desk.factory() as side:
        release(side, tenant_id=desk.tenant_id, reservation_id=contract.reservation_id, idempotency_key="lost")

    confirmed = desk.confirm(contract)

    assert desk.holder(car) == confirmed.id
    assert confirmed.reservation_id == desk.reservation(car)


def test_a_car_taken_meanwhile_refuses_the_confirmation(desk):
    car, other = desk.car(), uuid.uuid4()
    contract = desk.contract_on(car)
    contract_id = contract.id
    with desk.factory() as side:
        release(side, tenant_id=desk.tenant_id, reservation_id=contract.reservation_id, idempotency_key="lost")
        reserve_for_contract(
            side, tenant_id=desk.tenant_id, stock_item_id=car.id, contract_id=other, idempotency_key="taken"
        )

    with pytest.raises(ConflictError) as refusal:
        desk.confirm(contract)

    assert refusal.value.details["reservedByContractId"] == str(other)
    assert desk.db.get(SalesContract, contract_id).status == ContractStatus.PENDING


# --- criterion 7: cancelling and reopening --------------------------------------------------------


@pytest.mark.parametrize("signed", [False, True], ids=["pending", "confirmed"])
def test_a_cancelled_contract_gives_its_car_back(desk, signed):
    car = desk.car()
    contract = desk.contract_on(car)
    if signed:
        contract = desk.confirm(contract)

    desk.cancel(contract)

    assert desk.holder(car) is None


def test_a_cancellation_that_fails_keeps_the_car(desk):
    car = desk.car()
    contract = desk.contract_on(car)
    contract_id = contract.id

    with patch.object(desk.db, "commit", side_effect=RuntimeError("boom")), pytest.raises(RuntimeError):
        desk.cancel(contract)
    desk.db.rollback()

    assert desk.db.get(SalesContract, contract_id).status == ContractStatus.PENDING
    assert desk.holder(car) == contract_id


def test_a_reopened_contract_holds_its_car_again(desk):
    car = desk.car()
    contract = desk.cancel(desk.contract_on(car))

    reopened = desk.reopen(contract)

    assert reopened.status == ContractStatus.PENDING
    assert desk.holder(car) == reopened.id
    assert reopened.reservation_id == desk.reservation(car)


def test_a_reopen_is_refused_while_another_contract_holds_the_car(desk):
    car = desk.car()
    contract = desk.cancel(desk.contract_on(car))
    contract_id = contract.id
    other = desk.contract_on(car)
    other_id, number = other.id, other.contract_number

    with pytest.raises(ConflictError) as refusal:
        desk.reopen(contract)
    desk.db.rollback()

    _refused_by(refusal, other_id, number)
    kept = desk.db.get(SalesContract, contract_id)
    assert (kept.status, kept.reopen_count) == (ContractStatus.CANCELLED, 0)
    assert desk.holder(car) == other_id


def test_a_reopen_whose_commit_fails_gives_the_car_back(desk):
    car = desk.car()
    contract = desk.cancel(desk.contract_on(car))
    contract_id = contract.id

    with (
        patch.object(reopen_module, "commit_carrying", side_effect=RuntimeError("boom")),
        pytest.raises(RuntimeError),
    ):
        desk.reopen(contract)

    assert desk.db.get(SalesContract, contract_id).status == ContractStatus.CANCELLED
    assert desk.holder(car) is None
