"""The due date and its kinds (KAN-1529, AS11-01; build slice 11 «the due list», sections 3.1 and
7: decisions F-1, F-2, F-10; ADR-516).

Two tables, both Aftersales' own:

- `service_due_kind` — a kind the garage adds itself («Klimaservice», «Zahnriemen»): a name as
  typed with a name per language (de, fr, it, en; ruling 176's pattern for a Betrieb's named
  list), months and kilometres, active or switched off — **never deleted** (3.1). It carries a
  `version`: a change takes If-Match. The four fixed kinds — «Service», «MFK», «Abgelehnte
  Arbeit», «Garantie läuft ab» — are no rows: they are `DueKind`'s members, because later rules
  are written against them (the interval, the MFK rhythm, declined work, coverage) and every
  Betrieb has them from its first day. Their names are UI words in the four bundles.
- `service_due_date` — **one car at one Betrieb** (F-1): the Betrieb is `tenant_id`, the car is
  Vehicle's record by rule 2's three-column pattern. It names the car and **never a contact**:
  who is reminded is read from the car's contacts when a message leaves (F-1, F-6). A kind, a
  date, a mileage or both (with both the earlier counts), one free line «was ansteht», a state
  and a `version`.

The states (3.1): «vorgeschlagen» (`proposed`: waits for a yes or a no, on no list), «offen»
(`open`), «erledigt» (`done`) and «verworfen» (`dismissed`, always with a reason). «Gebucht»,
«ruht» and «erinnert» are read from the orders and the reminders, **never stored** (F-2): no
column here holds them.

**One open due date per car, Betrieb and kind** (3.1) is held by the database as well as by the
service: three partial unique indexes over the open rows — one per fixed kind, one per own kind,
and for declined work one **per declined job** (`declined_job_id`), so two declined jobs of one
car are two open due dates (3.1, «declined work has one per declined job»). Declined work comes
from build slice 5: the job's id is a plain id of Aftersales' own job, without a foreign key,
because a due date of declined safety-relevant work outlives its order (3.9, ruling 383).
"""

from __future__ import annotations

import datetime as dt
import enum
import uuid
from typing import Any

from sqlalchemy import JSON, Boolean, CheckConstraint, Date, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, VersionedMixin
from app.core.enum_type import StoredEnum
from app.core.types import GUID, UTCDateTime
from app.db import Base

KIND_NAME_LENGTH = 100
NOTE_LENGTH = 200
VEHICLE_LABEL_LENGTH = 200
# The most a kind's interval or a due mileage may hold: 50 years, 2 000 000 km — a typing slip
# beyond that is refused, not stored.
MAX_KIND_MONTHS = 600
MAX_KIND_KILOMETRES = 2_000_000
MAX_DUE_MILEAGE = 2_000_000


class DueKind(str, enum.Enum):
    """The kind of a due date (3.1): the four fixed ones, and `own` — a kind the garage added,
    named by `own_kind_id`."""

    SERVICE = "service"  # «Service»
    MFK = "mfk"  # «MFK»
    DECLINED_WORK = "declined_work"  # «Abgelehnte Arbeit»
    WARRANTY_END = "warranty_end"  # «Garantie läuft ab»
    OWN = "own"


# The four fixed kinds every Betrieb has (3.1).
FIXED_KINDS: tuple[DueKind, ...] = (DueKind.SERVICE, DueKind.MFK, DueKind.DECLINED_WORK, DueKind.WARRANTY_END)
# The fixed kinds of which a car has one open due date at a Betrieb (declined work: one per job).
ONE_OPEN_PER_CAR_KINDS: tuple[DueKind, ...] = (DueKind.SERVICE, DueKind.MFK, DueKind.WARRANTY_END)


class DueDateState(str, enum.Enum):
    PROPOSED = "proposed"  # «vorgeschlagen»
    OPEN = "open"  # «offen»
    DONE = "done"  # «erledigt»
    DISMISSED = "dismissed"  # «verworfen»


class DueDateDismissal(str, enum.Enum):
    """Why a due date was dismissed — the reasons slice 11 names (3.4, 3.6, 3.7, 3.9), and a merge's."""

    DONE_ELSEWHERE = "done_elsewhere"  # «erledigt anderswo»
    VEHICLE_GONE = "vehicle_gone"  # «Fahrzeug nicht mehr beim Kunden»
    BY_MISTAKE = "by_mistake"  # «irrtümlich»
    RESTED_OUT = "rested_out"  # «ruht: abgelaufen» (ruling 383)
    KEEPER_CHANGED = "keeper_changed"  # «Halterwechsel»
    ORDER_CANCELLED = "order_cancelled"  # the order of a declined job was cancelled (3.4)
    # Two records of one car merged, both with an open due date of this kind: the survivor's stays (ADR-516).
    RECORD_MERGED = "record_merged"


_FIXED_KINDS_SQL = ", ".join(f"'{kind.value}'" for kind in ONE_OPEN_PER_CAR_KINDS)
_OPEN = "state = 'open'"

