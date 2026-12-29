"""The workshop order (KAN-810, AS1-07; Aftersales build slice 1, sections
3.1 to 3.3; ADR-212, ADR-215).

Three tables, all Aftersales' own:

- `service_order` — the order for a customer's car: its number from the
  Betrieb's `service_order` range (ADR-109), its state (table 3.1), the
  location and day it is priced at, and the people and the car it is for.
  The contact (the customer), the invoice recipient and the driver are
  contacts, which `contact` owns (group-scoped, ADR-014); the car is a
  vehicle-mdm record, which `vehicle` owns; the location is platform's. Each
  is the three-column pattern (rule 2): a plain GUID with its owner, a label
  and when the label was read — never a foreign key.
- `service_order_job` — a job on the order: a name, the billing category
  (one value in this slice, section 10: a field from the first day, later
  slices add values) and the customer's answer (table 3.2; recorded with
  KAN-811).
- `service_order_position` — what a job holds (table 3.3): labour at a
  fixed price, labour by time, text, or an article (KAN-964 PR-4; slice 2,
  section 3.3).

**The order is the aggregate** (KAN-810): it alone carries a `version`.
Every change to the order, a job or a position moves it and takes
`If-Match` with it, so two advisors editing one order never overwrite each
other silently. Jobs and positions are unversioned child rows.

**A price is kept as typed** (decision 15, ADR-215): `unit_price` with
`price_entered` (net or gross) and the VAT rate it was typed under; the
other figure follows from `app.core.money.Price`, never stored. A workshop
order may show net and gross (ADR-212); there is no `vatTreatment`.

**Labour time** (ruling 183): typed in the Betrieb's unit at the order's
location — hours, or work units with the work units per hour in force — and
kept with that unit and that number, so a later change of the setting
changes no position (check 48). The amount is always hours × the hourly
rate (`app.core.money.labour_hours`).

**The rate keeps its source** (check 11): a labour price proposed from the
Betrieb's labour rates names whether it came from an agreement with the
invoice recipient or from the category rate, and the platform row it came
from; a typed price says so.

No workshop status, reception field or clock lives here (ADR-213): those
are the stay's and the clock's, worked out on read (section 3.9).
"""

import datetime as dt
import enum
import uuid
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    false,
    func,
    select,
    text,
)
from sqlalchemy.orm import Mapped, column_property, mapped_column
from sqlalchemy.sql.elements import ColumnElement

from app.aftersales.models.service_stay import ServiceOrderWorkshopStatus
from app.aftersales.models.work_needs import NEED_LABEL_LENGTH, JobNeedsSource, NeedsMixin, needs_checks
from app.core.append_only import refuse_changes_on
from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, VersionedMixin
from app.core.enum_type import StoredEnum
from app.core.money import PriceEntry
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.types import GUID, UTCDateTime
from app.db import Base

# A unit price carries up to four decimals (decision 23); a VAT rate is a percentage.
UNIT_PRICE_TYPE = Numeric(12, 4)
VAT_RATE_TYPE = Numeric(5, 2)
# Labour time is typed with two decimals, in hours or in work units (ruling 183).
TIME_TYPE = Numeric(9, 2)
# KAN-964 PR-4: an article's quantity in its unit, three decimals (ADR-261 (1)).
QUANTITY_TYPE = Numeric(12, 3)
# Parts' unit name (`parts_unit.name`) as the line keeps it.
UNIT_LABEL_LENGTH = 100
# Parts' article number (`parts_article.number`) as the line keeps it.
ARTICLE_NUMBER_LENGTH = 60
WORK_UNITS_PER_HOUR_TYPE = Numeric(7, 2)

LABEL_LENGTH = 200
# KAN-1005 (ruling 211): the reason of a «done for» at the desk.
DONE_REASON_LENGTH = 500


class ServiceOrderState(str, enum.Enum):
    """Table 3.1. «Offered», «lost» and «closed» exist in Part A and are not
    reached in this slice; they join with the slices that reach them."""

    DRAFT = "draft"
    ACCEPTED = "accepted"
    READY_FOR_BILLING = "ready_for_billing"
    CANCELLED = "cancelled"


