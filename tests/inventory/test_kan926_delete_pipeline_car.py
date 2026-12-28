"""KAN-926 (FR-I-04; Anto, 11.12.2026, Q2 A; ADR-461): «Löschen» of a pipeline car. Over HTTP, on Postgres.

- `DELETE …/stock-items/{id}` (If-Match, `stock_items`) deletes a car never bought that nothing holds:
  the row stays with who and when, one audit row, one `inventory.stock_item.deleted`, in one transaction.
- Afterwards the car is 404 and in no list, count, figure or lookup; its VIN and configuration are free.
- Every reason it cannot be deleted is a 409 naming it, and the stock read says the same ones before.
- A confirmation of its contract delivered again never brings it back.
- A reservation, a purchase, a cost and a listing racing the deletion run before or after it, never beside.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.audit import list_audit_events
from app.core.auth import AccessRole, Principal
from app.core.base import utcnow
from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import find_orphans
from app.inventory import reconciliation
from app.inventory.api import ledger as ledger_api
from app.inventory.api import stock_items as stock_items_api
from app.inventory.models.stock_item import (
    DeleteBlocker,
    LifecycleStatus,
    ReservationState,
    StockItem,
    StockItemCondition,
)
from app.inventory.models.stock_item_ledger import LedgerCategory, StockItemLedger
from app.inventory.models.stock_item_publishing import MarketplaceChannel, PublishingState, StockItemPublishing
from app.inventory.models.website_listing import StockItemWebsiteListing
from app.inventory.schemas.ledger import RecordCostRequest
from app.inventory.schemas.purchase import PurchaseDraftWrite
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services import stock_item_deletion
from app.inventory.services.configuration_label import (
    follow_updated_configuration,
    oldest_configuration_label_age_seconds,
    refresh_configuration_labels,
)
from app.inventory.services.pipeline import handle_sales_contract_confirmed, promote_to_vehicle_mdm
from app.inventory.services.reservation import (
    record_contract_cancelled,
    reserve_for_contract,
    reserve_without_key,
)
from app.inventory.services.reservation_backfill import BackfillOutcome, backfill_manual_configuration_reservations
from app.inventory.services.stock_item import create_stock_item, get_stock_item_for_update_or_404
from tests.inventory.test_kan1265_history import _car, _garage, _headers, _in_session, _user
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.race_support import LOCK_WAIT_SECONDS, wait_until_a_backend_waits_on_a_lock

_DELETED = "inventory.stock_item.deleted"


def _url(item_id) -> str:
    return f"/v1/inventory/stock-items/{item_id}"


def _read(client, headers, item_id) -> dict:
    response = client.get(_url(item_id), headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _delete(client, headers, item_id, version: int | None = None, **params):
    if version is None:
        version = _read(client, headers, item_id)["version"]
    return client.delete(_url(item_id), headers={**headers, "If-Match": str(version)}, params=params)


def _row(engine, item_id) -> StockItem:
    return _in_session(engine, lambda s: s.scalar(select(StockItem).where(StockItem.id == item_id)))


def _facts(engine, item_id, event_type: str = _DELETED) -> list[OutboxMessage]:
    return _in_session(
        engine,
        lambda s: list(
            s.scalars(
                select(OutboxMessage).where(
                    OutboxMessage.event_type == event_type, OutboxMessage.aggregate_id == uuid.UUID(str(item_id))
                )
            )
        ),
    )


def _write(engine, item_id, **columns) -> None:
    def work(session):
        item = session.get(StockItem, item_id)
        for name, value in columns.items():
            setattr(item, name, value)
        session.commit()

    _in_session(engine, work)


@pytest.fixture()
def garage(client, engine):
    betrieb = _garage(client, engine)
    peter = _user(engine, betrieb, "Peter", "Keller")
    return betrieb, _headers(engine, betrieb, user_id=peter), peter


# --- what a deletion writes --------------------------------------------------------


def test_the_row_stays_with_who_and_when_one_audit_row_and_one_fact(client, engine, garage):
    betrieb, headers, peter = garage
    item_id = _car(engine, betrieb, actor_id=peter)
    before = _read(client, headers, item_id)
    assert before["deleteBlockedBy"] == []

    response = _delete(client, headers, item_id)

    assert response.status_code == 204, response.text
    row = _row(engine, item_id)
    assert row.deleted_at is not None
    assert (row.deleted_by, row.deleted_by_label) == (peter, "Peter Keller")
    assert row.version == before["version"] + 1
    assert row.stock_number == before["stockNumber"]
    audit = _in_session(
        engine,
        lambda s: list_audit_events(s, entity_type="stock_item", entity_id=item_id, tenant_id=uuid.UUID(betrieb)),
    )
    assert [(e.action, e.actor_id) for e in audit] == [("deleted", peter)]
    assert audit[0].before["stockNumber"] == before["stockNumber"]
    [fact] = _facts(engine, item_id)
    assert fact.payload == {
        "stockItemId": str(item_id),
        "stockNumber": before["stockNumber"],
        "vehicleLabel": "Škoda Kodiaq",
        "configurationId": None,
        "deletedAt": row.deleted_at.isoformat(),
        "deletedBy": str(peter),
    }
    [check] = [c for c in reconciliation.CHECKS if c.label == "stock_item.deleted_by -> user.id"]
    assert _in_session(engine, lambda s: find_orphans(s, check)) == []


def test_a_failure_after_the_write_leaves_the_car_the_log_and_the_outbox_as_they_were(
    client, engine, garage, monkeypatch
):
    betrieb, headers, peter = garage
    item_id = _car(engine, betrieb, actor_id=peter)

    def broken(*args, **kwargs):
        raise RuntimeError("the outbox is down")

    monkeypatch.setattr(stock_item_deletion, "publish", broken)
    with pytest.raises(RuntimeError):
        _delete(client, headers, item_id)

    assert _row(engine, item_id).deleted_at is None
    assert _facts(engine, item_id) == []
    assert _in_session(
        engine,
        lambda s: list_audit_events(s, entity_type="stock_item", entity_id=item_id, tenant_id=uuid.UUID(betrieb)),
    ) == []


def test_a_consumer_deletes_as_the_system_in_its_own_transaction(client, engine, garage):
    """The commit-free core, for `sales.contract.cancelled` (FR-I-02b; wired by KAN-1694,
    `test_inventory_pipeline_consumer.py`)."""

    betrieb, _, peter = garage
    item_id = _car(engine, betrieb, actor_id=peter)

    def work(session):
        item = get_stock_item_for_update_or_404(session, uuid.UUID(betrieb), item_id)
        stock_item_deletion.delete_and_flush(session, item=item, actor_id=None, reason="sales.contract.cancelled")
        session.rollback()
        assert _row(engine, item_id).deleted_at is None  # nothing was committed by it
        item = get_stock_item_for_update_or_404(session, uuid.UUID(betrieb), item_id)
        stock_item_deletion.delete_and_flush(session, item=item, actor_id=None, reason="sales.contract.cancelled")
        session.commit()

    _in_session(engine, work)
    row = _row(engine, item_id)
    assert row.deleted_at is not None and row.deleted_by is None and row.deleted_by_label is None
    [event] = _in_session(
        engine,
        lambda s: list_audit_events(s, entity_type="stock_item", entity_id=item_id, tenant_id=uuid.UUID(betrieb)),
    )
    assert (event.actor_id, event.reason) == (None, "sales.contract.cancelled")
    assert _facts(engine, item_id)[0].payload["deletedBy"] is None


# --- what is left of the car ---------------------------------------------------------


def test_the_deleted_car_is_404_everywhere_and_in_no_list_count_or_lookup(client, engine, garage):
    betrieb, headers, peter = garage
    kept, gone = _car(engine, betrieb, actor_id=peter), _car(engine, betrieb, actor_id=peter)
    vin = _read(client, headers, gone)["vin"]
    version = _read(client, headers, gone)["version"]
    assert _delete(client, headers, gone).status_code == 204

    for path in ("", "/history", "/margin?price=1000", "/earlier-odometer", "/ledger-entries", "/options"):
        assert client.get(_url(gone) + path, headers=headers).status_code == 404, path
    stale = {**headers, "If-Match": str(version + 1)}
    assert client.patch(_url(gone), json={"odometerKm": 5}, headers=stale).status_code == 404
    assert client.delete(_url(gone), headers=stale).status_code == 404
    cost = {"category": "landed_cost", "amount": "100.00", "occurredAt": "2026-12-01T08:00:00Z", "sourceRef": "x"}
    assert client.post(_url(gone) + "/ledger-entries", json=cost, headers=headers).status_code == 404

    page = client.get("/v1/inventory/stock-items", headers=headers).json()
    assert ([i["id"] for i in page["items"]], page["total"]) == ([str(kept)], 1)
    assert client.get("/v1/inventory/stock-items", params={"q": vin}, headers=headers).json()["total"] == 0
    assert client.get("/v1/inventory/stock-items/figures", headers=headers).json()["vehicles"] == 1
    assert client.get("/v1/inventory/stock-items/held", params={"q": vin}, headers=headers).json()["items"] == []


def test_its_vin_can_be_taken_in_again_and_its_number_is_never_given_again(client, engine, garage):
    betrieb, headers, peter = garage
    item_id = _car(engine, betrieb, actor_id=peter)
    first = _read(client, headers, item_id)
    assert _delete(client, headers, item_id).status_code == 204

    def take_in_again(session):
        item = create_stock_item(
            session, tenant_id=uuid.UUID(betrieb),
            data=StockItemCreate(vehicle_label="Škoda Kodiaq", condition=StockItemCondition.USED, vin=first["vin"]),
            actor_id=peter,
        )
        # …and bought: the promotion checks the VIN and the vehicle record again.
        return promote_to_vehicle_mdm(session, item=item, vin=first["vin"]).stock_number

    assert _in_session(engine, take_in_again) != first["stockNumber"]


# --- every refusal --------------------------------------------------------------------


def _reserved(engine, betrieb, item_id):
    _in_session(
        engine,
        lambda s: reserve_without_key(
            s, tenant_id=uuid.UUID(betrieb), stock_item_id=item_id, contract_id=uuid.uuid4()
        ),
    )


def _from_a_live_contract(engine, betrieb, item_id):
    _write(engine, item_id, pipeline_ref=f"contract:{uuid.uuid4()}:trade_in")


def _on_the_website(engine, betrieb, item_id):
    def work(session):
        session.add(
            StockItemWebsiteListing(tenant_id=uuid.UUID(betrieb), stock_item_id=item_id, is_listed=True, revision=1)
        )
        session.commit()

    _in_session(engine, work)


def _still_at_the_marketplace(engine, betrieb, item_id):
    """Unpublished here, but the last delivered feed still holds the car."""

    def work(session):
        session.add(
            StockItemPublishing(
                tenant_id=uuid.UUID(betrieb), stock_item_id=item_id, channel=MarketplaceChannel.AUTOSCOUT24,
                state=PublishingState.NOT_PUBLISHED, at_marketplace=True,
            )
        )
        session.commit()

    _in_session(engine, work)


def _with_a_cost(engine, betrieb, item_id):
    _in_session(engine, lambda s: _book_cost(s, _principal(betrieb), item_id))


def _with_a_draft(engine, betrieb, item_id):
    from app.inventory.services.purchase_draft import save_draft

    def work(session):
        item = get_stock_item_for_update_or_404(session, uuid.UUID(betrieb), item_id)
        save_draft(session, item=item, if_match=0, data=PurchaseDraftWrite(key_count=2), actor_id=None)

    _in_session(engine, work)


def _stornoed(engine, betrieb, item_id):
    """What «Einkauf stornieren» leaves: a pipeline car that keeps its vehicle record."""

    _write(engine, item_id, vehicle_id=uuid.uuid4())


_REFUSALS: list[tuple[DeleteBlocker, Callable]] = [
    (DeleteBlocker.LEFT_STOCK, lambda e, b, i: _write(e, i, left_stock_at=utcnow())),
    (DeleteBlocker.BOUGHT, lambda e, b, i: _write(e, i, lifecycle_status=LifecycleStatus.IN_STOCK)),
    (DeleteBlocker.BOUGHT, lambda e, b, i: _write(e, i, purchase_price=Decimal("20000.00"))),
    (DeleteBlocker.BOUGHT, _stornoed),
    (DeleteBlocker.RESERVED, _reserved),
    (DeleteBlocker.CONTRACT_LIVE, _from_a_live_contract),
    (DeleteBlocker.LISTED, _on_the_website),
    (DeleteBlocker.LISTED, _still_at_the_marketplace),
    (DeleteBlocker.PURCHASE_DRAFT, _with_a_draft),
]


@pytest.mark.parametrize(("blocker", "arrange"), _REFUSALS, ids=lambda v: v.value if isinstance(v, DeleteBlocker) else "")
def test_each_reason_refuses_and_the_read_named_it_before(client, engine, garage, blocker, arrange):
    betrieb, headers, peter = garage
    item_id = _car(engine, betrieb, actor_id=peter)
    arrange(engine, betrieb, item_id)
    assert _read(client, headers, item_id)["deleteBlockedBy"] == [blocker.value]

    response = _delete(client, headers, item_id)

    assert response.status_code == 409, response.text
    details = response.json()["error"]["details"]
    assert (details["reason"], details["reasons"]) == (blocker.value, [blocker.value])
    assert _row(engine, item_id).deleted_at is None
    assert _facts(engine, item_id) == []


def test_several_reasons_are_all_named_the_first_one_leads_and_the_list_says_the_same(client, engine, garage):
    betrieb, headers, peter = garage
    item_id, free = _car(engine, betrieb, actor_id=peter), _car(engine, betrieb, actor_id=peter)
    for arrange in (_with_a_draft, _with_a_cost, _on_the_website, _still_at_the_marketplace, _reserved):
        arrange(engine, betrieb, item_id)

    details = _delete(client, headers, item_id).json()["error"]["details"]

    expected = [DeleteBlocker.RESERVED, DeleteBlocker.LISTED, DeleteBlocker.LEDGER, DeleteBlocker.PURCHASE_DRAFT]
    assert details["reason"] == DeleteBlocker.RESERVED.value
    assert details["reasons"] == [blocker.value for blocker in expected]
    assert details["channels"] == ["autoscout24", "website"]
    page = client.get("/v1/inventory/stock-items", headers=headers).json()["items"]
    # The booked cost alone is named apart (`bookedOnDelete`, KAN-1727): it stops only who was not told of it.
    held = [reason for reason in details["reasons"] if reason != DeleteBlocker.LEDGER.value]
    assert {i["id"]: i["deleteBlockedBy"] for i in page} == {str(item_id): held, str(free): []}
    assert {i["id"]: i["bookedOnDelete"] for i in page} == {
        str(item_id): {"costs": "100.00", "revenues": "0.00", "entryCount": 1}, str(free): None,
    }


# --- a booked cost: named first, then no obstacle (KAN-1727; Anto, 27.12.2026, option B) ----


def _book(engine, betrieb, item_id, amount: str, category: LedgerCategory = LedgerCategory.LANDED_COST):
    _in_session(engine, lambda s: _book_cost(s, _principal(betrieb), item_id, amount=amount, category=category))


def _lines(engine, item_id) -> list[tuple[str, Decimal]]:
    lines = select(StockItemLedger).where(StockItemLedger.stock_item_id == item_id).order_by(StockItemLedger.id)
    return _in_session(engine, lambda s: [(line.category.value, line.amount) for line in s.scalars(lines)])


_BOOKINGS = {
    "a cost": ([("120.50", LedgerCategory.LANDED_COST)], ("120.50", "0.00")),
    "a cost and its reversal": (
        [("120.50", LedgerCategory.LANDED_COST), ("-120.50", LedgerCategory.LANDED_COST)], ("0.00", "0.00"),
    ),
    "costs and a revenue": (
        [("300.00", LedgerCategory.LANDED_COST), ("80.00", LedgerCategory.GUTACHTEN), ("50.00", LedgerCategory.KICKBACK)],
        ("380.00", "50.00"),
    ),
}  # fmt: skip


@pytest.mark.parametrize("booked", _BOOKINGS)
def test_a_car_with_a_booked_amount_goes_once_the_amount_was_named(client, engine, garage, booked):
    """Criteria 1 and 2: the read names the amounts, the entries stay in the database, the audit row keeps both."""

    betrieb, headers, peter = garage
    item_id = _car(engine, betrieb, actor_id=peter)
    entries, (costs, revenues) = _BOOKINGS[booked]
    for amount, category in entries:
        _book(engine, betrieb, item_id, amount, category)
    lines = _lines(engine, item_id)

    read = _read(client, headers, item_id)
    assert read["deleteBlockedBy"] == []
    assert read["bookedOnDelete"] == {"costs": costs, "revenues": revenues, "entryCount": len(entries)}

    assert _delete(client, headers, item_id, bookedEntries=len(entries)).status_code == 204
    assert _row(engine, item_id).deleted_at is not None
    assert _lines(engine, item_id) == lines and len(lines) == len(entries)
    audited = _in_session(
        engine,
        lambda s: list_audit_events(s, entity_type="stock_item", entity_id=item_id, tenant_id=uuid.UUID(betrieb)),
    )[-1]
    assert audited.action == "deleted"
    named = {key: audited.before[key] for key in ("bookedCosts", "bookedRevenues", "bookedEntries")}
    assert named == {"bookedCosts": costs, "bookedRevenues": revenues, "bookedEntries": len(entries)}
    # A cost is private to the Betrieb (ADR-029): the fact other areas hear carries no amount.
    assert not [key for key in _facts(engine, item_id)[0].payload if "booked" in key.lower()]


@pytest.mark.parametrize("named", [0, 1, 3], ids=["not named", "one booked since", "more than there are"])
def test_an_amount_the_dialog_did_not_name_refuses_and_nothing_changes(client, engine, garage, named):
    betrieb, headers, peter = garage
    item_id = _car(engine, betrieb, actor_id=peter)
    for amount in ("120.50", "30.00"):
        _book(engine, betrieb, item_id, amount)

    response = _delete(client, headers, item_id, bookedEntries=named)

    assert response.status_code == 409, response.text
    details = response.json()["error"]["details"]
    assert (details["reason"], details["reasons"]) == (DeleteBlocker.LEDGER.value, [DeleteBlocker.LEDGER.value])
    assert _row(engine, item_id).deleted_at is None and _facts(engine, item_id) == []


def test_an_amount_named_does_not_help_against_any_other_reason(client, engine, garage):
    betrieb, headers, peter = garage
    begun, bought = _car(engine, betrieb, actor_id=peter), _car(engine, betrieb, actor_id=peter)
    for item_id in (begun, bought):
        _with_a_cost(engine, betrieb, item_id)
    _with_a_draft(engine, betrieb, begun)
    _write(engine, bought, purchase_price=Decimal("20000.00"))

    for item_id, reason in ((begun, DeleteBlocker.PURCHASE_DRAFT), (bought, DeleteBlocker.BOUGHT)):
        details = _delete(client, headers, item_id, bookedEntries=1).json()["error"]["details"]
        assert details["reasons"] == [reason.value]
    # What a bought car cost is on its own figures; here it would read as if the car could go.
    assert _read(client, headers, bought)["bookedOnDelete"] is None


# --- the contract the car came from ---------------------------------------------------


def _confirmation(contract_id: uuid.UUID, *, manual_configuration_id: uuid.UUID | None = None) -> dict:
    manual = {"vehicleLabel": "Škoda Octavia", "condition": "new"}
    if manual_configuration_id is not None:
        manual["configurationId"] = str(manual_configuration_id)
    return {
        "contractId": str(contract_id),
        "vehicleSource": "manual",
        "manualConfiguration": manual,
        "tradeIn": {"vehicleLabel": "VW Golf", "condition": "used", "vin": "WVWZZZ1KZAW000926"},
    }


def _confirm(engine, betrieb, contract_id, **kwargs) -> dict[str, uuid.UUID]:
    """Stock's consumer on a confirmation; the cars it took in, by their role."""

    def work(session):
        handle_sales_contract_confirmed(
            session, tenant_id=uuid.UUID(betrieb), payload=_confirmation(contract_id, **kwargs)
        )
        session.commit()
        rows = session.scalars(select(StockItem).where(StockItem.pipeline_ref.like(f"contract:{contract_id}:%")))
        return {row.pipeline_ref.rsplit(":", 1)[1]: row.id for row in rows}

    return _in_session(engine, work)


