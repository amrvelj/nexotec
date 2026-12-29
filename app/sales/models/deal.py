"""SalesDeal — the ADR-060 grid-facing read model, and `SalesNumberSequence`
— the per-tenant, per-series number allocator (contracts today; offers draw
from Platform's number range since KAN-207, their series retired by KAN-540).

Why a materialized table rather than `UNION ALL sales_offer, sales_contract`
at query time: `app.core.pagination.paginate_query_sorted` takes a single
`model: type[ModelT]` and reaches for `model.id`/`model.created_at` — a
union subquery is not a model; U-03's "a column with no index is not
shipped as sortable" is unachievable over a union; and derived columns
(here: margin, once PR-3 lands) would have to be recomputed per row per
page. `sales_deal` is instead written SYNCHRONOUSLY, in the same local
transaction as every offer/contract mutation, through exactly one function
— `app.sales.services.deal_projection.upsert_deal_projection` — so there is
no ADR-047 question and no eventual-consistency window on a grid the
seller just wrote to.

`id` is deliberately NOT a fresh UUIDv7 on every row: it equals whichever
of `offer_id`/`contract_id` is this deal's *stable* identity — the
confirmed reference prototype's own grid shows exactly one row per deal
lineage, never two, once "Vertrag erzeugen" turns an offer into a contract
(the offer's own number simply stops appearing in the grid; it lives on
only as `offer_number` lineage on the contract's own detail header). So:
a deal that originated as a bare offer keys on `offer.id`; the moment a
contract is created FROM that offer, the SAME row is updated in place
(`entity_type` flips to "contract", `number` becomes the contract number)
— never a second row. A contract created directly, with no prior offer,
keys on its own `contract.id`.

Deliberately has NO group-read endpoint anywhere (contrast
app.inventory's ADR-055 group listing, which is a second, hand-authored
schema over the SAME table) — margin, discount and trade-in purchase price
stay private to the legal entity (ADR-029/ADR-049) by there being no
cross-tenant reader of this table at all, not by remembering to exclude
columns from one.

Columns grow additively across PR-3/5/6/7 as the underlying capability
lands (margin in PR-3, trade-in fields in PR-5, financing/signed_at in
PR-6, invoice_ref/documents_count in PR-7) — this is the expected shape of
a materialized read model, not schema churn.
"""

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import DECIMAL, Boolean, Date, Index, Integer, String, and_, bindparam, case, type_coerce
from sqlalchemy.orm import Mapped, column_property, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin
from app.core.relative_dates import today_in_session_zone
from app.core.text_collation import IDENTIFIER_TEXT, text_sort_index_key
from app.core.types import GUID, UTCDateTime
from app.db import Base