class JobAnswerState(str, enum.Enum):
    """Table 3.2: the customer's answer on a job. Recorded with KAN-811;
    «stopped» is a mark an accepted or declined job carries (KAN-811)."""

    DRAFT = "draft"
    WAITING = "waiting"
    ACCEPTED = "accepted"
    DECLINED = "declined"


class AnswerResult(str, enum.Enum):
    """What the customer said to a job (table 3.2; KAN-811)."""

    ACCEPTED = "accepted"
    DECLINED = "declined"


class AnswerChannel(str, enum.Enum):
    """How the answer came (table 3.2): at the desk, by phone, by a message."""

    DESK = "desk"
    PHONE = "phone"
    MESSAGE = "message"


class BillingCategory(str, enum.Enum):
    """Who pays a job (section 10). One value in this slice; warranty,
    goodwill, free service and internal come with the slice «payers»."""

    CUSTOMER = "customer"


class PositionKind(str, enum.Enum):
    LABOUR_FIXED = "labour_fixed"
    LABOUR_TIME = "labour_time"
    TEXT = "text"
    # KAN-964 PR-4 (slice 2, section 3.3; ADR-275 (1)): a part — one line per item the customer
    # answers, never split or merged because of its supply.
    ARTICLE = "article"


class PositionState(str, enum.Enum):
    """Table 3.3: labour is open or done (KAN-814); a text position is always open."""

    OPEN = "open"
    DONE = "done"


class LabourTimeUnit(str, enum.Enum):
    """The unit a labour time was typed in (ruling 183), kept per position."""

    HOURS = "hours"
    WORK_UNITS = "work_units"


class RateSource(str, enum.Enum):
    """Where a labour position's price came from (check 11)."""

    # A fixed rate agreed with the invoice recipient (platform's labour_rate_agreement).
    AGREEMENT = "agreement"
    # The category's rate at the order's location on the order's day (platform's labour_rate).
    CATEGORY_RATE = "category_rate"
    # Typed by the advisor.
    TYPED = "typed"


class ArticlePriceSource(str, enum.Enum):
    """Where an article position's price came from (ruling 18: the line names its source;
    decision 105's order — Parts' `PriceSource` — or typed by the advisor)."""

    MANUAL = "manual"
    LIST = "list"
    PURCHASE_MARKUP = "purchase_markup"
    TYPED = "typed"


class OrderPaymentTerms(str, enum.Enum):
    """The payment terms of a workshop order (decision 74; KAN-816): the contact's vocabulary
    (`contact.public`'s `PaymentTerms`, FR-17), so Finance reads one set of values. «At
    pick-up» is `on_delivery`, shown in the workshop as «Bei Abholung» (KAN-816 Q2)."""

    PREPAYMENT = "prepayment"
    NET_10 = "net_10"
    NET_30 = "net_30"
    NET_60 = "net_60"
    ON_DELIVERY = "on_delivery"


