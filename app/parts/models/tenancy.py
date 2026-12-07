"""The tenant column every Parts table carries, child tables included (ADR-221 T7's pattern,
kept for Parts): the export scope and the reconciliation stay one clause each, and a query
never needs a join to know whose row it reads."""

import uuid

from sqlalchemy.orm import Mapped, mapped_column

from app.core.types import GUID


class PartsTenantMixin:
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, index=True, comment="Owned by the platform context (Dealership.id). No DB-level FK."
    )
