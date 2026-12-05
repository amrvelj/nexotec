"""Parts' outbound references (KAN-963; rule 10, ADR-107): the platform ids its rows hold.
Read-only — see app.core.reconciliation for the mechanism; a finding is reported, never
repaired.

- every row names a Betrieb that exists (`tenant_id`);
- the actor columns of every table that has them (KAN-243).

- a supplier row names a contact that exists (`parts_supplier.contact_id`; ADR-267 — the one
  place in Parts that holds a contact's id).

Units, article groups, reasons, articles and their supplier numbers hold no other context's id
(a supplier number names Parts' own supplier row). The location and the vehicle join here with
the tables that name them.
"""

from sqlalchemy.orm import Session

from app.contact.public import contact_reference_check
from app.core.reconciliation import ReconciliationRun, ReferenceCheck, StateCheck, run_reconciliation
from app.parts.models.article import Article, ArticleSupplierNumber
from app.parts.models.master_data import ArticleGroup, Reason, Unit
from app.parts.models.starting_set import StartingSet
from app.parts.models.supplier import Supplier
from app.platform.public import actor_reference_checks, dealership_reference_check

CONTEXT = "parts"

# Every Parts table with created_by / updated_by (KAN-243).
ACTOR_TABLES = (Unit, ArticleGroup, Reason, Supplier, Article, ArticleSupplierNumber)

CHECKS: list[ReferenceCheck | StateCheck] = [
    *(
        dealership_reference_check(
            label=f"{model.__tablename__}.tenant_id -> dealership.id",
            source_model=model,
            source_row_id_column=model.id,
            source_fk_column=model.tenant_id,
        )
        for model in (Unit, ArticleGroup, Reason, StartingSet, Supplier, Article, ArticleSupplierNumber)
    ),
    contact_reference_check(
        label="parts_supplier.contact_id -> contact.id",
        source_model=Supplier,
        source_row_id_column=Supplier.id,
        source_fk_column=Supplier.contact_id,
    ),
    *actor_reference_checks(*ACTOR_TABLES),
]


def run(db: Session) -> ReconciliationRun:
    return run_reconciliation(db, context=CONTEXT, checks=CHECKS)
