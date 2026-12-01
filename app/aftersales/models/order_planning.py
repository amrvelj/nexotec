"""The order in the planner (KAN-812, AS1-09; build slice 1, sections 3.8 and
3.9; decisions 12, 17, 18, 323).

Planning owns the bookings (ADR-211); Aftersales owns the order. Five tables
of Aftersales' own say how the two meet:

- `service_order_booking` — Aftersales' projection of planning's bookings for
  an order (criterion 6): one row per planning booking whose reference is the
  order, kept from planning's facts (`planning.booking.booked`, `.moved`,
  `.released`, `.marked_for_replanning`) by `services/order_bookings.apply`, its
  one writer, and from the outcome of the order's own calls. A fact applies
  only when its `version` is newer than the row's (`booking_version`), so a
  redelivery or a late fact changes nothing. «Neu einplanen», hours planned,
  the people and the worked-out marks of section 3.9 are read here — never
  asked of planning on a list.
- `service_order_no_show` — «Nicht erschienen», a state of the appointment
  (decision 323): who marked it and when, for which drop-off time; ended by a
  new date, the reception or the cancellation. One open per order (a partial
  unique index); the ended ones are the history.
- `service_order_booking_release` — a release Aftersales decided (a job
  declined, deleted or stopped; the order cancelled; a no-show): written in
  the decision's own transaction, carried out after its commit on a session of
  its own (ADR-047), stamped when planning released the booking. A release that
  failed is retried by the daily repair job `aftersales.booking_releases`
  (ADR-047 addendum). One pending row per booking (a partial unique index).
- `service_order_work_follow` — the planner is to follow a technician's start
  (KAN-814 part 2c, decision 43): written in the clock's own transaction on the
  person's first clock of the job that day (Anto, 2026-11-29), carried out after
  its commit through `planning.public.follow_work_start` on a session of its own,
  stamped with what the planner did. One per clock (a unique constraint); a
  failed call is retried by the daily repair `aftersales.work_follows`.
- `service_order_work_end` — the planner is to end a job's work (KAN-814 part
  2d, decision 85): written in the «done»'s own transaction when the job's
  last labour position is done (Anto, 2026-11-29), carried out after its
  commit through `planning.public.end_work_of_job`, stamped with how many
  bookings ended and were released; retried by `aftersales.work_ends`.

Planning's ids here are plain GUIDs with their owner named (rule 2).
"""

import datetime as dt
import enum
import uuid
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin
from app.core.enum_type import StoredEnum
from app.core.types import GUID, UTCDateTime
from app.db import Base


class OrderBookingKind(str, enum.Enum):
    """The kinds of planning booking an order holds (section 3.8)."""

    WORK = "work"
    DROP_OFF = "drop_off"
    PICK_UP = "pick_up"


class WorkFollowResult(str, enum.Enum):
    """What the planner did when it followed a start (planning's `WorkStartResult`)."""

    MOVED = "moved"
    SPLIT_OUT = "split_out"
    ENTERED = "entered"
    NOT_PLANNED = "not_planned"


class OrderBookingStatus(str, enum.Enum):
    BOOKED = "booked"
    RELEASED = "released"


class NoShowEnd(str, enum.Enum):
    """What ended a no-show (decision 323)."""

    NEW_DATE = "new_date"
    RECEPTION = "reception"
    CANCELLATION = "cancellation"


class NoShowRefusal(str, enum.Enum):
    """Why «Nicht erschienen» cannot be marked now (check 21) — the refusal's
    `details.reason` when the mark is tried."""

    NO_APPOINTMENT = "service_order_no_show_no_appointment"
    TOO_EARLY = "service_order_no_show_too_early"
    CAR_HERE = "service_order_no_show_car_here"
    ALREADY_MARKED = "service_order_no_show_already_marked"


class NoShowMenuRefusal(str, enum.Enum):
    """Why the row menu disables «Nicht erschienen» (KAN-812; typed by KAN-865):
    `NoShowRefusal`'s four, and `service_order_frozen` for an order no longer
    open — the same reason code `refuse_frozen` answers. The API schema carries
    it as an enum, so the SPA's bundle keys are checked against it."""

    NO_APPOINTMENT = NoShowRefusal.NO_APPOINTMENT.value
    TOO_EARLY = NoShowRefusal.TOO_EARLY.value
    CAR_HERE = NoShowRefusal.CAR_HERE.value
    ALREADY_MARKED = NoShowRefusal.ALREADY_MARKED.value
    SERVICE_ORDER_FROZEN = "service_order_frozen"


class ReleaseCause(str, enum.Enum):
    """Why Aftersales released a booking (section 3.8; decisions 18, 51, 54, 323)."""

    JOB_DECLINED = "job_declined"
    JOB_DELETED = "job_deleted"
    JOB_STOPPED = "job_stopped"
    ORDER_CANCELLED = "order_cancelled"
    NO_SHOW = "no_show"