def _cancel(engine, betrieb, contract_id) -> None:
    def work(session):
        record_contract_cancelled(
            session, tenant_id=uuid.UUID(betrieb), contract_id=contract_id, contract_label="V-1", cancelled_at=utcnow()
        )
        session.commit()

    _in_session(engine, work)


def test_a_trade_in_is_kept_while_its_contract_stands_and_can_go_once_it_is_cancelled(client, engine, garage):
    betrieb, headers, _ = garage
    contract_id = uuid.uuid4()
    cars = _confirm(engine, betrieb, contract_id)
    assert _read(client, headers, cars["trade_in"])["deleteBlockedBy"] == ["stock_item_delete_contract_live"]
    # Sales has cancelled, Stock has not heard it yet: refused still, and it passes.
    assert _delete(client, headers, cars["trade_in"]).status_code == 409

    _cancel(engine, betrieb, contract_id)

    assert _delete(client, headers, cars["trade_in"]).status_code == 204
    assert _delete(client, headers, cars["manual"]).status_code == 204  # released by the cancellation


def test_a_confirmation_delivered_again_never_brings_the_car_back(client, engine, garage):
    """A new message id, so nothing but the row itself knows the car: a read that hid the deleted row
    would take the car in again, or fail on `uq_stock_item_tenant_id_pipeline_ref` and dead-letter."""

    betrieb, headers, _ = garage
    contract_id = uuid.uuid4()
    cars = _confirm(engine, betrieb, contract_id)
    _cancel(engine, betrieb, contract_id)
    for item_id in cars.values():
        assert _delete(client, headers, item_id).status_code == 204

    assert _confirm(engine, betrieb, contract_id) == cars

    assert all(_row(engine, item_id).deleted_at is not None for item_id in cars.values())
    assert _facts(engine, cars["manual"], "inventory.stock_item.added") != []
    assert client.get("/v1/inventory/stock-items", headers=headers).json()["total"] == 0