class ServiceOrder(PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "service_order"
    __table_args__ = (
        UniqueConstraint("tenant_id", "order_number", name="uq_service_order_tenant_id_order_number"),
        Index("ix_service_order_tenant_id_created_at", "tenant_id", "created_at"),
        # KAN-812: D1's chips «arriving today» and «pick-up today» ask the appointment.
        Index("ix_service_order_tenant_id_drop_off_at", "tenant_id", "drop_off_at"),
        Index("ix_service_order_tenant_id_pick_up_at", "tenant_id", "pick_up_at"),
        CheckConstraint(
            "drop_off_at IS NULL OR pick_up_at IS NULL OR drop_off_at < pick_up_at",
            name="ck_service_order_appointment_order",
        ),
        # KAN-862 (ADR-242 (2)): an order names its car by its record, or before the VIN by its configuration.
        CheckConstraint(
            "vehicle_id IS NOT NULL OR vehicle_configuration_id IS NOT NULL", name="ck_service_order_names_a_car"
        ),
    )

    order_number: Mapped[str] = mapped_column(String(16), nullable=False, info=IDENTIFIER_TEXT)
    state: Mapped[ServiceOrderState] = mapped_column(
        StoredEnum(ServiceOrderState, length=24), nullable=False, default=ServiceOrderState.DRAFT
    )

    # The location the order is priced at, and the day (Swiss time) it was opened: the labour
    # rate is the one of the order's location on the order's day (check 11).
    location_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (Location.id). No DB-level FK."
    )
    location_label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    location_label_refreshed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    order_date: Mapped[dt.date] = mapped_column(Date(), nullable=False)

    # The customer: the contact the order is for.
    contact_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True, comment="Owned by the contact context (group-scoped). No DB-level FK."
    )
    contact_label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    contact_label_refreshed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)

    invoice_recipient_contact_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True, comment="Owned by the contact context (group-scoped). No DB-level FK."
    )
    invoice_recipient_label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    invoice_recipient_label_refreshed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)

    driver_contact_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the contact context (group-scoped). No DB-level FK."
    )
    driver_label: Mapped[str | None] = mapped_column(String(LABEL_LENGTH), nullable=True)
    driver_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    # The car's record; empty while the car has no VIN (KAN-862, ADR-242): «VIN fehlt» is
    # `vehicle_id IS NULL`, worked out, never stored. Then the configuration in mode record names
    # the car (Stammnummer, type approval or brand, model and type, and its plate).
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the vehicle context (VehicleMdm.id). No DB-level FK."
    )
    vehicle_configuration_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True,
        comment="Owned by the vehicle context (VehicleConfiguration.id, mode record). No DB-level FK.",
    )
    vehicle_label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    vehicle_label_refreshed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    # KAN-942: the car is named by its plate, so its VIN (or a pre-1981 chassis number) is a copy of its
    # own beside the label, written and refreshed with it; null before the VIN.
    vehicle_vin: Mapped[str | None] = mapped_column(String(17), nullable=True, info=IDENTIFIER_TEXT)

    # The responsible advisor (KAN-866): a user who acts in the Betrieb — the creator by
    # default, a colleague after a change or a hand-over, nobody once a leaver's open orders
    # went to the unassigned queue (D-A-35, as Sales' responsible seller). `created_by` stays
    # who typed the order. Platform's user, by the three-column pattern (rule 2).
    advisor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    advisor_label: Mapped[str | None] = mapped_column(String(LABEL_LENGTH), nullable=True)
    advisor_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    # The appointment (KAN-812; decision 12): drop-off and pick-up time are the order's, and
    # the slot reserved in the planner carries the same time — one fact, moved in one step.
    # The booking ids are planning's (`planning_booking.id`); the slot itself, its resources
    # and its state are read from Aftersales' projection of planning's facts.
    drop_off_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    pick_up_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    drop_off_booking_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the planning context (Booking.id). No DB-level FK."
    )
    pick_up_booking_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the planning context (Booking.id). No DB-level FK."
    )

    # Cancel, with a reason (table 3.1; check 10: who, when and why).
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # KAN-816 (section 3.1, version 0.6): the cost ceiling «Kostendach», CHF incl. VAT, typed at
    # the desk; empty means none. A customer's total above it warns at «Rechnungsbereit».
    cost_ceiling: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    # KAN-816 (decision 74): the payment terms typed on the order; empty: they are read from the
    # invoice recipient, else the Betrieb's default (ruling 186). A change keeps the name, the
    # time and the value before in the order's history. With a Kreditsperre they are «at
    # pick-up» and locked, whatever is stored here (ruling 1).
    payment_terms: Mapped[OrderPaymentTerms | None] = mapped_column(
        StoredEnum(OrderPaymentTerms, length=20), nullable=True
    )
    # «Rechnungsbereit» confirmed (KAN-816): who and when; the package is its own record.
    ready_for_billing_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    ready_for_billing_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )


