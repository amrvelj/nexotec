"""Offer and contract versions (FR-S-13; KAN-928 PR-3; ADR-276).

A version is written **on generation, never on edit**: every generated
document of an offer or a contract writes one immutable row in the same
transaction (`services/versions.py`), and confirming a contract writes its
final one. Editing a draft writes none — a draft is working state.

Each row holds what the deal said at that moment, as plain JSON blocks:
the frozen `vehicle_snapshot`, the `pricing` build-up and the `trade_in`,
a contract's legal texts (`terms`, KAN-1329) and, signed, the buyer's address (KAN-1623), plus the actor and the time. `version_number` counts per offer or contract
from 1 (a copied offer starts its own lineage at 1); a generation names the
document it made (`document_id`), the confirmation names none
(`kind = confirmed`). Generations made before this table existed have no
row: a snapshot is never made up afterwards, so their documents stay the
only record of them.

The database refuses UPDATE and DELETE (`refuse_changes_on`). A soft delete
of the offer (`deleted_at`) leaves its versions, as FR-S-13 asks. One DELETE
passes (KAN-1695, ADR-NEW-1695-b): the versions of a **draft** nobody changed
for 30 days go with it, while the removal holds its door open
(`services/draft_retention.py`). A draft was never sent, so they record
nothing anybody was given; a sent offer's are refused through the door too.
"""

import datetime as dt
import enum
import uuid
from typing import Any

from sqlalchemy import DDL, JSON, Index, Integer, String, UniqueConstraint, event
from sqlalchemy.orm import Mapped, mapped_column

from app.core.append_only import REFUSED_SQLSTATE, door_setting, refuse_changes_on
from app.core.base import PrimaryKeyMixin, TenantScopedMixin, utcnow
from app.core.enum_type import StoredEnum
from app.core.types import GUID, UTCDateTime
from app.db import Base


class VersionKind(str, enum.Enum):
    GENERATED = "generated"  # a document was generated from it
    CONFIRMED = "confirmed"  # the contract was signed: its final version


class _VersionColumns(PrimaryKeyMixin, TenantScopedMixin):
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[VersionKind] = mapped_column(StoredEnum(VersionKind, length=16), nullable=False)
    # The sales_document this generation made (same context); null for the confirmation.
    document_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    vehicle_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    pricing: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    trade_in: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="Owned by the platform context (User). No DB-level FK."
    )
    # The actor's name as it stood: a version is a record of its moment, never refreshed.
    created_by_label: Mapped[str | None] = mapped_column(String(200), nullable=True)


class SalesOfferVersion(_VersionColumns, Base):
    __tablename__ = "sales_offer_version"
    __table_args__ = (
        UniqueConstraint("offer_id", "version_number", name="uq_sales_offer_version_number"),
        Index("ix_sales_offer_version_offer", "tenant_id", "offer_id"),
    )

    offer_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)


class SalesContractVersion(_VersionColumns, Base):
    __tablename__ = "sales_contract_version"
    __table_args__ = (
        UniqueConstraint("contract_id", "version_number", name="uq_sales_contract_version_number"),
        Index("ix_sales_contract_version_contract", "tenant_id", "contract_id"),
    )

    contract_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    # KAN-1329 (ADR-437): the legal texts this version printed or signed, as worded then
    # (`services/contract_terms.py`). The confirmed version's are what a signed contract prints
    # from then on. Null on a version written before them: that contract agreed none.
    terms: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # KAN-1623: the lines printed under the buyer's name, on the confirmed version only — the address
    # the contract was signed with, which a signed contract prints from then on. Null on a generated
    # version and on one signed before it: that contract prints the buyer's current domicile.
    buyer_address: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)


# The door the removal of untouched drafts holds open while it deletes their versions.
DRAFT_REMOVAL = "sales_draft_removal"

# `app.core.append_only`'s own function for the table, with the one DELETE let through. The Sales
# migration `d5f2a8c03e71` installs the same text.
_REFUSE_BUT_A_DRAFTS_REMOVAL = (
    "CREATE OR REPLACE FUNCTION sales_offer_version_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
    f"IF TG_OP = 'DELETE' AND coalesce(current_setting('{door_setting(DRAFT_REMOVAL)}', true), '') = 'open' "
    "AND EXISTS (SELECT 1 FROM sales_offer WHERE id = OLD.offer_id AND status = 'draft') THEN RETURN OLD; END IF; "
    "RAISE EXCEPTION '% on sales_offer_version is refused: its rows are never changed (ADR-276)', TG_OP "
    f"USING ERRCODE = '{REFUSED_SQLSTATE}'; END $$"
)

refuse_changes_on(SalesOfferVersion.__table__)  # type: ignore[arg-type]
event.listen(  # after the line above, whose function it replaces
    SalesOfferVersion.__table__,
    "after_create",
    DDL(_REFUSE_BUT_A_DRAFTS_REMOVAL.replace("%", "%%")).execute_if(dialect="postgresql"),
)
refuse_changes_on(SalesContractVersion.__table__)  # type: ignore[arg-type]