def test_a_second_contract_on_the_configuration_orders_a_new_car(client, engine, garage):
    from tests.configuration_test_support import listing_configuration_id

    betrieb, headers, _ = garage
    configuration_id = _in_session(engine, lambda s: listing_configuration_id(s, uuid.UUID(betrieb)))
    first, second = uuid.uuid4(), uuid.uuid4()
    ordered = _confirm(engine, betrieb, first, manual_configuration_id=configuration_id)["manual"]
    _cancel(engine, betrieb, first)
    assert _delete(client, headers, ordered).status_code == 204

    again = _confirm(engine, betrieb, second, manual_configuration_id=configuration_id)["manual"]

    assert again != ordered
    row = _row(engine, again)
    assert (row.configuration_id, row.deleted_at) == (configuration_id, None)
    assert row.reserved_by_contract_id == second

    # The configuration's name goes to the live car; the deleted one holds nothing up.
    def labels(session):
        session.execute(
            text("UPDATE stock_item SET configuration_label_refreshed_at = :old WHERE id = :id"),
            {"old": "2020-01-01T00:00:00+00:00", "id": ordered},
        )
        session.execute(text("UPDATE stock_item SET configuration_label = 'alt' WHERE configuration_id = :c"), {"c": configuration_id})
        session.commit()
        assert follow_updated_configuration(session, tenant_id=uuid.UUID(betrieb), configuration_id=configuration_id)
        session.commit()
        refresh_configuration_labels(session)
        age = oldest_configuration_label_age_seconds(session)
        assert age is not None and age < 3600

    _in_session(engine, labels)
    assert _row(engine, again).configuration_label != "alt"
    assert _row(engine, ordered).configuration_label == "alt"


