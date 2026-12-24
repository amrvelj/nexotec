"""KAN-1265 PR 9a-2 — the order's supplier name (`ordered_from_label`) is kept as the booking's
(`supplier_label`, KAN-465): the nightly `inventory.supplier_labels` relabels it, a contact merge
moves it to the survivor, the label-age gauge reads both, reconciliation checks the reference.

An order left on a merged contact (written before its merge was followed — 9a-1 shipped without the
move, and a `contact.merged` already consumed is not replayed) is never moved by the nightly label job:
reconciliation reports it (rule 10).
"""

import datetime as dt
import uuid

from sqlalchemy import update

from app.contact.models.contact import Contact
from app.core.consumer import consume_once
from app.core.reconciliation import ReferenceCheck, StateCheck, find_orphans, find_rows_in_state
from app.inventory.consumers import handle_contact_merged_message
from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.reconciliation import CHECKS
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.stock_item import create_stock_item
from app.inventory.services.supplier_labels import oldest_supplier_label_age_seconds, refresh_supplier_labels
from tests.inventory.test_inventory_purchase import _make_dealership
from tests.inventory.test_kan465_supplier_contact import _book, _item
from tests.sales.test_sales_contact_merged_consumer import _merge
from tests.stock_support import supplier_contact


def _findings(db) -> dict[str, list]:
    return {
        check.label: found
        for check in CHECKS
        if isinstance(check, StateCheck) and (found := find_rows_in_state(db, check))
    }


def _ordered(db_session, dealership, contact_id: uuid.UUID, *, label: str, stamped: dt.datetime | None = None) -> StockItem:
    # No VIN: the booked car of a test holds `_item`'s.
    item = create_stock_item(
        db_session,
        tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="VW ID.4", condition=StockItemCondition.NEW),
        actor_id=uuid.uuid4(),
    )
    item.ordered_from_contact_id = contact_id
    item.ordered_from_label = label
    item.ordered_from_label_refreshed_at = stamped or dt.datetime.now(dt.UTC)
    db_session.commit()
    return item


def test_a_renamed_contact_reaches_the_order_overnight_without_a_version_bump(db_session):
    dealership = _make_dealership(db_session)
    contact_id = supplier_contact(db_session, tenant_id=dealership.id, name="AMAG Import", business=True)
    item = _ordered(db_session, dealership, contact_id, label="AMAG Import")
    version = item.version
    db_session.get(Contact, contact_id).company_name = "AMAG Import AG"
    db_session.commit()

    report = refresh_supplier_labels(db_session)

    db_session.expire_all()
    stored = db_session.get(StockItem, item.id)
    assert (stored.ordered_from_label, stored.version) == ("AMAG Import AG", version)
    assert (item.id, "AMAG Import", "AMAG Import AG") in report.changed
    assert refresh_supplier_labels(db_session).restamped == 1


def test_a_contact_merge_moves_the_order_and_the_booking_to_the_survivor(db_session):
    dealership = _make_dealership(db_session)
    survivor = supplier_contact(db_session, tenant_id=dealership.id, name="Garage Keller", business=True)
    duplicate = supplier_contact(db_session, tenant_id=dealership.id, name="Garage Keler", business=True)
    ordered = _ordered(db_session, dealership, duplicate, label="Garage Keler")
    booked = _book(db_session, _item(db_session, dealership), duplicate)
    message = _merge(db_session, duplicate_id=duplicate, survivor_id=survivor, group_id=dealership.dealer_group_id)
    db_session.commit()

    assert consume_once(db_session, message=message, consumer_name="inventory.contact_merged", handler=handle_contact_merged_message)

    db_session.expire_all()
    stored = db_session.get(StockItem, ordered.id)
    assert (stored.ordered_from_contact_id, stored.ordered_from_label) == (survivor, "Garage Keller")
    assert db_session.get(StockItem, booked.id).supplier_contact_id == survivor


