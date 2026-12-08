"""The technician's clock (KAN-814, AS1-11; build slice 1, section 3.5; rulings
28, 46; decisions 42, 56).

`service_order_clock` — one clock entry: who worked on which labour position
of which order, from when to when. **Clocked time is real time**: the start
and the stop as they happened. **Counted time is worked out on read** — the
clocked time times `counted_time_factor`, the factor of the person's
technician type as it stood when the clock started (ruling 46; none: counted
time is clocked time). The factor is kept with the entry so that a later
change of the technician type never rewrites the time of an order that was
billed.

States: **running** (`stopped_at` null) and **stopped**. **One running clock
per person and Betrieb** is the partial unique index
`uq_service_order_clock_running_person` — enforced by the database, not only
by the code (check 27). How a clock stopped is kept (`stop_cause`): by the
person, by his next start (ruling 28), by «done» on its position (decision
56), or because the customer stopped the job (ruling 48).

The person is a platform user (rule 2: the three-column pattern; the label
is refreshed nightly by `aftersales.order_labels`). The order, the job and
the position are Aftersales' own rows; a job or position with a clock entry
is never deleted (decision 64), so their foreign keys hold.

A correction of a clock (D21, decision 81; KAN-814 part 3) is a record of its
own, `service_order_clock_correction`, append-only: the times it replaced, the
new ones, the reason, who and when, and whether the desk or the person made
it. Nothing on a stopped clock is changed but by a correction.
"""

import datetime as dt
import enum
import uuid
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Numeric, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin
from app.core.enum_type import StoredEnum
from app.core.types import GUID, UTCDateTime
from app.db import Base

LABEL_LENGTH = 200
REASON_LENGTH = 500


class ClockStopCause(str, enum.Enum):
    """How a clock stopped (section 3.5)."""

    # The person stopped it.
    BY_PERSON = "by_person"
    # The person started a clock on another position (ruling 28, check 27).
    NEXT_START = "next_start"
    # «Done» on its position ended it (decision 56, check 28).
    POSITION_DONE = "position_done"
    # The customer stopped the job (ruling 48, check 8).
    JOB_STOPPED = "job_stopped"
    # The desk added worked time for a technician who did not clock (ruling 211, check 51):
    # the clock was never running — it is written stopped, with who recorded it and why.
    ADDED_AT_DESK = "added_at_desk"


class ServiceOrderClock(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "service_order_clock"
    __table_args__ = (
        # Check 27: one running clock per person and Betrieb, in the database.
        Index(
            "uq_service_order_clock_running_person",
            "tenant_id",
            "user_id",
            unique=True,
            postgresql_where=text("stopped_at IS NULL"),
            sqlite_where=text("stopped_at IS NULL"),
        ),
        # His clocks of a day (the phone's start screen; the overlap check of a correction, KAN-814 part 3).
        Index("ix_service_order_clock_tenant_id_user_id_started_at", "tenant_id", "user_id", "started_at"),
        CheckConstraint("stopped_at IS NULL OR stopped_at >= started_at", name="ck_service_order_clock_interval"),
        CheckConstraint(
            "(stopped_at IS NULL AND stop_cause IS NULL) OR (stopped_at IS NOT NULL AND stop_cause IS NOT NULL)",
            name="ck_service_order_clock_stop",
        ),
        CheckConstraint(
            "counted_time_factor IS NULL OR (counted_time_factor > 0 AND counted_time_factor <= 9.99)",
            name="ck_service_order_clock_counted_time_factor",
        ),
        # KAN-1005 (ruling 211, check 51): a clock the desk added carries who recorded it, when and
        # why — exactly the clocks stopped as `added_at_desk`.
        CheckConstraint(
            "(stop_cause = 'added_at_desk' AND recorded_by IS NOT NULL AND recorded_by_label IS NOT NULL "
            "AND recorded_at IS NOT NULL AND recorded_reason IS NOT NULL AND length(trim(recorded_reason)) > 0) "
            "OR ((stop_cause IS NULL OR stop_cause <> 'added_at_desk') AND recorded_by IS NULL "
            "AND recorded_by_label IS NULL AND recorded_at IS NULL AND recorded_reason IS NULL)",
            name="ck_service_order_clock_recorded",
        ),
    )

    service_order_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order.id"), nullable=False, index=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_order_job.id"), nullable=False, index=True)
    position_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order_position.id"), nullable=False, index=True
    )

    # The person who works (rule 2).
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    user_label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    user_label_refreshed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)

    started_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    stopped_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    stopped_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    stop_cause: Mapped[ClockStopCause | None] = mapped_column(StoredEnum(ClockStopCause, length=16), nullable=True)

    # The factor of the person's technician type when the clock started (ruling 46), planning's
    # `planning_technician_type.counted_time_factor`; none: counted time is clocked time.
    counted_time_factor: Mapped[Decimal | None] = mapped_column(Numeric(4, 2), nullable=True)

    # Worked time the desk added for him (KAN-1005; ruling 211, check 51): who recorded it (the
    # name as it stood), when and why. Null on a clock he ran himself.
    recorded_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    recorded_by_label: Mapped[str | None] = mapped_column(String(LABEL_LENGTH), nullable=True)
    recorded_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    recorded_reason: Mapped[str | None] = mapped_column(String(REASON_LENGTH), nullable=True)




class ServiceOrderClockCorrection(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """One correction of a stopped clock (decision 81, checks 30 and 31): append-only, the
    old value, the name and the time stay."""

    __tablename__ = "service_order_clock_correction"
    __table_args__ = (
        CheckConstraint("new_stopped_at > new_started_at", name="ck_service_order_clock_correction_interval"),
    )

    clock_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order_clock.id"), nullable=False, index=True
    )
    service_order_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("service_order.id"), nullable=False, index=True
    )
    old_started_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    old_stopped_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    new_started_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    new_stopped_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    # The desk always gives one; the person only when his time gets longer (decision 81).
    reason: Mapped[str | None] = mapped_column(String(REASON_LENGTH), nullable=True)
    # True: the desk corrected it (D21); false: the person corrected his own clock of today.
    by_desk: Mapped[bool] = mapped_column(Boolean, nullable=False)
    corrected_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    # The name as it stood when the correction was made: it stays (check 31).
    corrected_by_label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    corrected_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)

