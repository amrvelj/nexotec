"""Parts' outbound references (KAN-963; rule 10, ADR-107): the platform ids its rows hold.
Read-only — see app.core.reconciliation for the mechanism; a finding is reported, never
repaired.

- every row names a Betrieb that exists (`tenant_id`);
- the actor columns of every table that has them (KAN-243).

Units, article groups and reasons hold no other context's id. The location, the supplier
(a contact) and the vehicle join here with the tables that name them (the article and after).
"""

from sqlalchemy.orm import Session

from app.core.reconciliation import ReconciliationRun, ReferenceCheck, StateCheck, run_reconciliation
from app.parts.models.master_data import ArticleGroup, Reason, Unit
from app.parts.models.starting_set import StartingSet
from app.platform.public import actor_reference_checks, dealership_reference_check

CONTEXT = "parts"

# Every Parts table with created_by / updated_by (KAN-243).
ACTOR_TABLES = (Unit, ArticleGroup, Reason)

CHECKS: list[ReferenceCheck | StateCheck] = [
    *(
        dealership_reference_check(
            label=f"{model.__tablename__}.tenant_id -> dealership.id",
            source_model=model,
            source_row_id_column=model.id,
            source_fk_column=model.tenant_id,
        )
        for model in (Unit, ArticleGroup, Reason, StartingSet)
    ),
    *actor_reference_checks(*ACTOR_TABLES),
]


def run(db: Session) -> ReconciliationRun:
    return run_reconciliation(db, context=CONTEXT, checks=CHECKS)