class ReleaseOutcome(str, enum.Enum):
    RELEASED = "released"
    # Somebody released it in the planner before Aftersales got to it.
    ALREADY_RELEASED = "already_released"


class ServiceOrderBooking(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "service_order_booking"
    __table_args__ = (
        Index("uq_service_order_booking_booking_id", "booking_id", unique=True),
        # The phone's «my day» (KAN-814 part 4a): a Betrieb's booked work ending after today's start —
        # past bookings stay `booked`, so the end bound keeps the read to today's rows.
        Index("ix_service_order_booking_day", "tenant_id", "kind", "status", "ends_at"),
    )

    booking_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the planning context (Booking.id). No DB-level FK."
    )
    service_order_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order.id"), nullable=False, index=True
    )
    # The job a work booking is for. No FK: a deleted job leaves its released bookings.
    job_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    kind: Mapped[OrderBookingKind] = mapped_column(StoredEnum(OrderBookingKind, length=16), nullable=False)
    status: Mapped[OrderBookingStatus] = mapped_column(StoredEnum(OrderBookingStatus, length=16), nullable=False)
    starts_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    ends_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    # `[{resourceId, kind, label}]` as planning stated them with this version.
    resources: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    person_count: Mapped[int] = mapped_column(Integer, nullable=False)
    # «Neu einplanen» as planning marked it (planning's `ReplanCause` value), or none.
    replan_cause: Mapped[str | None] = mapped_column(String(32), nullable=True)
    replan_since: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # Planning's version of the booking this row shows: an older fact never overwrites it.
    booking_version: Mapped[int] = mapped_column(Integer, nullable=False)


class ServiceOrderNoShow(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "service_order_no_show"
    __table_args__ = (
        Index(
            "uq_service_order_no_show_open",
            "service_order_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
            sqlite_where=text("ended_at IS NULL"),
        ),
    )

    service_order_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order.id"), nullable=False, index=True
    )
    # The drop-off time the customer did not come to.
    missed_drop_off_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    marked_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    marked_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    ended_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    ended_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    ended_reason: Mapped[NoShowEnd | None] = mapped_column(StoredEnum(NoShowEnd, length=16), nullable=True)


class ServiceOrderBookingRelease(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "service_order_booking_release"
    __table_args__ = (
        Index(
            "uq_service_order_booking_release_pending",
            "booking_id",
            unique=True,
            postgresql_where=text("released_at IS NULL"),
            sqlite_where=text("released_at IS NULL"),
        ),
    )

    service_order_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order.id"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    booking_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the planning context (Booking.id). No DB-level FK."
    )
    cause: Mapped[ReleaseCause] = mapped_column(StoredEnum(ReleaseCause, length=24), nullable=False)
    requested_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    released_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    outcome: Mapped[ReleaseOutcome | None] = mapped_column(StoredEnum(ReleaseOutcome, length=24), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(200), nullable=True)


class ServiceOrderWorkFollow(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """The planner is to follow a start (KAN-814 part 2c). The start and the offered time
    left are frozen when the clock starts, so a retry sends planning the same body under the
    same key."""

    __tablename__ = "service_order_work_follow"
    __table_args__ = (UniqueConstraint("clock_id", name="uq_service_order_work_follow_clock"),)

    service_order_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order.id"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_order_job.id"), nullable=False)
    clock_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_order_clock.id"), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    # The order's car at the start, frozen with the rest of the planner's body (a merge may
    # later move the order to another record; the retry still sends what was decided).
    vehicle_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the vehicle context (VehicleMdm.id). No DB-level FK."
    )
    started_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    # The job's offered labour time less what has been clocked on it, at the start (decision 43).
    offered_minutes_left: Mapped[int] = mapped_column(Integer, nullable=False)
    requested_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    followed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    result: Mapped[WorkFollowResult | None] = mapped_column(StoredEnum(WorkFollowResult, length=16), nullable=True)
    # Planning's `NotPlannedBecause` value when nothing was planned, else none.
    not_planned_because: Mapped[str | None] = mapped_column(String(32), nullable=True)
    booking_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the planning context (Booking.id). No DB-level FK."
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(200), nullable=True)


class ServiceOrderWorkEnd(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """The planner is to end a job's work (KAN-814 part 2d): the job's last labour position
    was done at `done_at`, frozen here so a retry sends the planner the same body."""

    __tablename__ = "service_order_work_end"

    service_order_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order.id"), nullable=False, index=True
    )
    # The job and the labour position whose «done» was the job's last, without a foreign key: a
    # position opened again and a job not yet worked on may still be deleted at the desk, and
    # this record of what the planner was told stays (as `service_order_booking_release.job_id`).
    job_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    position_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    done_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    # Who marked it done: the planner's actor on every retry.
    done_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    requested_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    ended_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # What the planner did: work running ended, work not started released.
    bookings_ended: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bookings_released: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(200), nullable=True)