# KAN-813, criterion 5: the order's workshop status as the list reads, sorts and filters it — a
# read-only expression over its projection (`service_order_workshop_status`, one row per order,
# written by `services/workshop_status.refresh` alone). Not a column of the order: nothing can set
# it through the order (ADR-213: «never a status column on the order»).
# KAN-862 (ADR-242 (3)): «VIN fehlt» — the order names a car that has no record yet. Worked out
# on read, never stored; mapped so the list-query layer sorts, filters and pages it like a column.
ServiceOrder.vin_missing = column_property(  # type: ignore[attr-defined]
    ServiceOrder.vehicle_id.is_(None).label("vin_missing"),
    deferred=False,
)


ServiceOrder.workshop_status = column_property(  # type: ignore[attr-defined]
    select(ServiceOrderWorkshopStatus.status)
    .where(ServiceOrderWorkshopStatus.service_order_id == ServiceOrder.id)
    .correlate_except(ServiceOrderWorkshopStatus)
    .scalar_subquery()
    .label("workshop_status"),
    deferred=False,
)


class ServiceOrderJob(NeedsMixin, PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "service_order_job"
    __table_args__ = (
        *needs_checks("service_order_job"),
        # KAN-1389 (ADR-517): the hours to plan, typed by the advisor, are above zero.
        CheckConstraint("hours_to_plan IS NULL OR hours_to_plan > 0", name="ck_service_order_job_hours_to_plan"),
        # A kind of work picked keeps the name it was picked under.
        CheckConstraint(
            "(work_kind_id IS NULL) = (work_kind_label IS NULL)", name="ck_service_order_job_work_kind"
        ),
        CheckConstraint(
            "(addition_of_job_id IS NULL) = (addition_number IS NULL)",
            name="ck_service_order_job_addition",
        ),
        Index(
            "uq_service_order_job_addition_number", "service_order_id", "addition_number", unique=True,
            postgresql_where=text("addition_number IS NOT NULL"),
            sqlite_where=text("addition_number IS NOT NULL"),
        ),
    )

    service_order_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order.id"), nullable=False, index=True
    )
    sort_index: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    billing_category: Mapped[BillingCategory] = mapped_column(
        StoredEnum(BillingCategory, length=16), nullable=False, default=BillingCategory.CUSTOMER
    )
    answer_state: Mapped[JobAnswerState] = mapped_column(
        StoredEnum(JobAnswerState, length=16), nullable=False, default=JobAnswerState.DRAFT
    )
    answered_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    answered_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)

    # «Stopped» (table 3.2, ruling 48, decision 54; KAN-811): the customer stopped an
    # accepted job after work started. `hours_billed` is the advisor's choice: true keeps
    # the job accepted with what was done, false declines it (the hours stay a cost).
    # A stopped job is never changed, answered or clocked again.
    stopped_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    stopped_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    hours_billed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    # «Removed» (ADR-278 (2), check 213; KAN-1005): a job that has an answer is never deleted.
    # «Delete» marks it removed: its answers, their lines and its history stay; its positions
    # go, as before (what the customer answered is kept in the answer's lines). A removed job
    # is in no read, total, list or planner of the order (`live_job`), and is never changed
    # again. A job without an answer is still deleted.
    removed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    removed_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )

    # «Ergänzung n» (KAN-1005 PR-6; ruling 188, D3 = A, check 136; ADR-332): a job opened by an
    # asked addition to an accepted job — the extra quantity of a line, or a new line, moves here
    # and only this job waits for the customer's answer. `addition_number` is n, counted per
    # order over every job ever opened so (removed ones too), so a number is never reused. The
    # screens show «Ergänzung n: <name>» in the user's language; `name` stays the accepted job's.
    addition_of_job_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("service_order_job.id"), nullable=True, index=True
    )
    addition_number: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # KAN-1389 (slice 6, 3.1; ADR-517): what the job needs (`NeedsMixin`, its qualifications in
    # `service_order_job_qualification`) and where that came from — a package, a kind of work, or
    # the advisor; None: nobody gave the job any, «Anforderungen unbekannt» (ruling 31).
    needs_source: Mapped[JobNeedsSource | None] = mapped_column(
        StoredEnum(JobNeedsSource, length=16), nullable=True
    )
    # The kind of work picked (ruling 31) and its name then: a copy, as the needs it brought are.
    # The kind may be deleted since; the job keeps what was picked.
    work_kind_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="The service_work_kind picked (same context); no FK: a kind may be deleted."
    )
    work_kind_label: Mapped[str | None] = mapped_column(String(NEED_LABEL_LENGTH), nullable=True)
    # The hours to plan the advisor typed (a wish «nach Aufwand», ruling 279); they replace the
    # labour time sold. None: the planner plans the time sold, else one step of the grid.
    hours_to_plan: Mapped[Decimal | None] = mapped_column(TIME_TYPE, nullable=True)


