"""A user whose working time the Betrieb keeps: one row per user and Betrieb, made on the first
write. Its `version` stands for all of the person's patterns: one lock and one If-Match per
person, and the version the fact `worktime.pattern.changed` carries. A stamp takes the same lock and
moves no version (KAN-1876)."""

import datetime as dt
import uuid

from sqlalchemy import String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TimestampMixin, VersionedMixin
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.worktime.models.tenancy import WorktimeTenantMixin

LABEL_LENGTH = 200


class WorktimePerson(PrimaryKeyMixin, WorktimeTenantMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "worktime_person"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_worktime_person_id_tenant_id"),
        UniqueConstraint("tenant_id", "user_id", name="uq_worktime_person_tenant_user"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    user_label: Mapped[str] = mapped_column(String(LABEL_LENGTH), nullable=False)
    user_label_refreshed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    # When the person closed the notice on what a stamp records; it is shown until then.
    stamp_notice_seen_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
