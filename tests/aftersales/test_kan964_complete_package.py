"""KAN-964 criterion 7: the package is complete (ADR-278 (4), ADR-327; slice 1 check 54; slice 2
section 3.8 and check 135; Anto's answers of 2026-12-08, D1 = A and D2 = A).

- Each version keeps the day the work was finished (the latest «done» or clock end of the billed
  work, the Europe/Zurich day; else the «Rechnungsbereit» day), the invoice recipient with name and
  address as they are then (billing if usable, else domicile, else «keine Adresse» with a warning),
  the payer, the car (its record, VIN and the order's latest mileage reading then) and per line
  the quantity, its unit, the article and the cost (article and cost null until the article
  position, criterion 1).
- Check 54: changing the contact or the car afterwards changes no version.
- The plate (Anto's D4 = A): the car's current plate, read once from Vehicle's register; also after
  the car left. Since KAN-1129 (superseding ADR-085) a plain read that writes no audit row.
- A vehicle record Vehicle cannot read is refused with 409, never a 500.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import select, update

from app.aftersales.models.service_billing import PaymentTermsSource, ServiceOrderBillingPackage
from app.aftersales.models.service_order import JobAnswerState, ServiceOrder, ServiceOrderJob, ServiceOrderPosition
from app.aftersales.models.service_stay import DepartureKind, ServiceOrderStay, ServiceStay
from app.aftersales.public import SERVICE_ORDER_READY_FOR_BILLING_EVENT
from app.aftersales.services import billing as billing_service
from app.aftersales.services.billing_package import mileage_of, work_date_of
from app.aftersales.services.workshop_status import read_rows
from app.contact.models.contact import AddressType, Contact, ContactAddress
from app.core.audit_model import AuditEvent
from app.core.outbox_model import OutboxMessage
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.public import get_vehicle_summaries
from tests.aftersales.service_order_support import add_job, add_position, labour_by_time
from tests.aftersales.test_kan816_ready_for_billing import (  # noqa: F401 — the fixtures, by name
    T0,
    _accept,
    _billing,
    _choose,
    _clock,
    _done,
    _labour,
    _ok,
    _order_read,
    _ready,
    _set_clocks,
    _worked,
    betrieb,
    tech,
)
from tests.aftersales.test_kan964_take_back import _take_back
from tests.plate_support import seed_plate
from tests.vin_support import unique_vin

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
    assert (package["vehicleVin"], package["vehicleMileage"]) == (vin, 42_000)
    assert package["vehiclePlate"] == "ZH 123456"
    # The versions list shows what the version kept.
    listed = billing["packageVersions"][0]
    assert (listed["workDate"], listed["vehicleVin"], listed["invoiceRecipientAddressKind"]) == (
        "2026-12-01", vin, "billing")
    # The fact carries the same package (Finance reads nothing from today's data).
    db_session.expire_all()
    fact = db_session.scalars(select(OutboxMessage).where(
        OutboxMessage.event_type == SERVICE_ORDER_READY_FOR_BILLING_EVENT)).one()
    carried = fact.payload["payload"]["billingPackage"] if "payload" in fact.payload else fact.payload["billingPackage"]
    assert carried["workDate"] == "2026-12-01" and carried["vehicleMileage"] == 42_000
    assert carried["invoiceRecipientAddress"]["street"] == "Buchhaltungsweg"
    assert order["state"] == "ready_for_billing"


def test_each_line_keeps_quantity_and_unit_and_carries_article_and_cost(client, db_session, betrieb, tech):  # noqa: F811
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
    # The contact is renamed and moves; the car's record gets another VIN; the stay's reading is
    # corrected to another figure.
    db_session.execute(update(Contact).where(Contact.id == row.invoice_recipient_contact_id)
                       .values(company_name="Muster Holding AG"))
    db_session.execute(update(VehicleMdm).where(VehicleMdm.id == row.vehicle_id).values(vin=unique_vin()))
    db_session.execute(update(ContactAddress).where(ContactAddress.contact_id == row.invoice_recipient_contact_id)
                       .values(valid_to=dt.datetime(2026, 12, 1, tzinfo=dt.UTC)))
    db_session.execute(update(ServiceStay).where(ServiceStay.id.in_(
        select(ServiceOrderStay.stay_id).where(ServiceOrderStay.service_order_id == row.id))).values(arrival_mileage=99_999))
    db_session.commit()
    _address(db_session, row.invoice_recipient_contact_id, AddressType.DOMICILE, street="Neue Strasse", primary=False)
    # The car gets a new plate from 1.12.
    seed_plate(db_session, vehicle_id=row.vehicle_id, group_id=betrieb.group_id, plate="BE 999",
               valid_from=dt.date(2026, 12, 1))

    again = _billing(client, betrieb, str(row.id))["package"]
    assert again == kept
    assert again["invoiceRecipientAddress"]["street"] == "Industriestrasse"
    assert again["vehicleMileage"] == 42_000
    assert again["vehiclePlate"] == "ZH 123456"
    assert again["invoiceRecipientLabel"] == "Muster AG" and again["vehicleVin"] == kept["vehicleVin"]


def test_check_54_the_mileage_is_the_orders_latest_reading_at_that_moment():
    """The latest stay's departure reading once the car has left, else its arrival reading."""

    def stay(arrival: int, departure: int | None = None):
        return SimpleNamespace(arrival_mileage=arrival, departure_mileage=departure)

    assert mileage_of([]) is None
    assert mileage_of([stay(42_000)]) == 42_000
    assert mileage_of([stay(42_000, 42_015)]) == 42_015
    # A second stay (the car came back): its own readings, not the first stay's.
    assert mileage_of([stay(42_000, 42_015), stay(42_310)]) == 42_310


