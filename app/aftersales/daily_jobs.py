"""Aftersales' daily jobs, registered by `app/daily_job_registry.py::register_daily_jobs`
(a composition root), each with its log line:

- `aftersales.order_labels` (KAN-837, KAN-845): a workshop order's copies of
  its contacts', car's and location's names, and its labour positions'
  category names, refreshed through the owners' `public`;
- `aftersales.package_labels` (KAN-818): a service-catalogue position's
  labour category name;
- `aftersales.due_date_labels` (KAN-1529): a due date's copy of its car's
  name;
- `aftersales.booking_releases` (KAN-812; ADR-047 addendum): a release in the
  planner a workshop order decided that did not go through is carried out —
  a repair, so the worker registers it after `reconciliation.run_all`;
- `aftersales.work_follows` (KAN-814 part 2c; ADR-047 addendum): the planner's
  follow of a technician's start that did not go through is carried out — a
  repair as well;
- `aftersales.work_ends` (KAN-814 part 2d; ADR-047 addendum): the planner's end
  of a job's work that did not go through is carried out — a repair as well.
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from app.aftersales.services.booking_releases import run_daily_repair as run_daily_booking_release_repair
from app.aftersales.services.due_date_labels import refresh_due_date_labels
from app.aftersales.services.order_references import refresh_order_labels
from app.aftersales.services.package_labels import refresh_package_labels
from app.aftersales.services.work_ends import run_daily_repair as run_daily_work_end_repair
from app.aftersales.services.work_follows import run_daily_repair as run_daily_work_follow_repair

logger = logging.getLogger(__name__)


def run_daily_order_labels(db: Session) -> None:
    report = refresh_order_labels(db)
    logger.info(
        "aftersales.order_labels: %d workshop order label(s) changed, %d left alone (no such record, or a merged one);"
        " %d position category name(s) changed, %d kept on a frozen order, %d left alone (no such category)",
        len(report.changed),
        len(report.unresolved),
        len(report.positions_changed),
        len(report.positions_kept),
        len(report.positions_unresolved),
    )


def run_daily_package_labels(db: Session) -> None:
    report = refresh_package_labels(db)
    logger.info(
        "aftersales.package_labels: %d service-package label(s) changed, %d left alone (no such category or article)",
        len(report.changed),
        len(report.unresolved),
    )


def run_daily_due_date_labels(db: Session) -> None:
    report = refresh_due_date_labels(db)
    logger.info(
        "aftersales.due_date_labels: %d due date car name(s) changed, %d restamped, %d left alone"
        " (no such record, or a merged one)",
        len(report.changed),
        report.restamped,
        len(report.unresolved),
    )


__all__ = [
    "run_daily_booking_release_repair",
    "run_daily_due_date_labels",
    "run_daily_order_labels",
    "run_daily_package_labels",
    "run_daily_work_end_repair",
    "run_daily_work_follow_repair",
]