def live_job() -> ColumnElement[bool]:
    """The condition every read of an order's jobs carries: not removed (ADR-278 (2))."""

    return ServiceOrderJob.removed_at.is_(None)


class ServiceOrderJobAnswer(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """One answer of the customer to a job (KAN-811; table 3.2, checks 3 to 5).

    Its own record, never changed — and refused by the database (ADR-276, KAN-1005): an
    UPDATE or DELETE of a row raises. A job that has an answer is never deleted, only
    marked removed (ADR-278 (2)), so its answers stay. Each answer keeps the job's lines as
    they stood (`ServiceOrderJobAnswerLine`, ADR-278 (1)), so «accepted before: CHF x»
    (ruling 30) and who answered how and when are read from here, never typed.
    `amount_net`/`amount_gross` are the job's amount the customer said yes to, to the
    Rappen — null when the job had no price yet (ruling 167): such a job never waits
    again for a price entered later (ruling 172). The job's `answer_state` is the
    current state; «wartet auf Antwort» and «Arbeit ohne Antwort» are worked out on
    read (section 3.9)."""

    __tablename__ = "service_order_job_answer"

    service_order_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order.id"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_order_job.id"), nullable=False, index=True)
    result: Mapped[AnswerResult] = mapped_column(StoredEnum(AnswerResult, length=16), nullable=False)
    channel: Mapped[AnswerChannel] = mapped_column(StoredEnum(AnswerChannel, length=16), nullable=False)
    note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    amount_net: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    amount_gross: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    # Set when the answer stopped an accepted job with clocked time (ruling 48).
    hours_billed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    recorded_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)


class ServiceOrderJobAnswerLine(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """One line of the job as it stood when the answer was recorded (ADR-278 (1), check 213;
    KAN-1005): what the customer answered, kept beside the answer whatever the lines become.

    A copy, never a link: `position_id` names the position it was copied from (it may be
    changed or deleted since). The price as typed (`unit_price`, `price_entered`, `vat_rate`)
    and the figures shown then (per unit and for the line, net and gross, to the Rappen for
    the line); `quantity` and `time_unit`/`work_units_per_hour` as typed (null for a text,
    1 for a fixed price; an article's quantity with its article and unit, KAN-964 PR-4). Never
    changed, refused by the database (ADR-276)."""

    __tablename__ = "service_order_job_answer_line"

    answer_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order_job_answer.id"), nullable=False, index=True
    )
    service_order_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order.id"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_order_job.id"), nullable=False)
    position_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="The service_order_position copied (same context); no FK: the position may go."
    )
    # KAN-1005 PR-6 (D4 follow-up A): the copy answered was a changed line asked as a whole; a yes
    # made it replace this line, so what the customer agreed to for that line is this line's figures.
    replaces_position_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="The service_order_position it replaced (same context); no FK: the position may go."
    )
    sort_index: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[PositionKind] = mapped_column(StoredEnum(PositionKind, length=16), nullable=False)
    text: Mapped[str] = mapped_column(String(1000), nullable=False)
    # The time as typed, 1 at a fixed price, an article's quantity in its unit (KAN-964 PR-4:
    # three decimals, ADR-261 (1)); null for a text.
    quantity: Mapped[Decimal | None] = mapped_column(QUANTITY_TYPE, nullable=True)
    # KAN-964 PR-4 (ADR-278 (1): «text, kind, article, quantity, unit…»): the article and its unit
    # as they stood at the answer — a copy, never refreshed.
    article_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the parts context (Article.id). No DB-level FK; a copy."
    )
    article_number: Mapped[str | None] = mapped_column(
        String(ARTICLE_NUMBER_LENGTH), nullable=True, info=IDENTIFIER_TEXT
    )
    unit_label: Mapped[str | None] = mapped_column(String(UNIT_LABEL_LENGTH), nullable=True)
    time_unit: Mapped[LabourTimeUnit | None] = mapped_column(StoredEnum(LabourTimeUnit, length=16), nullable=True)
    work_units_per_hour: Mapped[Decimal | None] = mapped_column(WORK_UNITS_PER_HOUR_TYPE, nullable=True)
    unit_price: Mapped[Decimal | None] = mapped_column(UNIT_PRICE_TYPE, nullable=True)
    price_entered: Mapped[PriceEntry | None] = mapped_column(StoredEnum(PriceEntry, length=8), nullable=True)
    vat_rate: Mapped[Decimal | None] = mapped_column(VAT_RATE_TYPE, nullable=True)
    unit_price_net: Mapped[Decimal | None] = mapped_column(UNIT_PRICE_TYPE, nullable=True)
    unit_price_gross: Mapped[Decimal | None] = mapped_column(UNIT_PRICE_TYPE, nullable=True)
    line_net: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    line_gross: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)


