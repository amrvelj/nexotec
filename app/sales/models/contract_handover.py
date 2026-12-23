"""SalesContractHandover (KAN-1375, HO-01; slice «from signed contract to handover» H-11, A-1;
ADR-408 (1)): the agreed handover of a signed contract, kept in a row of its own beside it.

A signed contract refuses every write (ADR-083). What the seller agrees after signing — today
the appointment «Übergabe am», later the parts the slice adds — lives here, with its own
`version` and `If-Match`, so setting the day never moves the contract's version and never
collides with «Rechnung anfordern» or a colleague's edit of another part.

At most one row per contract (`uq_sales_contract_handover_contract`); none until the first
save. `contract_id` names a Sales row (same context), with no DB-level FK by house convention.

`delivery_date` is an appointment, never a validity date (ADR-408 (2)): the plate's validity
does not read it. `sales_contract.delivery_date`, the older column no screen fills, is still
what «Rechnung anfordern» reads until HO-05 changes that step.
"""

import datetime as dt
import uuid

from sqlalchemy import Boolean, Date, Time, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, VersionedMixin
from app.core.types import GUID
from app.db import Base


class SalesContractHandover(PrimaryKeyMixin, TenantScopedMixin, VersionedMixin, TimestampMixin, Base):
    __tablename__ = "sales_contract_handover"
    __table_args__ = (
        UniqueConstraint("contract_id", name="uq_sales_contract_handover_contract"),
    )

    contract_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    # «Übergabe am»: the agreed day, past days allowed (a handover entered afterwards).
    delivery_date: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    # The optional time of day, Swiss wall-clock time (a meeting at the garage, not an instant).
    delivery_time: Mapped[dt.time | None] = mapped_column(Time(), nullable=True)
    # «voraussichtlich»: the day is an estimate (a factory order whose day is not known yet).
    delivery_tentative: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