def test_the_reservation_backfill_reports_a_deleted_car_and_never_reserves_it(client, engine, garage):
    betrieb, _, _ = garage
    contract_id = uuid.uuid4()
    item_id = _confirm(engine, betrieb, contract_id)["manual"]
    _write(
        engine, item_id, reservation_state=ReservationState.NONE, active_reservation_id=None,
        reserved_by_contract_id=None, deleted_at=utcnow(),
    )

    def confirmed(session):
        from app.core.outbox import OutboxEvent, publish

        publish(
            session,
            OutboxEvent(
                event_type="sales.contract.confirmed", tenant_id=uuid.UUID(betrieb), producer="sales",
                aggregate_type="sales_contract", aggregate_id=contract_id, payload=_confirmation(contract_id),
            ),
        )
        session.commit()
        return backfill_manual_configuration_reservations(session, commit=True)

    report = _in_session(engine, confirmed)
    assert [(line.stock_item_id, line.outcome) for line in report.lines] == [
        (item_id, BackfillOutcome.STOCK_ITEM_DELETED)
    ]
    assert _row(engine, item_id).reservation_state == ReservationState.NONE


# --- the door --------------------------------------------------------------------------


def test_if_match_is_required_and_a_stale_version_is_refused(client, engine, garage):
    betrieb, headers, peter = garage
    item_id = _car(engine, betrieb, actor_id=peter)
    version = _read(client, headers, item_id)["version"]

    assert client.delete(_url(item_id), headers=headers).status_code == 400
    assert _delete(client, headers, item_id, version=version + 1).status_code == 409
    assert _row(engine, item_id).deleted_at is None


