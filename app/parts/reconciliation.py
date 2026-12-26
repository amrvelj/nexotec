"""Parts' outbound references (KAN-963; rule 10, ADR-107): the platform ids its rows hold.
Read-only — see app.core.reconciliation for the mechanism; a finding is reported, never
repaired.

- every row names a Betrieb that exists (`tenant_id`);
- the actor columns of every table that has them (KAN-243).

- a supplier row names a contact that exists (`parts_supplier.contact_id`; ADR-267 — the one
  place in Parts that holds a contact's id);
- a location row names a location that exists (`parts_location.location_id`; ADR-267 (2) — the
  one place in Parts that holds a location's id).

- a purpose names a car that exists, where it names one (`parts_purpose.vehicle_id`; KAN-1006,
  ADR-275 (3)), and a journal row a user that exists (`parts_purchase_movement.actor_id`,
  `parts_stock_movement.actor_id`).

**State, not a reference** (KAN-965, ADR-274 (2)): each stock row is its journal's running total —
on hand the sum of its movements' quantities, the value the sum of their values, the average and
the last sequence its newest movement's. A row that disagrees is a finding; nothing repairs it.

Units, article groups, reasons, articles, their supplier numbers, shelf rows, prices and
alternatives, purchase orders, their lines and shares and the list «Teile ohne Auftrag» hold no
other context's id (they name Parts' own rows). The order's line reference a purpose keeps is
opaque to Parts and is not checked here: Parts never reads the order (decision 92); Aftersales'
reconciliation compares each line with its shares (ADR-273 (5)).
"""

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session

from app.contact.public import contact_reference_check
from app.core.reconciliation import ReconciliationRun, ReferenceCheck, RowsCheck, StateCheck, run_reconciliation
from app.parts.models.article import Article, ArticleAlternative, ArticleSupplierNumber
from app.parts.models.article_location import ArticleLocation, ArticlePrice, PartsLocation
from app.parts.models.master_data import ArticleGroup, Reason, Unit
from app.parts.models.purchase import (
    PartsPurpose,
    PartWithoutOrder,
    PurchaseMovement,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseShare,
)
from app.parts.models.starting_set import StartingSet
from app.parts.models.stock import Stock, StockMovement
from app.parts.models.supplier import Supplier
from app.platform.public import (
    NumberRangeDocumentType,
    actor_reference_checks,
    dealership_reference_check,
    location_reference_check,
    number_known_to_range_check,
    user_reference_check,
)
from app.vehicle.public import vehicle_reference_check

CONTEXT = "parts"

# Every Parts table with created_by / updated_by (KAN-243).
ACTOR_TABLES = (
    Unit,
    ArticleGroup,
    Reason,
    Supplier,
    Article,
    ArticleSupplierNumber,
    PartsLocation,
    ArticleLocation,
    ArticlePrice,
    ArticleAlternative,
    PartsPurpose,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseShare,
    PartWithoutOrder,
    Stock,
)


def _journal(column) -> ColumnElement:
    return select(column).where(StockMovement.stock_id == Stock.id).correlate(Stock).scalar_subquery()


def _newest(column) -> ColumnElement:
    return (
        select(column)
        .where(StockMovement.stock_id == Stock.id)
        .order_by(StockMovement.sequence.desc())
        .limit(1)
        .correlate(Stock)
        .scalar_subquery()
    )


def _stock_disagrees_with_its_journal() -> ColumnElement[bool]:
    return or_(
        Stock.on_hand != func.coalesce(_journal(func.sum(StockMovement.quantity)), 0),
        Stock.value != func.coalesce(_journal(func.sum(StockMovement.value)), 0),
        Stock.last_sequence != func.coalesce(_journal(func.max(StockMovement.sequence)), 0),
        Stock.average.is_distinct_from(_newest(StockMovement.average_after)),
    )


CHECKS: list[ReferenceCheck | StateCheck | RowsCheck] = [
    *(
        dealership_reference_check(
            label=f"{model.__tablename__}.tenant_id -> dealership.id",
            source_model=model,
            source_row_id_column=model.id,
            source_fk_column=model.tenant_id,
        )
        for model in (
            Unit,
            ArticleGroup,
            Reason,
            StartingSet,
            Supplier,
            Article,
            ArticleSupplierNumber,
            PartsLocation,
            ArticleLocation,
            ArticlePrice,
            ArticleAlternative,
            PartsPurpose,
            PurchaseOrder,
            PurchaseOrderLine,
            PurchaseShare,
            PartWithoutOrder,
            PurchaseMovement,
            Stock,
            StockMovement,
        )
    ),
    contact_reference_check(
        label="parts_supplier.contact_id -> contact.id",
        source_model=Supplier,
        source_row_id_column=Supplier.id,
        source_fk_column=Supplier.contact_id,
    ),
    location_reference_check(
        label="parts_location.location_id -> location.id",
        source_model=PartsLocation,
        source_row_id_column=PartsLocation.id,
        source_fk_column=PartsLocation.location_id,
    ),
    vehicle_reference_check(
        label="parts_purpose.vehicle_id -> vehicle_mdm.id",
        source_model=PartsPurpose,
        source_row_id_column=PartsPurpose.id,
        source_fk_column=PartsPurpose.vehicle_id,
        nullable=True,
    ),
    user_reference_check(
        label="parts_purchase_movement.actor_id -> user.id",
        source_model=PurchaseMovement,
        source_row_id_column=PurchaseMovement.id,
        source_fk_column=PurchaseMovement.actor_id,
        nullable=True,
    ),
    user_reference_check(
        label="parts_stock_movement.actor_id -> user.id",
        source_model=StockMovement,
        source_row_id_column=StockMovement.id,
        source_fk_column=StockMovement.actor_id,
        nullable=True,
    ),
    StateCheck(
        label="parts_stock disagrees with its journal (on hand, value, average or last sequence)",
        source_model=Stock,
        source_row_id_column=Stock.id,
        where=_stock_disagrees_with_its_journal,
    ),
    *actor_reference_checks(*ACTOR_TABLES),
    # --- every number is one the business's number range has handed out (KAN-1335) ---
    number_known_to_range_check(
        label="parts_purchase_order.number is not a number the business's range has handed out",
        source_model=PurchaseOrder,
        source_row_id_column=PurchaseOrder.id,
        tenant_column=PurchaseOrder.tenant_id,
        number_column=PurchaseOrder.number,
        document_type=NumberRangeDocumentType.PARTS_ORDER,
    ),
    number_known_to_range_check(
        label="parts_purchase_movement.document_number is not a number the business's range has handed out",
        source_model=PurchaseMovement,
        source_row_id_column=PurchaseMovement.id,
        tenant_column=PurchaseMovement.tenant_id,
        number_column=PurchaseMovement.document_number,
        document_type=NumberRangeDocumentType.PARTS_WRITE_OFF,
        source_where=lambda: PurchaseMovement.document_number.is_not(None),
    ),
]


def run(db: Session) -> ReconciliationRun:
    return run_reconciliation(db, context=CONTEXT, checks=CHECKS)