class SalesNumberSequence(Base):
    """Row-lock allocator, one row per (tenant_id, series) — mirrors
    app.inventory's per-tenant StockNumberSequence, with an added `series`
    column. The "offer" series went with KAN-540 (sales migration
    `976ea5f43dc0` deleted its rows). The "contract" series numbers nothing any
    more: contracts draw from the Betrieb's `sales_contract` range in Platform
    (KAN-1335), and this row is only kept in step so that the code from before
    KAN-1335 numbers on correctly after a rollback (ADR-443,
    `services/numbering.py`).
    """

    __tablename__ = "sales_number_sequence"

    tenant_id: Mapped[uuid.UUID] = mapped_column(GUID(), primary_key=True)
    series: Mapped[str] = mapped_column(String(16), primary_key=True)
    next_value: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class SalesDeal(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    __tablename__ = "sales_deal"

    entity_type: Mapped[str] = mapped_column(String(16), nullable=False)  # "offer" | "contract"
    # Null on a draft offer's row, and on a draft's that was cancelled (KAN-1695).
    number: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True, info=IDENTIFIER_TEXT)
    status: Mapped[str] = mapped_column(String(16), nullable=False)

    offer_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    offer_number: Mapped[str | None] = mapped_column(String(16), nullable=True, info=IDENTIFIER_TEXT)
    contract_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    contract_number: Mapped[str | None] = mapped_column(String(16), nullable=True, info=IDENTIFIER_TEXT)

    contact_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    contact_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    contact_locality: Mapped[str | None] = mapped_column(String(100), nullable=True)
    contact_denorm_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    vehicle_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # KAN-570: the stock car's number, the live entity's rule-2 label
    # (`stock_item_label`, KAN-157 — copied once, never refreshed: a stock
    # number never changes). Indexed because the grid sorts by it (U-03).
    stock_item_label: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True, info=IDENTIFIER_TEXT)
    # KAN-200: the responsible seller of the live entity (the contract's once
    # one exists, else the offer's), so the list can show "whose" and filter
    # the unassigned queue (FR-A-37) without joining the entity tables.
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, index=True, comment="Owned by the platform context (User). No DB-level FK."
    )
    # Its sort index, under the text sort collation, is declared below the class (KAN-740).
    owner_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    owner_label_refreshed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    gross_price: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    # Entity-private (ADR-029/ADR-049) — never exposed via any group-scoped
    # endpoint, enforced structurally by there being none (see module
    # docstring), not by column filtering.
    margin: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)

    documents_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # KAN-553 (ADR-115): the live entity's «Fahrzeug im Lager geändert» flag,
    # for the grid's filter and marker.
    vehicle_changed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # KAN-926: the live entity's «Fahrzeug nicht mehr im Lager».
    vehicle_removed_from_stock_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # KAN-928: when a contract row's contract was signed (null on an offer's
    # row and for an unsigned contract) — so a row menu can disable
    # «Wieder öffnen» on a contract signed and then cancelled, with its
    # reason, before the click (ADR-061), as the contract's own page does.
    contract_signed_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    # KAN-1375 (HO-01, H-11): the contract's agreed handover (`sales_contract_handover`), for the
    # view «Übergaben» and its columns; null on an offer's row and on a contract without one. The
    # time is the row's «HH:MM» text (zero-padded, so it sorts in byte order and a text filter
    # finds «08:30»); the handover row keeps it as a time of day.
    delivery_date: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    delivery_time: Mapped[str | None] = mapped_column(String(5), nullable=True, info=IDENTIFIER_TEXT)
    delivery_tentative: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    # KAN-1376 (HO-02, H-1, H-4): the deposit asked for now — the latest one agreed after signing,
    # else the contract's own; null on an offer's row. The amount is entity-private, as `margin`.
    deposit_amount: Mapped[Decimal | None] = mapped_column(DECIMAL(12, 2), nullable=True)
    deposit_due_date: Mapped[dt.date | None] = mapped_column(Date(), nullable=True)
    # KAN-1378 (HO-04, H-9): «Papiere offen» — a signed contract with a point of its registration
    # still open (`contract_registration.is_registration_open`); false on an offer's row.
    papers_open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")


# KAN-740 (ADR-190): the deal list's sort by responsible seller runs under the text sort collation;
# its index is built under the same one, or it serves neither the ORDER BY nor the keyset `>`.
Index("ix_sales_deal_owner_label", text_sort_index_key(SalesDeal.__table__.c.owner_label))


# KAN-461 PR-4c: the list's status column, as the cell shows it. An offer's «open» and a contract's
# «pending» both read «Offen», so the filter offers one «Offen» that finds both; the column sorts in
# the order a deal passes it: open, confirmed, invoiced, cancelled. Derived on read, never stored.
SalesDeal.grid_status = column_property(  # type: ignore[attr-defined]
    type_coerce(
        case((SalesDeal.status == "pending", "open"), else_=SalesDeal.status),
        String(),
    ).label("grid_status"),
    deferred=True,
)
SalesDeal.grid_status_rank = column_property(  # type: ignore[attr-defined]
    type_coerce(
        case(
            (SalesDeal.status.in_(("open", "pending")), 1),
            (SalesDeal.status == "confirmed", 2),
            (SalesDeal.status == "invoiced", 3),
            (SalesDeal.status == "cancelled", 4),
            else_=0,
        ),
        Integer(),
    ).label("grid_status_rank"),
    deferred=True,
)


def _swiss_today() -> dt.date:
    """Today in Switzerland: the day «Anzahlung überfällig» is judged on."""

    return today_in_session_zone()[0]


# KAN-1376 (HO-02, H-4): «Anzahlung überfällig» — a signed contract whose deposit was due before
# today. Worked out on read, never stored: a stored mark would be wrong the next morning. The day
# is bound when the statement runs, so the mapped expression never keeps the day it was built on.
SalesDeal.deposit_overdue = column_property(  # type: ignore[attr-defined]
    type_coerce(
        case(
            (
                and_(
                    SalesDeal.entity_type == "contract",
                    SalesDeal.status.in_(("confirmed", "invoiced")),
                    SalesDeal.deposit_due_date < bindparam(
                        "sales_deal_today", callable_=lambda: _swiss_today(), type_=Date()
                    ),
                ),
                True,
            ),
            else_=False,
        ),
        Boolean(),
    ).label("deposit_overdue"),
    deferred=False,
)