# ADR-276, ADR-278 (7): the answer and its lines are refused UPDATE and DELETE by the database
# (the migration `fd5db9e1b7dd` installs the same trigger).
refuse_changes_on(ServiceOrderJobAnswer.__table__)  # type: ignore[arg-type]
refuse_changes_on(ServiceOrderJobAnswerLine.__table__)  # type: ignore[arg-type]


# KAN-964 PR-4: what an article line carries, and that no other kind carries it.
ARTICLE_SHAPE = (
    "(kind = 'article' AND article_id IS NOT NULL AND article_number IS NOT NULL AND article_label IS NOT NULL "
    "AND article_label_refreshed_at IS NOT NULL AND quantity IS NOT NULL AND unit_label IS NOT NULL "
    "AND time_quantity IS NULL AND labour_category_id IS NULL) "
    "OR (kind <> 'article' AND article_id IS NULL AND article_number IS NULL AND article_label IS NULL "
    "AND article_label_refreshed_at IS NULL AND quantity IS NULL AND unit_label IS NULL "
    "AND price_source IS NULL AND unit_cost IS NULL AND in_house = false)"
)


class ServiceOrderPosition(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "service_order_position"
    __table_args__ = (
        # KAN-814 (table 3.3): only labour is done, and «done» carries who and when.
        CheckConstraint(
            "(state = 'open' AND done_at IS NULL AND done_by IS NULL) "
            "OR (state = 'done' AND done_at IS NOT NULL AND done_by IS NOT NULL "
            "AND kind IN ('labour_fixed', 'labour_time'))",
            name="ck_service_order_position_done",
        ),
        # KAN-1005 (ruling 211, check 50): «done for» a technician carries who recorded it, the
        # name as it stood, and why — all three or none, and only on a done position.
        CheckConstraint(
            "(done_recorded_by IS NULL AND done_recorded_by_label IS NULL AND done_reason IS NULL) "
            "OR (state = 'done' AND done_recorded_by IS NOT NULL AND done_recorded_by_label IS NOT NULL "
            "AND done_reason IS NOT NULL AND length(trim(done_reason)) > 0)",
            name="ck_service_order_position_done_for",
        ),
        # KAN-964 PR-4 (section 3.3): an article line names its article, quantity and unit; no
        # other kind carries any of the article's fields.
        CheckConstraint(ARTICLE_SHAPE, name="ck_service_order_position_article"),
        CheckConstraint("quantity IS NULL OR quantity > 0", name="ck_service_order_position_quantity"),
        CheckConstraint("unit_cost IS NULL OR unit_cost >= 0", name="ck_service_order_position_unit_cost"),
    )

    service_order_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order.id"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_order_job.id"), nullable=False, index=True)
    sort_index: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[PositionKind] = mapped_column(StoredEnum(PositionKind, length=16), nullable=False)
    # KAN-1005 PR-6 (D4 follow-up A, ADR-332): a copy on an «Ergänzung» asking a change of an
    # accepted line as a whole; a yes moves its figures onto that line and the copy goes.
    replaces_position_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True,
        comment="The service_order_position this copy would replace (same context); no FK: the line may go.",
    )
    state: Mapped[PositionState] = mapped_column(
        StoredEnum(PositionState, length=16), nullable=False, default=PositionState.OPEN
    )
    text: Mapped[str] = mapped_column(String(1000), nullable=False)

    # Labour only: the category it is priced in (platform's master data, D-A-19).
    labour_category_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (LabourRateCategory.id). No DB-level FK."
    )
    labour_category_label: Mapped[str | None] = mapped_column(String(LABEL_LENGTH), nullable=True)
    labour_category_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    # Labour time as typed, with the unit and the work units per hour it was typed with
    # (ruling 183, check 48). Required by time, optional at a fixed price.
    time_quantity: Mapped[Decimal | None] = mapped_column(TIME_TYPE, nullable=True)
    time_unit: Mapped[LabourTimeUnit | None] = mapped_column(StoredEnum(LabourTimeUnit, length=16), nullable=True)
    work_units_per_hour: Mapped[Decimal | None] = mapped_column(WORK_UNITS_PER_HOUR_TYPE, nullable=True)

    # The price as typed (decision 15): per hour by time, the whole price at a fixed price.
    unit_price: Mapped[Decimal | None] = mapped_column(UNIT_PRICE_TYPE, nullable=True)
    price_entered: Mapped[PriceEntry | None] = mapped_column(StoredEnum(PriceEntry, length=8), nullable=True)
    vat_rate: Mapped[Decimal | None] = mapped_column(VAT_RATE_TYPE, nullable=True)
    # Where the price came from (check 11) and the platform row behind it.
    rate_source: Mapped[RateSource | None] = mapped_column(StoredEnum(RateSource, length=16), nullable=True)
    labour_rate_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(),
        nullable=True,
        comment="Owned by the platform context (LabourRate.id or LabourRateAgreement.id, per rate_source). "
        "No DB-level FK; a rate row is never deleted (ruling 178).",
    )
    rate_valid_from: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    # Who set the price, and when (section 3.2: the order says who entered each price).
    priced_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    priced_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)

    # «Done» (table 3.3, KAN-814): who and when; «open again» clears both, the history keeps them.
    done_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    done_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    # «Done for» a technician at the desk (KAN-1005; ruling 211, check 50): `done_by` is the
    # technician, as if he had tapped it; these say who recorded it (the name as it stood) and
    # why. Null when he tapped it himself. «Open again» clears them; the history keeps them.
    done_recorded_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    done_recorded_by_label: Mapped[str | None] = mapped_column(String(LABEL_LENGTH), nullable=True)
    done_reason: Mapped[str | None] = mapped_column(String(DONE_REASON_LENGTH), nullable=True)

    # «Prüfung nötig» on a labour position (section 3.6): copied from a service-catalogue
    # package (KAN-818, check 44); the quality check that reads it is KAN-815.
    check_needed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())

    # KAN-964 PR-4: the article position (slice 2, section 3.3; ADR-275 (1)). The article is
    # Parts' (rule 2's three-column pattern: its id, its name as the label with our number beside
    # it, and when they were read — refreshed nightly on an open order, `order_references`).
    article_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the parts context (Article.id). No DB-level FK."
    )
    article_number: Mapped[str | None] = mapped_column(
        String(ARTICLE_NUMBER_LENGTH), nullable=True, info=IDENTIFIER_TEXT
    )
    article_label: Mapped[str | None] = mapped_column(String(LABEL_LENGTH), nullable=True)
    article_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # The quantity in the article's unit (decision 189: above zero, whole unless the unit takes
    # decimals), and that unit's name as it stood when the line was made.
    quantity: Mapped[Decimal | None] = mapped_column(QUANTITY_TYPE, nullable=True)
    unit_label: Mapped[str | None] = mapped_column(String(UNIT_LABEL_LENGTH), nullable=True)
    # Where the price came from (ruling 18; decision 105, or typed). The price itself is
    # `unit_price`/`price_entered`/`vat_rate`, as for labour (one money calculation).
    price_source: Mapped[ArticlePriceSource | None] = mapped_column(
        StoredEnum(ArticlePriceSource, length=16), nullable=True
    )
    # The cost per unit, net (decisions 103, 104; ruling 192): the article's purchase price when
    # the line was made; null: none was kept — «cost missing», the cost counts as 0.
    unit_cost: Mapped[Decimal | None] = mapped_column(UNIT_PRICE_TYPE, nullable=True)
    # Ruling 192: the article was ticked «in the house, is not ordered» when the line was made —
    # the line needs neither «ordered» nor «arrived» (AS2-03 reads it).
    in_house: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())


