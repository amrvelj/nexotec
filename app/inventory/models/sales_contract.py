"""Stock's projection of the Sales contracts it needs to know about (KAN-630).

ADR-131 puts Stock below Sales: Stock never asks Sales. What its two rules
need from Sales — the orphan sweep (does the contract holding a reservation
still stand, and does it name that car?) and «Einkauf stornieren» (did a
contract on the car request its invoice?) — Stock keeps here, fed by Sales'
own facts through the outbox: `sales.contract.created`, `.vehicle_changed`,
`.confirmed`, `.invoice_requested`, `.cancelled` and `.reopened`, each
consumed idempotently (app.inventory.consumers), and by
`scripts/backfill_inventory_sales_contract_projection.py` for contracts that
existed before. Written only by Stock; Sales' tables are never read here
(the nightly reconciliation compares the two, rule 10; the car a contract
names not yet, KAN-1588 brings that comparison).

Delivery is at-least-once and unordered, so every write is a merge that
gives the same row whatever order the facts arrive in: the status only
moves up `_RANK` (cancelled is final) within one life of the contract — a
reopen (KAN-928) starts a new one, `reopen_count` — `invoice_requested_at`
and `stock_item_id` are set once, and the car the contract names is the one
the newest fact states that says anything about it.
"""

import datetime as dt
import enum
import uuid

from sqlalchemy import Boolean, CheckConstraint, Index, Integer, String, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, utcnow
from app.core.enum_type import StoredEnum
from app.core.types import GUID, UTCDateTime
from app.db import Base


class ProjectedContractStatus(str, enum.Enum):
    """Sales' contract status as Stock knows it — Stock's own enum, the same
    values as Sales' (`sales_contract.status`), so reconciliation compares
    the stored values directly."""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    INVOICED = "invoiced"
    CANCELLED = "cancelled"


# The order a contract moves in: pending -> confirmed -> invoiced, and
# pending or confirmed -> cancelled, which is final for that life of the
# contract. A fact never lowers it; only a fact of a later life (a higher
# `reopen_count`, KAN-928) sets it afresh.
RANK: dict[ProjectedContractStatus, int] = {
    ProjectedContractStatus.PENDING: 0,
    ProjectedContractStatus.CONFIRMED: 1,
    ProjectedContractStatus.INVOICED: 2,
    ProjectedContractStatus.CANCELLED: 3,
}


class InventorySalesContract(PrimaryKeyMixin, TenantScopedMixin, Base):
    __tablename__ = "inventory_sales_contract"
    __table_args__ = (
        UniqueConstraint("tenant_id", "contract_id", name="uq_inventory_sales_contract_tenant_id_contract_id"),
        # «Einkauf stornieren»: the contracts on one car.
        Index("ix_inventory_sales_contract_tenant_id_stock_item_id", "tenant_id", "stock_item_id"),
        CheckConstraint(
            "named_stock_item_id IS NULL OR named_stock_item_known",
            name="ck_inventory_sales_contract_named_stock_item_known",
        ),
    )

    contract_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the sales context (SalesContract.id). No DB-level FK."
    )
    # Rule 2's display label (the contract number) and when it was read. Null
    # until a fact that carries the number arrives (`sales.contract.confirmed`
    # does not).
    contract_label: Mapped[str | None] = mapped_column(String(16), nullable=True)
    contract_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    status: Mapped[ProjectedContractStatus] = mapped_column(
        StoredEnum(ProjectedContractStatus, length=16), nullable=False
    )
    # The stock car whose invoice the contract requested (from
    # `sales.contract.invoice_requested`); Stock's own id.
    stock_item_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    # When Sales requested the invoice («Rechnung anfordern»): the event's
    # occurred_at, or Sales' column when the backfill wrote it.
    invoice_requested_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # KAN-1587 (ADR-420 (4)): the stock car the contract names, whether or not
    # it asked for its invoice yet (`stock_item_id` above). `named_stock_item_known`
    # says whether Stock was ever told: unknown is never read as «names none».
    # `named_stock_item_stated_at` is the `occurred_at` of the fact that said so
    # — a newer one replaces it — and null for what the migration took from
    # Stock's own reservations, which any fact replaces.
    named_stock_item_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    named_stock_item_known: Mapped[bool] = mapped_column(
        Boolean(), nullable=False, default=False, server_default=false()
    )
    named_stock_item_stated_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # KAN-928: Sales' `reopenCount` of the newest life of the contract a fact
    # stated. A contract cancelled before signing can be reopened; its facts
    # then carry a higher count, and the merge compares (count, RANK): a fact
    # of a later life wins whatever the status, one of an earlier life never
    # changes the status. «Cancelled is final» holds within one life.
    reopen_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    updated_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)


class InventorySalesContractBackfill(PrimaryKeyMixin, Base):
    """One row per committed run of the projection's backfill (KAN-630).
    Its presence is what tells Stock the projection covers the contracts
    whose facts were published before its consumers existed: until a run
    is recorded, a fact Stock's consumer never applied counts as unapplied,
    published or not, and the sweep releases no reservation whose contract
    Stock has never heard of (app.inventory.services.sales_contract)."""

    __tablename__ = "inventory_sales_contract_backfill"

    completed_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    contracts_read: Mapped[int] = mapped_column(Integer, nullable=False)
    rows_written: Mapped[int] = mapped_column(Integer, nullable=False)
