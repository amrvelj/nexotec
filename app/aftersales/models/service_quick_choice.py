"""The «Schnellwahl» (KAN-1667): the packages of the service catalogue a Betrieb shows as buttons
on its workshop orders, in one order of its own.

An aggregate beside the package, never a column of it: moving a button would otherwise move a
package's `version` and refuse whoever edits that package.

- `service_quick_choice` — one row per Betrieb, carrying the list's `version`. It exists from the
  list's first write on; until then the list reads as empty at version 1 (a read never writes).
- `service_quick_choice_entry` — a package on the list and its place, from 1, without a gap.
  A package stands there once, and only while it is active (`services/package_quick_choice.py`).

Nexotec marks nothing (ruling 174): no migration and no seed fills the list.
"""

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, VersionedMixin
from app.core.types import GUID
from app.db import Base


class ServiceQuickChoice(PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "service_quick_choice"
    __table_args__ = (UniqueConstraint("tenant_id", name="uq_service_quick_choice_tenant"),)


class ServiceQuickChoiceEntry(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "service_quick_choice_entry"
    __table_args__ = (
        UniqueConstraint("quick_choice_id", "package_id", name="uq_service_quick_choice_entry_package"),
        UniqueConstraint("quick_choice_id", "place", name="uq_service_quick_choice_entry_place"),
        CheckConstraint("place >= 1", name="ck_service_quick_choice_entry_place"),
    )

    quick_choice_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_quick_choice.id"), nullable=False)
    package_id: Mapped[uuid.UUID] = mapped_column(GUID(), ForeignKey("service_package.id"), nullable=False, index=True)
    place: Mapped[int] = mapped_column(Integer, nullable=False)