def test_a_vehicle_record_vehicle_cannot_read_is_refused_never_a_500(client, db_session, betrieb, tech, monkeypatch):  # noqa: F811
    order = _worked(client, db_session, betrieb, tech)
    _ok(_choose(client, betrieb, order["id"], _labour(order)[0]["id"], "counted"))
    monkeypatch.setattr(billing_service, "get_vehicle_summaries", lambda db, ids: {})

    refused = _ready(client, betrieb, order["id"])

    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"]["reason"] == "service_order_billing_vehicle_record_missing"
    db_session.expire_all()
    assert db_session.scalars(select(ServiceOrderBillingPackage)).all() == []


def test_d2_without_billing_address_the_domicile_one_is_taken(client, db_session, betrieb, tech):  # noqa: F811
    def before(row: ServiceOrder) -> None:
        # A billing address that is closed is not usable: the domicile address is taken.
        _address(db_session, row.invoice_recipient_contact_id, AddressType.BILLING, street="Alter Weg",
                 valid_to=dt.datetime(2026, 1, 1, tzinfo=dt.UTC))

    _, billing = _release(client, db_session, betrieb, tech, before=before)

    assert billing["package"]["invoiceRecipientAddressKind"] == "domicile"
    assert billing["package"]["invoiceRecipientAddress"]["street"] == "Industriestrasse"


def test_kan1266_the_review_names_the_address_the_invoice_would_go_to_today(client, db_session, betrieb, tech):  # noqa: F811
    """«Abschluss» shows it before «Rechnungsbereit»: the address the package would keep now."""

    order = _worked(client, db_session, betrieb, tech)
    row = _order_row(db_session, order["id"])
    shown = _billing(client, betrieb, order["id"])["invoiceRecipientAddress"]
    assert (shown["kind"], shown["street"]) == ("domicile", "Industriestrasse")

    _address(db_session, row.invoice_recipient_contact_id, AddressType.BILLING, street="Buchhaltungsweg")
    shown = _billing(client, betrieb, order["id"])["invoiceRecipientAddress"]
    assert (shown["kind"], shown["street"], shown["postalCode"]) == ("billing", "Buchhaltungsweg", "3011")


