"""KAN-964 criterion 7: the package is complete (ADR-278 (4), ADR-327; slice 1 check 54; slice 2
section 3.8 and check 135; Anto's answers of 2026-12-08, D1 = A and D2 = A).

- Each version keeps the day the work was finished (the latest «done» or clock end of the billed
  work, the Europe/Zurich day; else the «Rechnungsbereit» day), the invoice recipient with name and
  address as they are then (billing if usable, else domicile, else «keine Adresse» with a warning),
  the payer, the car (VIN, current plate, the mileage read at reception) and per line the
  quantity, its unit, the article and the cost.
- Check 54: changing the contact or the car afterwards changes no version.
- The plate is Vehicle's audited read, under its own purpose `billing_package`.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import select, update

from app.aftersales.models.service_billing import ServiceOrderBillingPackage
from app.aftersales.models.service_order import ServiceOrder, ServiceOrderPosition
from app.aftersales.public import SERVICE_ORDER_READY_FOR_BILLING_EVENT
from app.aftersales.services.billing import work_date_of
from app.aftersales.services.workshop_status import read_rows
from app.contact.models.contact import AddressType, ContactAddress
from app.core.audit_model import AuditEvent
from app.core.outbox_model import OutboxMessage
from app.vehicle.public import get_vehicle_summaries
from tests.aftersales.test_kan816_ready_for_billing import (  # noqa: F401 — the fixtures, by name
    T0,
    _billing,
    _choose,
    _labour,
    _ok,
    _order_read,
    _ready,
    _set_clocks,
    _worked,
    betrieb,
    tech,
)
from tests.plate_support import seed_plate

WARN_NO_ADDRESS = "service_order_billing_recipient_without_address"


def _order_row(db, order_id: str) -> ServiceOrder:
    db.expire_all()
    return db.get(ServiceOrder, uuid.UUID(order_id))


def _address(db, contact_id: uuid.UUID, kind: AddressType, *, street: str, primary: bool = True,
             valid_to: dt.datetime | None = None) -> ContactAddress:
    order_group = db.scalar(select(ContactAddress.group_id).where(ContactAddress.contact_id == contact_id))
    row = ContactAddress(
        group_id=order_group, contact_id=contact_id, address_type=kind, is_primary=primary,
        address_street=street, address_house_number="7", address_postal_code="3011", address_locality="Bern",
        address_canton="BE", address_country="CH", valid_to=valid_to,
    )
    db.add(row)
    db.commit()
    return row


def _release(client, db_session, betrieb, tech, *, before=None) -> tuple[dict, dict]:  # noqa: F811
    """A worked order (Marco clocked 37 min from T0 and reported it done), made ready for billing.
    `before(order_row)` runs just before «Rechnungsbereit». Returns the order and the billing read."""

    order = _worked(client, db_session, betrieb, tech)
    _ok(_choose(client, betrieb, order["id"], _labour(order)[0]["id"], "counted"))
    if before is not None:
        before(_order_row(db_session, order["id"]))
    _ok(_ready(client, betrieb, order["id"]), 201)
    return _order_read(client, betrieb, order["id"]), _billing(client, betrieb, order["id"])


def test_check_54_the_package_keeps_the_date_the_address_the_payer_and_the_car(client, db_session, betrieb, tech):  # noqa: F811
    seen: dict = {}

    def before(row: ServiceOrder) -> None:
        seen["vehicle_id"], seen["recipient_id"] = row.vehicle_id, row.invoice_recipient_contact_id
        seed_plate(db_session, vehicle_id=row.vehicle_id, group_id=betrieb.group_id, plate="ZH 123456")
        # The billing address leads the domicile one (D2 = A).
        _address(db_session, row.invoice_recipient_contact_id, AddressType.BILLING, street="Buchhaltungsweg")
        # D1 = A: «done» at 23:30 UTC on 30.11. is 1.12. in Zurich, after the clock's end at T0 + 37 min.
        db_session.execute(update(ServiceOrderPosition).where(ServiceOrderPosition.service_order_id == row.id,
                                                              ServiceOrderPosition.done_at.is_not(None))
                           .values(done_at=dt.datetime(2026, 11, 30, 23, 30, tzinfo=dt.UTC)))
        db_session.commit()

    order, billing = _release(client, db_session, betrieb, tech, before=before)
    package = billing["package"]
    vin = get_vehicle_summaries(db_session, [seen["vehicle_id"]])[seen["vehicle_id"]].vin

    assert package["contentsRecorded"] is True
    assert package["workDate"] == "2026-12-01"
    assert package["payer"] == "customer"
    assert package["invoiceRecipientContactId"] == str(seen["recipient_id"])
    assert package["invoiceRecipientLabel"] == "Muster AG"
    assert package["invoiceRecipientAddressKind"] == "billing"
    assert package["invoiceRecipientAddress"]["street"] == "Buchhaltungsweg"
    assert package["invoiceRecipientAddress"]["postalCode"] == "3011"
    assert package["vehicleId"] == str(seen["vehicle_id"])
    assert (package["vehicleVin"], package["vehiclePlate"], package["vehicleMileage"]) == (vin, "ZH 123456", 42_000)
    # The versions list shows what the version kept.
    listed = billing["packageVersions"][0]
    assert (listed["workDate"], listed["vehiclePlate"], listed["invoiceRecipientAddressKind"]) == (
        "2026-12-01", "ZH 123456", "billing")
    # The fact carries the same package (Finance reads nothing from today's data).
    db_session.expire_all()
    fact = db_session.scalars(select(OutboxMessage).where(
        OutboxMessage.event_type == SERVICE_ORDER_READY_FOR_BILLING_EVENT)).one()
    carried = fact.payload["payload"]["billingPackage"] if "payload" in fact.payload else fact.payload["billingPackage"]
    assert carried["workDate"] == "2026-12-01" and carried["vehiclePlate"] == "ZH 123456"
    assert carried["invoiceRecipientAddress"]["street"] == "Buchhaltungsweg"
    assert order["state"] == "ready_for_billing"


def test_check_135_each_line_keeps_quantity_unit_article_and_cost(client, db_session, betrieb, tech):  # noqa: F811
    _, billing = _release(client, db_session, betrieb, tech)
    lines = {line["kind"]: line for line in billing["package"]["lines"]}

    # 37 counted minutes billed in hours, the position's unit.
    labour = lines["labour_time"]
    assert (labour["minutes"], labour["quantity"], labour["unit"]) == ("37.00", "0.6167", "hours")
    assert labour["articleId"] is None and labour["articleNumber"] is None and labour["cost"] is None
    assert labour["vatRate"] is not None and labour["unitPriceNet"] is not None
    text = lines["text"]
    assert (text["quantity"], text["unit"], text["cost"]) == (None, None, None)


def test_check_54_changing_the_contact_or_the_car_afterwards_changes_no_version(client, db_session, betrieb, tech):  # noqa: F811
    seen: dict = {}

    def before(row: ServiceOrder) -> None:
        seen["row"] = row
        seed_plate(db_session, vehicle_id=row.vehicle_id, group_id=betrieb.group_id, plate="ZH 123456")

    _, billing = _release(client, db_session, betrieb, tech, before=before)
    kept = billing["package"]
    row = seen["row"]
    # The contact moves and the car gets a new plate.
    db_session.execute(update(ContactAddress).where(ContactAddress.contact_id == row.invoice_recipient_contact_id)
                       .values(valid_to=dt.datetime(2026, 12, 1, tzinfo=dt.UTC)))
    db_session.commit()
    _address(db_session, row.invoice_recipient_contact_id, AddressType.DOMICILE, street="Neue Strasse", primary=False)
    seed_plate(db_session, vehicle_id=row.vehicle_id, group_id=betrieb.group_id, plate="BE 999",
               valid_from=dt.date(2026, 12, 1))

    again = _billing(client, betrieb, str(row.id))["package"]
    assert again == kept
    assert again["invoiceRecipientAddress"]["street"] == "Industriestrasse"
    assert again["vehiclePlate"] == "ZH 123456"


def test_d2_without_billing_address_the_domicile_one_is_taken(client, db_session, betrieb, tech):  # noqa: F811
    def before(row: ServiceOrder) -> None:
        # A billing address that is closed is not usable: the domicile address is taken.
        _address(db_session, row.invoice_recipient_contact_id, AddressType.BILLING, street="Alter Weg",
                 valid_to=dt.datetime(2026, 1, 1, tzinfo=dt.UTC))

    _, billing = _release(client, db_session, betrieb, tech, before=before)

    assert billing["package"]["invoiceRecipientAddressKind"] == "domicile"
    assert billing["package"]["invoiceRecipientAddress"]["street"] == "Industriestrasse"


def test_d2_without_any_address_it_warns_and_the_package_says_no_address(client, db_session, betrieb, tech):  # noqa: F811
    order = _worked(client, db_session, betrieb, tech)
    _ok(_choose(client, betrieb, order["id"], _labour(order)[0]["id"], "counted"))
    row = _order_row(db_session, order["id"])
    db_session.execute(update(ContactAddress).where(ContactAddress.contact_id == row.invoice_recipient_contact_id)
                       .values(do_not_use=True, do_not_use_reason="Umgezogen"))
    db_session.commit()

    review = _billing(client, betrieb, order["id"])
    assert [w["reason"] for w in review["warnings"]] == [WARN_NO_ADDRESS]
    assert review["stops"] == []
    _ok(_ready(client, betrieb, order["id"]), 201)

    package = _billing(client, betrieb, order["id"])["package"]
    assert package["invoiceRecipientAddressKind"] == "none"
    assert package["invoiceRecipientAddress"] is None
    # No plate recorded for the car: the package keeps none, and says so by null.
    assert package["vehiclePlate"] is None
    db_session.expire_all()
    stored = db_session.scalars(select(ServiceOrderBillingPackage)).one()
    assert stored.invoice_recipient_address is None


def test_d1_the_latest_done_or_clock_end_else_the_rechnungsbereit_day(client, db_session, betrieb, tech):  # noqa: F811
    """D1 = A, worked on the order's own rows: a clock ending after «done» wins; with neither,
    the day of «Rechnungsbereit» (`now`), each as the Europe/Zurich day."""

    order = _worked(client, db_session, betrieb, tech)
    position = _labour(order)[0]["id"]
    row = _order_row(db_session, order["id"])
    now = dt.datetime(2026, 12, 8, 23, 30, tzinfo=dt.UTC)  # 9.12. in Zurich

    def date() -> dt.date:
        db_session.expire_all()
        rows = read_rows(db_session, row)
        return work_date_of(db_session, order=row, jobs=[j for j in rows.every_job if j.removed_at is None],
                            positions=rows.positions, now=now)

    db_session.execute(update(ServiceOrderPosition).where(ServiceOrderPosition.id == uuid.UUID(position))
                       .values(done_at=dt.datetime(2026, 12, 2, 10, 0, tzinfo=dt.UTC)))
    db_session.commit()
    _set_clocks(db_session, position, (T0, dt.datetime(2026, 12, 3, 22, 15, tzinfo=dt.UTC)))
    assert date() == dt.date(2026, 12, 3)  # the clock's end, 23:15 in Zurich

    _set_clocks(db_session, position, (T0, T0 + dt.timedelta(minutes=10)))
    assert date() == dt.date(2026, 12, 2)  # «done» is the latest now

    # With no billed work done or clocked (here: no job billed), the release day.
    db_session.expire_all()
    rows = read_rows(db_session, row)
    assert work_date_of(db_session, order=row, jobs=[], positions=rows.positions, now=now) == dt.date(2026, 12, 9)


def test_the_plate_read_is_audited_as_the_billing_packages(client, db_session, betrieb, tech):  # noqa: F811
    seen: dict = {}

    def before(row: ServiceOrder) -> None:
        seen["vehicle_id"] = row.vehicle_id
        seed_plate(db_session, vehicle_id=row.vehicle_id, group_id=betrieb.group_id, plate="ZH 123456")

    _release(client, db_session, betrieb, tech, before=before)
    db_session.expire_all()
    rows = db_session.scalars(select(AuditEvent).where(AuditEvent.entity_id == seen["vehicle_id"],
                                                       AuditEvent.action == "plate_read_in_house")).all()
    assert [r.reason for r in rows] == ["billing_package"]


def test_a_version_made_before_reads_its_contents_as_not_recorded(client, db_session, betrieb, tech):  # noqa: F811
    """The columns are new: a version from before this change keeps `contentsRecorded` false and
    null fields, never filled in afterwards (the table is append-only)."""

    _, billing = _release(client, db_session, betrieb, tech)
    columns = ServiceOrderBillingPackage.__table__.c
    assert not columns.contents_recorded.nullable and columns.contents_recorded.server_default is not None
    for name in ("work_date", "invoice_recipient_address_kind", "invoice_recipient_address", "vehicle_id",
                 "vehicle_vin", "vehicle_plate", "vehicle_mileage"):
        assert columns[name].nullable, name
    assert billing["package"]["contentsRecorded"] is True
