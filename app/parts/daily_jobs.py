"""Parts' daily jobs, registered in `app/daily_job_registry.py` (KAN-963).

- `parts.supplier_labels` (`run_daily_supplier_labels`; ADR-267): a supplier row's copy of
  its contact's name is re-read from Contact, so a contact renamed in Kontakte reaches Parts
  within a day. A refreshed copy is not a repair (`.claude/rules/events.md`).
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.parts.services.suppliers import refresh_supplier_labels

logger = logging.getLogger(__name__)


def run_daily_supplier_labels(db: Session) -> None:
    report = refresh_supplier_labels(db)
    logger.info(
        "parts.supplier_labels: %d supplier(s) relabelled, %d left alone (no contact, or a merged one)",
        len(report.changed),
        len(report.unresolved),
    )