def test_d2_without_any_address_it_warns_and_the_package_says_no_address(client, db_session, betrieb, tech):  # noqa: F811
    order = _worked(client, db_session, betrieb, tech)
    _ok(_choose(client, betrieb, order["id"], _labour(order)[0]["id"], "counted"))
    row = _order_row(db_session, order["id"])
    db_session.execute(update(ContactAddress).where(ContactAddress.contact_id == row.invoice_recipient_contact_id)
                       .values(do_not_use=True, do_not_use_reason="Umgezogen"))
    db_session.commit()

    review = _billing(client, betrieb, order["id"])
    assert [w["reason"] for w in review["warnings"]] == [WARN_NO_ADDRESS]
    assert review["invoiceRecipientAddress"] is None
    assert review["stops"] == []
    _ok(_ready(client, betrieb, order["id"]), 201)

    package = _billing(client, betrieb, order["id"])["package"]
    assert package["invoiceRecipientAddressKind"] == "none"
    assert package["invoiceRecipientAddress"] is None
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
        return work_date_of(db_session, order=row,
                            billed_job_ids={j.id for j in rows.every_job if j.answer_state is JobAnswerState.ACCEPTED},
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
    assert work_date_of(db_session, order=row, billed_job_ids=set(), positions=rows.positions, now=now) == dt.date(2026, 12, 9)


def test_a_declined_jobs_later_done_or_clock_end_is_left_out_of_the_work_date(client, db_session, betrieb, tech):  # noqa: F811
    """KAN-1099 (D1 = A through `_billed_jobs`): only billed work dates the package. A job whose
    work was done and clocked later but that the customer declined is not billed, so its «done» and
    its clock end leave the work date alone."""

    order = _worked(client, db_session, betrieb, tech)
    billed_position = _labour(order)[0]["id"]
    # Job B: accepted, clocked and done by Marco — then its later dates, and the customer's «no».
    order = add_job(client, betrieb, _order_read(client, betrieb, order["id"]), name="Scheibenwischer")
    job_b = order["jobs"][-1]["id"]
    order = _ok(add_position(client, betrieb, order, job_b, **labour_by_time(betrieb, "0.5")), 201)
    order = _accept(client, betrieb, order, job_b)
    declined_position = _labour(order, job=1)[0]["id"]
    _clock(client, betrieb, tech, declined_position)
    _done(client, betrieb, tech, order["id"], declined_position)
    later = dt.datetime(2027, 1, 5, 10, 0, tzinfo=dt.UTC)
    _set_clocks(db_session, declined_position, (later - dt.timedelta(minutes=20), later))
    db_session.execute(update(ServiceOrderPosition).where(ServiceOrderPosition.id == uuid.UUID(declined_position))
                       .values(done_at=later))
    # «done» of the billed work at 23:30 UTC on 30.11. is 1.12. in Zurich.
    db_session.execute(update(ServiceOrderPosition).where(ServiceOrderPosition.id == uuid.UUID(billed_position))
                       .values(done_at=dt.datetime(2026, 11, 30, 23, 30, tzinfo=dt.UTC)))
    db_session.execute(update(ServiceOrderJob).where(ServiceOrderJob.id == uuid.UUID(job_b))
                       .values(answer_state=JobAnswerState.DECLINED))
    db_session.commit()
    _ok(_choose(client, betrieb, order["id"], billed_position, "counted"))

    _ok(_ready(client, betrieb, order["id"]), 201)

    package = _billing(client, betrieb, order["id"])["package"]
    assert job_b not in {line["jobId"] for line in package["lines"]}  # declined: not billed
    assert package["workDate"] == "2026-12-01"  # with job B billed it would be 2027-01-05


def test_a_version_made_before_reads_its_contents_as_not_recorded(client, db_session, betrieb, tech):  # noqa: F811
    """A version from before this change (written here as the old code wrote it) keeps
    `contentsRecorded` false and null fields through the API; nothing fills them in."""

    order = _worked(client, db_session, betrieb, tech)
    row = _order_row(db_session, order["id"])
    db_session.add(ServiceOrderBillingPackage(
        tenant_id=row.tenant_id, service_order_id=row.id, version_number=1, made_at=T0, made_by=uuid.uuid4(),
        payer="customer", invoice_recipient_contact_id=row.invoice_recipient_contact_id,
        invoice_recipient_label="Muster AG", lines=[], vat_lines=[], net=Decimal("0.00"), vat=Decimal("0.00"),
        total=Decimal("0.00"), rounding=Decimal("0.00"), rounded_total=Decimal("0.00"), payment_terms_days=30,
        payment_terms_source=PaymentTermsSource.DEALERSHIP_DEFAULT,
    ))
    db_session.commit()

    listed = _billing(client, betrieb, order["id"])["packageVersions"]
    assert len(listed) == 1
    assert (listed[0]["workDate"], listed[0]["invoiceRecipientAddressKind"], listed[0]["invoiceRecipientAddress"],
            listed[0]["vehicleVin"], listed[0]["vehicleMileage"]) == (None, None, None, None, None)
    db_session.expire_all()
    assert db_session.scalars(select(ServiceOrderBillingPackage)).one().contents_recorded is False


def test_d4_the_package_keeps_the_plate_and_its_read_goes_into_no_audit_log(client, db_session, betrieb, tech):  # noqa: F811
    """D4 = A: «Rechnungsbereit» keeps the car's current plate; since KAN-1129 the read writes no
    audit row (the vehicle's audit rows are its plate's recording only)."""

    seen: dict = {}

    def before(row: ServiceOrder) -> None:
        seen["vehicle_id"] = row.vehicle_id
        seed_plate(db_session, vehicle_id=row.vehicle_id, group_id=betrieb.group_id, plate="ZH 123456")
        db_session.commit()
        seen["audit_rows"] = len(db_session.scalars(select(AuditEvent).where(
            AuditEvent.entity_id == row.vehicle_id)).all())

    _, billing = _release(client, db_session, betrieb, tech, before=before)
    assert billing["package"]["vehiclePlate"] == "ZH 123456"
    db_session.expire_all()
    assert len(db_session.scalars(select(AuditEvent).where(AuditEvent.entity_id == seen["vehicle_id"])).all()) == (
        seen["audit_rows"]
    )


def test_d4_a_car_without_a_current_plate_is_kept_without_one(client, db_session, betrieb, tech):  # noqa: F811
    _, billing = _release(client, db_session, betrieb, tech)

    assert billing["package"]["vehiclePlate"] is None
    assert billing["package"]["vehiclePlateRecorded"] is True
    assert billing["packageVersions"][0]["vehiclePlate"] is None
    assert billing["packageVersions"][0]["vehiclePlateRecorded"] is True


def test_d4_a_version_of_pr_2_reads_its_plate_as_not_recorded(client, db_session, betrieb, tech):  # noqa: F811
    """A version made between PR-2 and PR-3 kept its contents but was never asked the plate:
    `vehiclePlateRecorded` false, so the screen says «nicht festgehalten», not «ohne Kontrollschild»."""

    order = _worked(client, db_session, betrieb, tech)
    row = _order_row(db_session, order["id"])
    vin = get_vehicle_summaries(db_session, [row.vehicle_id])[row.vehicle_id].vin
    db_session.add(ServiceOrderBillingPackage(
        tenant_id=row.tenant_id, service_order_id=row.id, version_number=1, made_at=T0, made_by=uuid.uuid4(),
        payer="customer", invoice_recipient_contact_id=row.invoice_recipient_contact_id,
        invoice_recipient_label="Muster AG", lines=[], vat_lines=[], net=Decimal("0.00"), vat=Decimal("0.00"),
        total=Decimal("0.00"), rounding=Decimal("0.00"), rounded_total=Decimal("0.00"), payment_terms_days=30,
        payment_terms_source=PaymentTermsSource.DEALERSHIP_DEFAULT, contents_recorded=True,
        work_date=dt.date(2026, 12, 8), invoice_recipient_address_kind="none", vehicle_id=row.vehicle_id,
        vehicle_vin=vin, vehicle_mileage=42_000,
    ))
    db_session.commit()

    listed = _billing(client, betrieb, order["id"])["packageVersions"][0]
    assert (listed["vehicleVin"], listed["vehiclePlate"], listed["vehiclePlateRecorded"]) == (vin, None, False)


def test_d4_after_the_car_left_a_new_version_still_keeps_the_plate(client, db_session, betrieb, tech):  # noqa: F811
    """Taken back after the car left (ruling 207) and released again: the new version reads the
    plate once more (D4 = A covers it), while the car is no longer in the house."""

    seen: dict = {}

    def before(row: ServiceOrder) -> None:
        seen["row"] = row
        seed_plate(db_session, vehicle_id=row.vehicle_id, group_id=betrieb.group_id, plate="ZH 123456")

    _release(client, db_session, betrieb, tech, before=before)
    row = seen["row"]
    db_session.execute(update(ServiceStay).where(ServiceStay.id.in_(
        select(ServiceOrderStay.stay_id).where(ServiceOrderStay.service_order_id == row.id))).values(
        departed_at=dt.datetime.now(dt.UTC), departure_kind=DepartureKind.HANDOVER, departure_mileage=42_015))
    db_session.commit()
    _ok(_take_back(client, betrieb, str(row.id), "Kunde wünscht eine andere Adresse"))
    _ok(_ready(client, betrieb, str(row.id)), 201)

    versions = _billing(client, betrieb, str(row.id))["packageVersions"]
    assert [(v["version"], v["vehiclePlate"], v["vehicleMileage"]) for v in versions] == [
        (1, "ZH 123456", 42_000), (2, "ZH 123456", 42_015)]