def test_a_role_without_the_stock_right_is_403_and_a_sister_betrieb_404(client, engine, garage):
    betrieb, headers, peter = garage
    item_id = _car(engine, betrieb, actor_id=peter)
    version = _read(client, headers, item_id)["version"]

    technician = _headers(engine, betrieb, AccessRole.TECHNICIAN)
    assert _delete(client, technician, item_id, version=version).status_code == 403
    other = _garage(client, engine, name="Garage Schwester AG")
    assert _delete(client, _headers(engine, other), item_id, version=version).status_code == 404
    assert _row(engine, item_id).deleted_at is None


def test_sales_is_told_why_it_cannot_reserve_the_car(client, engine, garage):
    betrieb, headers, peter = garage
    item_id = _car(engine, betrieb, actor_id=peter)
    assert _delete(client, headers, item_id).status_code == 204

    def reserve(session):
        with pytest.raises(ConflictError) as refused:
            reserve_for_contract(
                session, tenant_id=uuid.UUID(betrieb), stock_item_id=item_id, contract_id=uuid.uuid4(),
                idempotency_key="sales.contract.confirm:kan926",
            )
        assert refused.value.details == {"reason": "vehicle_removed_from_stock", "stockItemId": str(item_id)}
        session.rollback()
        with pytest.raises(NotFoundError):
            reserve_without_key(
                session, tenant_id=uuid.UUID(betrieb), stock_item_id=item_id, contract_id=uuid.uuid4()
            )

    _in_session(engine, reserve)