QUALITY_CHECK_NOTE_LENGTH = 1000


class ServiceOrderQualityCheck(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """One quality check at the desk (KAN-815; section 3.6, D10; ruling 43, decisions 50, 58,
    84; checks 32-34): passed or not, the note, who (the name frozen) and when; whether it is a
    «Selbstkontrolle» and its reason (ruling 227, KAN-1103).

    Append-only: every check is kept, and a later pass never replaces an earlier fail (check
    34). «Checked» is never stored: the workshop status works it out from the latest check
    that is still current (`workshop_status`), and «Kontrolle nicht bestanden» is the latest
    check, failed, while work it judged still needs it (`ServiceOrder.quality_check_failed`, KAN-891)."""

    __tablename__ = "service_order_quality_check"
    __table_args__ = (
        # A fail needs its note (section 3.6).
        CheckConstraint(
            "passed OR (note IS NOT NULL AND length(trim(note)) > 0)",
            name="ck_service_order_quality_check_note",
        ),
        # A self-check needs its reason (ruling 227, KAN-1103); a check by somebody else has none.
        CheckConstraint(
            "(self_check AND self_check_reason IS NOT NULL AND length(trim(self_check_reason)) > 0)"
            " OR (NOT self_check AND self_check_reason IS NULL)",
            name="ck_service_order_quality_check_self_check_reason",
        ),
        # The order's latest check (the mark, the workshop status).
        Index("ix_service_order_quality_check_order_checked_at", "service_order_id", "checked_at"),
    )

    service_order_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_order.id"), nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    note: Mapped[str | None] = mapped_column(String(QUALITY_CHECK_NOTE_LENGTH), nullable=True)
    # The checker (rule 2): somebody who clocked on the order only as a self-check (ruling 43,
    # amended by ruling 227; check 33).
    checked_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    # The name as it stood when the check was made: it stays.
    checked_by_label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    checked_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    # The jobs whose labour the check judged (`workshop_status.labour_to_check` then: accepted
    # and not stopped, or waiting again with labour done), as id strings: a stop or no on one
    # of them ends a fail (ADR-244), a no to any other job does not.
    judged_job_ids: Mapped[list[str]] = mapped_column(JSON(), nullable=False)
    # «Selbstkontrolle» (ruling 227, KAN-1103): the checker clocked on the order and said why
    # nobody else checks it. False with no reason for every check by somebody else.
    self_check: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    self_check_reason: Mapped[str | None] = mapped_column(String(QUALITY_CHECK_NOTE_LENGTH), nullable=True)


# KAN-815, KAN-891: «Kontrolle nicht bestanden» (section 3.9) — a fail still open: the latest check
# failed and work it judged still needs it (`workshop_status.fail_positions`; Anto, 2026-12-01,
# KAN-891 Q3 option A). Worked out by
# `workshop_status.refresh` into its projection, read here like `workshop_status`; never set
# through the order. False while no check exists. Sorts and filters in D1 (order_grid).
ServiceOrder.quality_check_failed = column_property(  # type: ignore[attr-defined]
    func.coalesce(
        select(ServiceOrderWorkshopStatus.quality_check_failed)
        .where(ServiceOrderWorkshopStatus.service_order_id == ServiceOrder.id)
        .correlate_except(ServiceOrderWorkshopStatus)
        .scalar_subquery(),
        false(),
    ).label("quality_check_failed"),
    deferred=False,
)
