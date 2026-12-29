"""The tenant column every worktime table carries, child tables included (the ADR-221 T7 rule):
the export scope and the reconciliation stay one clause each."""

import uuid

from sqlalchemy.orm import Mapped, mapped_column

from app.core.types import GUID


class WorktimeTenantMixin:
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True, comment="Owned by the platform context (Dealership.id). No DB-level FK."
    )