# --- two at once -----------------------------------------------------------------------


def _principal(betrieb: str) -> Principal:
    tenant_id = uuid.UUID(betrieb)
    return Principal(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=uuid.uuid4(), memberships=frozenset({tenant_id}),
        active_location_id=None, roles=frozenset({AccessRole.INVENTORY}), is_dealer_manager=False,
    )


def _book_cost(
    session: Session, principal: Principal, item_id: uuid.UUID, *_, amount: str = "100.00",
    category: LedgerCategory = LedgerCategory.LANDED_COST,
):  # fmt: skip
    ledger_api.record_cost(
        item_id,
        RecordCostRequest(
            category=category, amount=Decimal(amount), occurred_at=utcnow(),
            source_ref=str(uuid.uuid4()),
        ),
        principal,
        session,
    )


def _reserve_it(session: Session, principal: Principal, item_id: uuid.UUID, *_):
    reserve_without_key(session, tenant_id=principal.tenant_id, stock_item_id=item_id, contract_id=uuid.uuid4())


def _begin_a_purchase(session: Session, principal: Principal, item_id: uuid.UUID, *_):
    stock_items_api.save_purchase_draft(item_id, PurchaseDraftWrite(key_count=2), 0, principal, session)


def _buy_it(session: Session, principal: Principal, item_id: uuid.UUID, *_):
    item = get_stock_item_for_update_or_404(session, principal.tenant_id, item_id)
    promote_to_vehicle_mdm(session, item=item, vin=item.vin)


