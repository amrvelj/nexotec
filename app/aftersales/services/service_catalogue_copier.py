"""The service catalogue's part of «copy configuration from a sister Betrieb» (KAN-818 criterion 7,
KAN-863, KAN-964 PR-6), registered at the composition root through `aftersales.public`.

Split out of `service_packages.py` (the size ratchet); it writes through that module's own write
path (`create_package`, `change_package`), so a copied package passes every rule a typed one does.
It carries no «Schnellwahl» (KAN-1667): which packages stand as buttons is each Betrieb's own choice.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from decimal import Decimal

from sqlalchemy.orm import Session

from app.aftersales.models.service_order import LabourTimeUnit
from app.aftersales.models.service_package import PackagePositionKind, ServicePackage, ServicePackagePosition
from app.aftersales.services.catalogue_lock import lock_catalogue
from app.aftersales.services.service_packages import (
    PackageInput,
    PackagePositionInput,
    change_package,
    clean_name,
    clean_text,
    clean_translations,
    create_package,
    list_packages,
    needs_of_packages,
    positions_of,
    snapshot,
    unit_in_force_of,
)
from app.aftersales.services.work_needs import NeedSet, NeedsInput, resolve
from app.core import configuration_copy as seam
from app.core.configuration_copy import CopiedItem
from app.core.errors import UnprocessableEntityError
from app.core.text_fold import fold_name
from app.parts.public import active_articles_by_number, article_labels, articles_for_package, check_quantity
from app.planning.public import PlannerList, all_list_entries, list_entries_of
from app.platform.public import labour_categories_of_dealership, labour_time_unit


def _predicted(db: Session, mine: ServicePackage | None, data: PackageInput, per_hour: Decimal | None,
               needs: NeedSet) -> str:
    """What the commit's write does to a package the dry run cannot write
    (KAN-863). One whose category arrives cannot equal a package of the
    target's (that category's id does not exist yet), so a package of the same
    name is overwritten; one blocked only by the arriving unit is unchanged
    exactly when its content already equals what the commit writes — the
    comparison `change_package` makes, on the same snapshot. `per_hour`: the
    O19 the commit writes its labour positions with."""

    if mine is None:
        return seam.CREATED
    if any(item.kind is PackagePositionKind.LABOUR and item.labour_category_id is None for item in data.positions):
        return seam.OVERWRITTEN
    # The positions the commit would write, never added to the session.
    wanted = [
        ServicePackagePosition(
            kind=item.kind,
            text=clean_text(item.text),
            labour_category_id=item.labour_category_id,
            time_quantity=item.time,
            time_unit=item.time_unit,
            work_units_per_hour=per_hour if item.kind is PackagePositionKind.LABOUR else None,
            check_needed=bool(item.check_needed) if item.kind is PackagePositionKind.LABOUR else False,
            article_id=item.article_id,
            quantity=item.quantity,
        )
        for item in data.positions
    ]
    current_needs = needs_of_packages(db, [mine])[mine.id]
    after = {
        **snapshot(mine, wanted, needs),
        "name": clean_name(data.name),
        "nameTranslations": clean_translations(data.name_translations),
        "isActive": data.is_active,
    }
    before = snapshot(mine, positions_of(db, [mine.id])[mine.id], current_needs)
    return seam.UNCHANGED if after == before else seam.OVERWRITTEN


class _TargetLists:
    """KAN-1389 (ADR-517): a package's needs name the source's planner list entries; the target's
    entries of the same name (case ignored, `fold_name`) stand in for them."""

    def __init__(self, db: Session, *, source_dealership_id: uuid.UUID, target_dealership_id: uuid.UUID) -> None:
        self._db, self._source, self._target_id = db, source_dealership_id, target_dealership_id
        self._target = {
            kind: {fold_name(entry.name): entry.id for entry in all_list_entries(
                db, kind, dealership_id=target_dealership_id)}
            for kind in PlannerList
        }

    def _match(self, kind: PlannerList, entry_id: uuid.UUID, label: str) -> uuid.UUID | None:
        found = list_entries_of(self._db, kind, dealership_id=self._source, ids=[entry_id]).get(entry_id)
        return self._target[kind].get(fold_name(found.name if found is not None else label))

    def needs(self, needs: NeedSet) -> tuple[NeedsInput, NeedSet] | None:
        """The target's ids for each need and the needs as the target names them; None when the target
        lacks one (the package is skipped whole, `planner_need_missing`)."""

        technician = workplace = None
        if needs.technician_type is not None:
            technician = self._match(PlannerList.TECHNICIAN_TYPE, needs.technician_type.id, needs.technician_type.label)
            if technician is None:
                return None
        if needs.workplace_type is not None:
            workplace = self._match(PlannerList.WORKPLACE_TYPE, needs.workplace_type.id, needs.workplace_type.label)
            if workplace is None:
                return None
        qualifications = []
        for entry in needs.qualifications:
            matched = self._match(PlannerList.QUALIFICATION, entry.id, entry.label)
            if matched is None:
                return None
            qualifications.append(matched)
        data = NeedsInput(
            technician_type_id=technician, qualification_ids=tuple(qualifications), workplace_type_id=workplace,
            no_workplace_needed=needs.no_workplace_needed,
        )
        return data, self._resolved(data)

    def _resolved(self, data: NeedsInput) -> NeedSet:
        return resolve(self._db, dealership_id=self._target_id, data=data)


def _quantity_fits(quantity: Decimal, takes_decimals: bool) -> bool:
    """Parts' one rule for a quantity (section 3.1), asked before the write: a package the target
    cannot hold is skipped, never the whole copy refused."""

    try:
        check_quantity(quantity, takes_decimals=takes_decimals, field="quantity")
    except UnprocessableEntityError:
        return False
    return True


class ServiceCatalogueCopier:
    """The catalogue's part of KAN-220's copy (`app.core.configuration_copy`),
    registered at the composition root; platform runs it after its own
    subsets (KAN-863), and it commits — the dry run: rolls back — its own
    session.

    Every **active** package of the source (an inactive one is offered nowhere)
    is written into the target through this module's own write path — a
    package of the same name (case ignored) is overwritten, else created; a
    package the target holds that the source lacks is kept (absent = kept, as
    for texts). The copy is independent: nothing names the source.

    - A labour category is matched in the target by its name, case ignored,
      among the target's active categories (the categories are platform's,
      copied by its `labour_rate_categories` subset, KAN-832); a package one
      of whose categories the target lacks is skipped whole
      (`labour_category_missing`) — a package lands whole or not at all.
    - An article is the Betrieb's own (KAN-964 PR-6): it is found in the target
      by its number among the target's active articles; a package one of
      whose articles the target lacks is skipped whole (`article_missing`),
      and one whose quantity the target's unit does not take (a fraction
      where the unit takes whole numbers) is skipped whole too
      (`article_quantity_unfit`), never converted.
      The quantity is copied as it is; the target's unit rule is checked on
      the write, as for a package typed there.
    - A package's needs (KAN-1389, ADR-517) name the Betrieb's own planner lists: each entry is
      matched in the target by its name, case ignored; a package one of whose needs the target's
      lists lack is skipped whole (`planner_need_missing`).
    - A package's times keep their unit (ruling 183); a package whose unit or
      work units per hour differ from what the target has in force is skipped
      (`time_unit_differs`) rather than converted.
    - Platform's subsets of the same copy run first (KAN-863, ADR-241): in a
      commit their categories and O18/O19 are committed and found as any
      other. In a dry run they were rolled back, so a package blocked **only**
      by what arrives (`arriving`: a category name created, the O18/O19
      written) is predicted, not written: `created`, or for an active package
      of the same name `overwritten` — `unchanged` only when its positions
      already equal what the commit would write. Every other package runs the
      very same writes as the commit.
    - A package the target holds under the name and has set inactive is left
      as the manager left it (`package_inactive_here`): a copy never undoes a
      deactivation, as the contact-group copy never switches a group off.
    """

    subset: str = "service_catalogue"
    module: str | None = "aftersales"

    def copy(
        self,
        session_factory: Callable[[], Session],
        *,
        source_dealership_id: uuid.UUID,
        target_dealership_id: uuid.UUID,
        actor_id: uuid.UUID | None,
        dry_run: bool,
        arriving: seam.Arriving,
    ) -> list[CopiedItem]:
        """On a session of its own (rule 12): committed, or — the dry run —
        rolled back after the very same writes, so the preview is the commit
        (a package blocked only by what arrives is predicted, KAN-863)."""

        db = session_factory()
        try:
            # KAN-855, as KAN-834 for platform's copy: every write sits inside
            # one savepoint of the copier's own, and the dry run rolls back to
            # it. `change_package`'s own savepoint is then never the outermost
            # transaction, which a driver that opens its transaction only at
            # the first write (pysqlite) would commit on its RELEASE — the
            # preview would be written after all.
            outer = db.begin_nested()
            items = self._copy(
                db, source_dealership_id=source_dealership_id, target_dealership_id=target_dealership_id,
                actor_id=actor_id, arriving=arriving if dry_run else {},
            )
            if dry_run:
                outer.rollback()
                db.rollback()
            else:
                outer.commit()
                db.commit()
            return items
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def _copy(
        self,
        db: Session,
        *,
        source_dealership_id: uuid.UUID,
        target_dealership_id: uuid.UUID,
        actor_id: uuid.UUID | None,
        arriving: seam.Arriving,
    ) -> list[CopiedItem]:
        """`arriving` is empty in a commit: what platform's subsets brought is committed then."""

        lock_catalogue(db, target_dealership_id)
        packages = list_packages(db, dealership_id=source_dealership_id, active_only=True)
        positions = positions_of(db, [package.id for package in packages])
        source_names = {
            label.id: label.name for label in labour_categories_of_dealership(db, dealership_id=source_dealership_id)
        }
        target_categories = {
            label.name.lower(): label.id
            for label in labour_categories_of_dealership(db, dealership_id=target_dealership_id)
            if label.is_active
        }
        source_articles = article_labels(
            db, dealership_id=source_dealership_id,
            article_ids={row.article_id for rows in positions.values() for row in rows if row.article_id is not None},
        )
        target_articles = active_articles_by_number(
            db, dealership_id=target_dealership_id, numbers={label.number for label in source_articles.values()},
        )
        # The target's unit decides the quantity (section 3.1): read once, checked per position.
        target_units = articles_for_package(db, dealership_id=target_dealership_id,
                                            article_ids=set(target_articles.values()))
        unit, per_hour = unit_in_force_of(db, target_dealership_id)()
        # KAN-863: what this copy's platform subsets bring (a dry run only).
        arriving_categories = {
            str(name).lower() for name in arriving.get(seam.ARRIVING_LABOUR_RATE_CATEGORIES, {})
        } - set(target_categories)
        settings_arriving = arriving.get(seam.ARRIVING_SETTINGS, {})
        after_unit, after_per_hour = unit, per_hour
        if settings_arriving:
            after = labour_time_unit(db, dealership_id=target_dealership_id, location_id=None,
                                     pending=settings_arriving)
            after_unit = LabourTimeUnit(after.unit)
            after_per_hour = after.work_units_per_hour
        existing = {
            package.name.lower(): package for package in list_packages(db, dealership_id=target_dealership_id)
        }
        # KAN-1389: the packages' needs, matched by name in the target's planner lists.
        source_needs = needs_of_packages(db, packages)
        target_lists = _TargetLists(db, source_dealership_id=source_dealership_id,
                                    target_dealership_id=target_dealership_id)
        items: list[CopiedItem] = []
        for package in packages:
            rows = positions[package.id]
            skip = None
            # Blocked only by what arrives with this copy (a dry run): predicted.
            predicted = False
            inputs: list[PackagePositionInput] = []
            for row in rows:
                if row.kind is PackagePositionKind.TEXT:
                    inputs.append(PackagePositionInput(kind=row.kind, text=row.text))
                    continue
                if row.kind is PackagePositionKind.ARTICLE:
                    assert row.article_id is not None
                    label = source_articles.get(row.article_id)
                    target_article = target_articles.get(label.number) if label is not None else None
                    if target_article is None:
                        skip = "article_missing"
                        break
                    assert row.quantity is not None
                    if not _quantity_fits(row.quantity, target_units[target_article].unit_takes_decimals):
                        skip = "article_quantity_unfit"
                        break
                    inputs.append(PackagePositionInput(kind=row.kind, text=row.text, article_id=target_article,
                                                       quantity=row.quantity))
                    continue
                assert row.labour_category_id is not None
                name = source_names.get(row.labour_category_id, row.labour_category_label or "")
                target_category = target_categories.get(name.lower())
                if target_category is None and name.lower() in arriving_categories:
                    predicted = True
                elif target_category is None:
                    skip = "labour_category_missing"
                    break
                if row.time_unit is not after_unit or row.work_units_per_hour != after_per_hour:
                    skip = "time_unit_differs"
                    break
                if row.time_unit is not unit or row.work_units_per_hour != per_hour:
                    predicted = True
                inputs.append(
                    PackagePositionInput(
                        kind=row.kind,
                        text=row.text,
                        labour_category_id=target_category,
                        time=row.time_quantity,
                        time_unit=row.time_unit,
                        check_needed=row.check_needed,
                    )
                )
            matched = target_lists.needs(source_needs[package.id]) if skip is None else None
            if skip is None and matched is None:
                skip = "planner_need_missing"
            if skip is not None:
                items.append(CopiedItem(key=package.name, outcome=seam.SKIPPED, label=package.name, reason=skip))
                continue
            assert matched is not None
            needs_input, needs = matched
            data = PackageInput(
                name=package.name,
                name_translations=dict(package.name_translations) if package.name_translations else None,
                is_active=True,
                positions=inputs,
                needs=needs_input,
            )
            mine = existing.get(package.name.lower())
            if mine is not None and not mine.is_active:
                items.append(CopiedItem(key=package.name, outcome=seam.SKIPPED, label=package.name,
                                        reason="package_inactive_here"))
                continue
            if predicted:
                items.append(CopiedItem(key=package.name, outcome=_predicted(db, mine, data, after_per_hour, needs),
                                        label=package.name))
                continue
            if mine is None:
                create_package(db, dealership_id=target_dealership_id, actor_id=actor_id, data=data, commit=False)
                items.append(CopiedItem(key=package.name, outcome=seam.CREATED, label=package.name))
                continue
            before = mine.version
            changed, _ = change_package(
                db,
                dealership_id=target_dealership_id,
                package_id=mine.id,
                expected_version=None,
                actor_id=actor_id,
                data=data,
                commit=False,
            )
            outcome = seam.OVERWRITTEN if changed.version != before else seam.UNCHANGED
            items.append(CopiedItem(key=package.name, outcome=outcome, label=package.name))
        return items
