"""The service catalogue's nightly label refresh (rule 2, rule 10; KAN-818, KAN-964 PR-6).

Split out of `service_packages.py` (the size ratchet): each package position's copies of another
context's names — a labour category's (platform) and, since KAN-964 PR-6, an article's number and
name (parts) — are re-read through the owner's `public` and refreshed in place; a refresh moves no
package version. `aftersales.package_labels` runs it nightly; the worker's gauge
`dms.label.age_seconds{label="aftersales.package"}` reads `oldest_package_label_age_seconds`.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.aftersales.models.service_package import (
    ARTICLE_LABEL_LENGTH,
    CATEGORY_LABEL_LENGTH,
    ServicePackagePosition,
)
from app.aftersales.services.need_labels import oldest_need_label_stamp, refresh_need_labels
from app.core.base import utcnow
from app.parts.public import article_labels
from app.platform.public import labour_category_labels


@dataclass
class PackageLabelReport:
    changed: list[tuple[uuid.UUID, str | None, str]] = field(default_factory=list)
    unresolved: list[uuid.UUID] = field(default_factory=list)
    restamped: int = 0


_BATCH = 500


def refresh_package_labels(db: Session, *, commit: Callable[[], None] | None = None) -> PackageLabelReport:
    """Re-reads every package position's labour-category name through
    `platform.public` and every article's number and name through `parts.public` (KAN-964 PR-6), in id order, one commit per batch read FOR NO KEY UPDATE
    SKIP LOCKED. A copy refreshed on purpose: no package version moves. A
    category that names nothing is left alone (reconciliation reports it)."""

    finish = commit or db.commit
    report = PackageLabelReport()
    _refresh_category_labels(db, report, finish)
    _refresh_article_labels(db, report, finish)
    # KAN-1389: what a package, a kind of work and a job need — Planning's list entries' names.
    refresh_need_labels(db, report, finish)
    return report


def _refresh_category_labels(db: Session, report: PackageLabelReport, finish: Callable[[], None]) -> None:
    last_id: uuid.UUID | None = None
    while True:
        stmt = (
            select(ServicePackagePosition)
            .where(ServicePackagePosition.labour_category_id.is_not(None))
            .order_by(ServicePackagePosition.id)
            .limit(_BATCH)
            .with_for_update(key_share=True, skip_locked=True)
        )
        if last_id is not None:
            stmt = stmt.where(ServicePackagePosition.id > last_id)
        batch = list(db.scalars(stmt))
        if not batch:
            return
        last_id = batch[-1].id
        now = utcnow()
        by_tenant: dict[uuid.UUID, set[uuid.UUID]] = {}
        for position in batch:
            assert position.labour_category_id is not None
            by_tenant.setdefault(position.tenant_id, set()).add(position.labour_category_id)
        labels = {
            tenant_id: labour_category_labels(db, dealership_id=tenant_id, category_ids=sorted(ids))
            for tenant_id, ids in by_tenant.items()
        }
        restamp: list[uuid.UUID] = []
        for position in batch:
            assert position.labour_category_id is not None
            found = labels[position.tenant_id].get(position.labour_category_id)
            if found is None:
                report.unresolved.append(position.id)
                continue
            current = found.name[:CATEGORY_LABEL_LENGTH]
            if current == position.labour_category_label:
                restamp.append(position.id)
                continue
            report.changed.append((position.id, position.labour_category_label, current))
            position.labour_category_label = current
            position.labour_category_label_refreshed_at = now
        db.flush()
        if restamp:
            db.execute(
                update(ServicePackagePosition)
                .where(ServicePackagePosition.id.in_(restamp))
                .values(labour_category_label_refreshed_at=now, updated_at=ServicePackagePosition.updated_at)
                .execution_options(synchronize_session=False)
            )
            report.restamped += len(restamp)
        finish()


def _refresh_article_labels(db: Session, report: PackageLabelReport, finish: Callable[[], None]) -> None:
    """KAN-964 PR-6: the article positions' number and name, through `parts.public`, as the
    categories are refreshed. An article that names nothing is left alone (reported)."""

    last_id: uuid.UUID | None = None
    while True:
        stmt = (
            select(ServicePackagePosition)
            .where(ServicePackagePosition.article_id.is_not(None))
            .order_by(ServicePackagePosition.id)
            .limit(_BATCH)
            .with_for_update(key_share=True, skip_locked=True)
        )
        if last_id is not None:
            stmt = stmt.where(ServicePackagePosition.id > last_id)
        batch = list(db.scalars(stmt))
        if not batch:
            return
        last_id = batch[-1].id
        now = utcnow()
        by_tenant: dict[uuid.UUID, set[uuid.UUID]] = {}
        for position in batch:
            assert position.article_id is not None
            by_tenant.setdefault(position.tenant_id, set()).add(position.article_id)
        labels = {
            tenant_id: article_labels(db, dealership_id=tenant_id, article_ids=ids)
            for tenant_id, ids in by_tenant.items()
        }
        restamp: list[uuid.UUID] = []
        for position in batch:
            assert position.article_id is not None
            found = labels[position.tenant_id].get(position.article_id)
            if found is None:
                report.unresolved.append(position.id)
                continue
            name = found.name[:ARTICLE_LABEL_LENGTH]
            if (found.number, name) == (position.article_number, position.article_label):
                restamp.append(position.id)
                continue
            report.changed.append((position.id, position.article_label, name))
            position.article_number, position.article_label = found.number, name
            position.article_label_refreshed_at = now
        db.flush()
        if restamp:
            db.execute(
                update(ServicePackagePosition)
                .where(ServicePackagePosition.id.in_(restamp))
                .values(article_label_refreshed_at=now, updated_at=ServicePackagePosition.updated_at)
                .execution_options(synchronize_session=False)
            )
            report.restamped += len(restamp)
        finish()


def oldest_package_label_age_seconds(db: Session) -> float | None:
    """Age of the stalest label in the catalogue — a labour category's or, since KAN-964 PR-6, an
    article's, or since KAN-1389 a planner list entry's that a package, kind of work or job needs — the worker's `dms.label.age_seconds{label="aftersales.package"}` (rule 10). None
    when no package position names either."""

    stamps = [
        db.scalar(select(func.min(column)).where(column.is_not(None)))
        for column in (
            ServicePackagePosition.labour_category_label_refreshed_at,
            ServicePackagePosition.article_label_refreshed_at,
        )
    ]
    present = [stamp if stamp.tzinfo is not None else stamp.replace(tzinfo=dt.UTC)
               for stamp in stamps if stamp is not None]
    # KAN-1389: the names of what work needs are refreshed with them.
    needs = oldest_need_label_stamp(db)
    if needs is not None:
        present.append(needs)
    if not present:
        return None
    stamp = min(present)
    return (utcnow() - stamp).total_seconds()