def _list_it(session: Session, principal: Principal, item_id: uuid.UUID, *_):
    """What `…/website-listing/publish` does once its conditions hold: the car's lock, then the row."""

    get_stock_item_for_update_or_404(session, principal.tenant_id, item_id)
    session.add(
        StockItemWebsiteListing(tenant_id=principal.tenant_id, stock_item_id=item_id, is_listed=True, revision=1)
    )
    session.commit()


def _delete_it(session: Session, principal: Principal, item_id: uuid.UUID, version: int):
    stock_items_api.delete_stock_item(
        item_id, booked_entries=0, if_match=version, principal=principal, db=session
    )


_RIVALS = {
    "a reservation": _reserve_it, "a purchase": _buy_it, "a purchase draft": _begin_a_purchase,
    "a cost": _book_cost, "a listing": _list_it,
}  # fmt: skip


@NEEDS_ITS_OWN_CONNECTION
@pytest.mark.parametrize("deletion_first", [True, False], ids=["the deletion first", "the rival first"])
@pytest.mark.parametrize("rival", _RIVALS)
def test_a_racing_write_runs_before_or_after_the_deletion_never_beside_it(
    client, engine, garage, rival, deletion_first, monkeypatch
):
    betrieb, _, peter = garage
    item_id = _car(engine, betrieb, actor_id=peter)
    version = _row(engine, item_id).version
    principal = _principal(betrieb)
    first, second = (_delete_it, _RIVALS[rival]) if deletion_first else (_RIVALS[rival], _delete_it)
    outcome: dict[str, BaseException | None] = {}
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def run_second():
        with factory() as session:
            try:
                second(session, principal, item_id, version)
                outcome["second"] = None
            except AppError as refused:
                outcome["second"] = refused

    thread = threading.Thread(target=run_second)
    with factory() as session:
        commit = session.commit

        def commit_once_the_other_waits():
            if thread.ident is None:
                thread.start()
                wait_until_a_backend_waits_on_a_lock(engine, f"{rival}: the second write never waited for the first")
            commit()

        monkeypatch.setattr(session, "commit", commit_once_the_other_waits)
        first(session, principal, item_id, version)
    thread.join(timeout=LOCK_WAIT_SECONDS)
    assert not thread.is_alive()

    refused = outcome["second"]
    row = _row(engine, item_id)
    if deletion_first:
        assert row.deleted_at is not None
        assert isinstance(refused, NotFoundError)
    else:
        assert row.deleted_at is None
        assert isinstance(refused, ConflictError)