def test_reconciliation_reports_an_order_left_on_a_merged_contact(db_session):
    dealership = _make_dealership(db_session)
    survivor = supplier_contact(db_session, tenant_id=dealership.id, name="Garage Keller", business=True)
    duplicate = supplier_contact(db_session, tenant_id=dealership.id, name="Garage Keler", business=True)
    item = _ordered(db_session, dealership, duplicate, label="Garage Keler")
    message = _merge(db_session, duplicate_id=duplicate, survivor_id=survivor, group_id=dealership.dealer_group_id)
    db_session.commit()
    label = "stock_item.ordered_from_contact_id names a merged contact"

    # Within outbox lag: not a finding.
    assert label not in _findings(db_session)
    # The delivery never ran (or ran before it moved orders) and the merge is old: reported, never moved
    # by the nightly label job (rule 10: monitored, not assumed).
    db_session.execute(update(Contact).where(Contact.id == duplicate).values(updated_at=dt.datetime(2026, 1, 1, tzinfo=dt.UTC)))
    db_session.commit()
    refresh_supplier_labels(db_session)
    assert db_session.get(StockItem, item.id).ordered_from_contact_id == duplicate
    assert _findings(db_session)[label] == [(item.id, item.id)]

    assert consume_once(
        db_session, message=message, consumer_name="inventory.contact_merged", handler=handle_contact_merged_message
    )
    assert label not in _findings(db_session)


def test_the_label_age_is_the_oldest_of_the_booking_and_the_order(db_session):
    dealership = _make_dealership(db_session)
    contact_id = supplier_contact(db_session, tenant_id=dealership.id, name="AMAG Import", business=True)
    _book(db_session, _item(db_session, dealership), contact_id)
    _ordered(db_session, dealership, contact_id, label="AMAG Import", stamped=dt.datetime.now(dt.UTC) - dt.timedelta(days=3))

    age = oldest_supplier_label_age_seconds(db_session)

    assert age is not None and age > 2 * 24 * 3600


def test_reconciliation_reports_an_order_naming_no_contact(db_session):
    dealership = _make_dealership(db_session)
    contact_id = supplier_contact(db_session, tenant_id=dealership.id, name="AMAG Import", business=True)
    named = _ordered(db_session, dealership, contact_id, label="AMAG Import")
    nobody = uuid.uuid4()
    dangling = _ordered(db_session, dealership, nobody, label="Garage Weg")
    unordered = create_stock_item(
        db_session,
        tenant_id=dealership.id,
        data=StockItemCreate(vehicle_label="VW Polo", condition=StockItemCondition.NEW),
        actor_id=uuid.uuid4(),
    )
    db_session.commit()

    check = next(
        c for c in CHECKS
        if isinstance(c, ReferenceCheck) and c.label == "stock_item.ordered_from_contact_id -> contact.id"
    )
    found = find_orphans(db_session, check)

    assert (dangling.id, nobody) in found
    assert {row_id for row_id, _ in found}.isdisjoint({named.id, unordered.id})


def test_a_merge_moves_an_item_whose_booking_and_order_both_name_the_duplicate(db_session):
    dealership = _make_dealership(db_session)
    survivor = supplier_contact(db_session, tenant_id=dealership.id, name="Garage Keller", business=True)
    duplicate = supplier_contact(db_session, tenant_id=dealership.id, name="Garage Keler", business=True)
    item = _item(db_session, dealership)
    item.ordered_from_contact_id = duplicate
    item.ordered_from_label = "Garage Keler"
    item.ordered_from_label_refreshed_at = dt.datetime.now(dt.UTC)
    db_session.commit()
    item = _book(db_session, item, duplicate)  # ordered, then bought from the same contact: the order stays
    message = _merge(db_session, duplicate_id=duplicate, survivor_id=survivor, group_id=dealership.dealer_group_id)
    db_session.commit()

    assert consume_once(db_session, message=message, consumer_name="inventory.contact_merged", handler=handle_contact_merged_message)

    db_session.expire_all()
    stored = db_session.get(StockItem, item.id)
    assert (stored.supplier_contact_id, stored.supplier_label) == (survivor, "Garage Keller")
    assert (stored.ordered_from_contact_id, stored.ordered_from_label) == (survivor, "Garage Keller")
