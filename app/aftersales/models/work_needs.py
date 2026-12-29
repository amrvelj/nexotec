"""What a piece of work needs (KAN-1389, AS6-01; build slice 6, section 3.1; decision 11,
rulings 31, 401; ADR-517).

Three needs, each optional: one technician type (the lowest rank that may do the work), any
number of qualifications, and one workplace type or «kein Arbeitsplatz nötig». The three lists
are Planning's (`planning_technician_type`, `planning_qualification`,
`planning_workplace_type`); Aftersales names an entry by rule 2's three-column pattern — a
plain GUID with its owner, the entry's name as the label, and when it was read — refreshed
nightly with the catalogue's labels (`services/need_labels.py`).

They stand on three owners, always as a copy (section 3.1, «copied, never linked»):

- a **service package** (`NeedsMixin` on `service_package`, its qualifications in
  `service_package_qualification`) — the package is the aggregate, they change with its PUT;
- a **kind of work** (`service_work_kind`, its qualifications in
  `service_work_kind_qualification`): the Betrieb's short list in Verwaltung → Werkstatt,
  picked on a job typed by hand (ruling 31);
- a **job** (`NeedsMixin` on `service_order_job`, its qualifications in
  `service_order_job_qualification`), which takes them from a package or a kind of work and
  which the advisor changes on the job. `needs_source` says where they came from; empty means
  nobody gave the job any — «Anforderungen unbekannt» (ruling 31). A job from a package that
  names none has known needs, «keine besonderen Anforderungen» (ruling 401).
"""

import datetime as dt
import enum
import uuid
from typing import Any

from sqlalchemy import JSON, Boolean, CheckConstraint, ForeignKey, String, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, VersionedMixin
from app.core.types import GUID, UTCDateTime
from app.db import Base

# Planning's list entries are named in at most 100 characters (`app/planning/models/lists.py`).
NEED_LABEL_LENGTH = 100
WORK_KIND_NAME_LENGTH = 100
# A job, a package or a kind of work names at most this many qualifications.
QUALIFICATIONS_MAX = 30


class JobNeedsSource(str, enum.Enum):
    """Where a job's needs came from (ADR-517). None stored: nobody gave the job needs."""

    # Put onto the job with a package of the service catalogue (a copy).
    PACKAGE = "package"
    # Taken from the kind of work the advisor picked (a copy).
    WORK_KIND = "work_kind"
    # Set or changed by the advisor on the job.
    TYPED = "typed"


class NeedsMixin:
    """The technician type and the workplace need of a package, a kind of work or a job. The
    qualifications are a child table of each owner."""

    technician_type_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the planning context (TechnicianType.id). No DB-level FK."
    )
    technician_type_label: Mapped[str | None] = mapped_column(String(NEED_LABEL_LENGTH), nullable=True)
    technician_type_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    workplace_type_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the planning context (WorkplaceType.id). No DB-level FK."
    )
    workplace_type_label: Mapped[str | None] = mapped_column(String(NEED_LABEL_LENGTH), nullable=True)
    workplace_type_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # «Kein Arbeitsplatz nötig» (decision 11): never beside a workplace type.
    no_workplace_needed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )


def needs_checks(table: str) -> tuple[CheckConstraint, ...]:
    """The shape every owner of `NeedsMixin` declares (the migration repeats it, ADR-133)."""

    return (
        CheckConstraint(
            "(technician_type_id IS NULL AND technician_type_label IS NULL "
            "AND technician_type_label_refreshed_at IS NULL) OR (technician_type_id IS NOT NULL "
            "AND technician_type_label IS NOT NULL AND technician_type_label_refreshed_at IS NOT NULL)",
            name=f"ck_{table}_technician_type_need",
        ),
        CheckConstraint(
            "(workplace_type_id IS NULL AND workplace_type_label IS NULL "
            "AND workplace_type_label_refreshed_at IS NULL) OR (workplace_type_id IS NOT NULL "
            "AND workplace_type_label IS NOT NULL AND workplace_type_label_refreshed_at IS NOT NULL "
            "AND NOT no_workplace_needed)",
            name=f"ck_{table}_workplace_need",
        ),
    )


class _QualificationNeedMixin:
    qualification_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the planning context (Qualification.id). No DB-level FK."
    )
    qualification_label: Mapped[str] = mapped_column(String(NEED_LABEL_LENGTH), nullable=False)
    qualification_label_refreshed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)


class ServicePackageQualification(_QualificationNeedMixin, PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """A qualification a package's work needs; written with the package (its aggregate)."""

    __tablename__ = "service_package_qualification"
    __table_args__ = (
        UniqueConstraint("package_id", "qualification_id", name="uq_service_package_qualification_package_id"),
    )

    package_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_package.id"), nullable=False)


class ServiceWorkKind(NeedsMixin, PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    """A kind of work (ruling 31): a name the Betrieb keeps in Verwaltung → Werkstatt with the three
    needs, picked on a job typed by hand. The aggregate of its qualifications. Nexotec ships none
    (ADR-517): its needs name the Betrieb's own planner lists. Deleted when no longer wanted — a
    job keeps the copy it took and the name it was picked under."""

    __tablename__ = "service_work_kind"
    __table_args__ = needs_checks("service_work_kind")

    name: Mapped[str] = mapped_column(String(WORK_KIND_NAME_LENGTH), nullable=False)
    # Ruling 176: {language: name} for the languages given; none means «as typed».
    name_translations: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True), nullable=True)


class ServiceWorkKindQualification(
    _QualificationNeedMixin, PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base
):
    __tablename__ = "service_work_kind_qualification"
    __table_args__ = (
        UniqueConstraint("work_kind_id", "qualification_id", name="uq_service_work_kind_qualification_work_kind_id"),
    )

    work_kind_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_work_kind.id"), nullable=False)


class ServiceOrderJobQualification(
    _QualificationNeedMixin, PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base
):
    """A qualification a job needs: a copy from its package or kind of work, or added on the job.
    A child of the order's aggregate (ADR-224): a change moves the order's version."""

    __tablename__ = "service_order_job_qualification"
    __table_args__ = (
        UniqueConstraint("job_id", "qualification_id", name="uq_service_order_job_qualification_job_id"),
    )

    job_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_order_job.id"), nullable=False)