# ADR-133: the migration repeats these as literals.
WHEN_GIVEN = "due_on IS NOT NULL OR due_mileage IS NOT NULL"
MILEAGE_POSITIVE = "due_mileage IS NULL OR due_mileage > 0"
OWN_KIND_SHAPE = "(kind = 'own') = (own_kind_id IS NOT NULL)"
DECLINED_JOB_SHAPE = "(kind = 'declined_work') = (declined_job_id IS NOT NULL)"
DISMISSAL_SHAPE = "(state = 'dismissed') = (dismissal_reason IS NOT NULL)"
CLOSED_SHAPE = "(state IN ('done', 'dismissed')) = (closed_at IS NOT NULL)"
OPEN_FIXED_KIND_WHERE = f"{_OPEN} AND kind IN ({_FIXED_KINDS_SQL})"
OPEN_OWN_KIND_WHERE = f"{_OPEN} AND kind = 'own'"
OPEN_DECLINED_JOB_WHERE = f"{_OPEN} AND kind = 'declined_work'"
KIND_MONTHS_RANGE = f"months IS NULL OR (months > 0 AND months <= {MAX_KIND_MONTHS})"
KIND_KILOMETRES_RANGE = f"kilometres IS NULL OR (kilometres > 0 AND kilometres <= {MAX_KIND_KILOMETRES})"


class ServiceDueKind(PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    """A kind the garage added (3.1, F-10). Switched off, it is offered for no new due date and
    every due date that has it stays (check 1210)."""

    __tablename__ = "service_due_kind"
    __table_args__ = (
        CheckConstraint(KIND_MONTHS_RANGE, name="ck_service_due_kind_months"),
        CheckConstraint(KIND_KILOMETRES_RANGE, name="ck_service_due_kind_kilometres"),
    )

    name: Mapped[str] = mapped_column(String(KIND_NAME_LENGTH), nullable=False)
    # {language: name} for the languages given (de, fr, it, en); none means «as typed».
    name_translations: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # The interval a new due date of this kind is proposed with: months from the day, kilometres
    # from the car's last reading at this Betrieb. Either may be empty.
    months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    kilometres: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class ServiceDueDate(PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    """What is due on one car at one Betrieb (3.1, F-1)."""

    __tablename__ = "service_due_date"
    __table_args__ = (
        CheckConstraint(WHEN_GIVEN, name="ck_service_due_date_when"),
        CheckConstraint(MILEAGE_POSITIVE, name="ck_service_due_date_mileage"),
        CheckConstraint(OWN_KIND_SHAPE, name="ck_service_due_date_own_kind"),
        CheckConstraint(DECLINED_JOB_SHAPE, name="ck_service_due_date_declined_job"),
        CheckConstraint(DISMISSAL_SHAPE, name="ck_service_due_date_dismissal"),
        CheckConstraint(CLOSED_SHAPE, name="ck_service_due_date_closed"),
        # 3.1: one open due date per car, Betrieb and kind — declined work one per declined job.
        Index(
            "uq_service_due_date_open_fixed_kind", "tenant_id", "vehicle_id", "kind", unique=True,
            postgresql_where=text(OPEN_FIXED_KIND_WHERE), sqlite_where=text(OPEN_FIXED_KIND_WHERE),
        ),
        Index(
            "uq_service_due_date_open_own_kind", "tenant_id", "vehicle_id", "own_kind_id", unique=True,
            postgresql_where=text(OPEN_OWN_KIND_WHERE), sqlite_where=text(OPEN_OWN_KIND_WHERE),
        ),
        Index(
            "uq_service_due_date_open_declined_job", "tenant_id", "declined_job_id", unique=True,
            postgresql_where=text(OPEN_DECLINED_JOB_WHERE), sqlite_where=text(OPEN_DECLINED_JOB_WHERE),
        ),
    )

    # The car: Vehicle's record (rule 2's three-column pattern), refreshed nightly
    # (`aftersales.due_date_labels`). A car before its VIN has no due date: it has no record yet.
    vehicle_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True, comment="Owned by the vehicle context (VehicleMdm.id). No DB-level FK."
    )
    vehicle_label: Mapped[str] = mapped_column(String(VEHICLE_LABEL_LENGTH), nullable=False)
    vehicle_label_refreshed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)

    kind: Mapped[DueKind] = mapped_column(StoredEnum(DueKind, length=16), nullable=False)
    own_kind_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), ForeignKey("service_due_kind.id"), nullable=True, index=True
    )
    # Declined work (build slice 5): the declined job of Aftersales' own order. No foreign key: the
    # due date outlives the order (3.9).
    declined_job_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Aftersales' own ServiceOrderJob.id; no FK, the due date outlives the order."
    )

    # When (3.1): a date, a mileage, or both — with both the earlier counts.
    due_on: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    due_mileage: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # «Was ansteht»: one free line; it shows on the list and in the booking.
    note: Mapped[str | None] = mapped_column(String(NOTE_LENGTH), nullable=True)

    state: Mapped[DueDateState] = mapped_column(StoredEnum(DueDateState, length=16), nullable=False)
    dismissal_reason: Mapped[DueDateDismissal | None] = mapped_column(
        StoredEnum(DueDateDismissal, length=32), nullable=True
    )
    # When and by whom it was closed («erledigt» or «verworfen»); the two years of ruling 360 count
    # from here.
    closed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    closed_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
