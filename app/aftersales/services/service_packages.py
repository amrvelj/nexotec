"""The service catalogue (KAN-818, AS1-15; build slice 1, section 3.10;
rulings 174, 176, 182, 183; checks 44, 45, 46).

Table 3.10:

| What happens | Result | Refused when |
| --- | --- | --- |
| New package: a name, labour positions with a fixed time and a labour category, text positions, «check needed» per labour position | Active | The name is empty; a labour position has no time |
| A package is put onto a job | Its positions are copied into the job (`copy_package_onto_job`) | The order is frozen; the job is stopped (KAN-811, as for a typed position) |
| A package is put onto the order (KAN-1667) | A job of its own with the package's name and its positions, in one write (`add_package_job`) | As the two writes it joins refuse: a new job, a package put onto a job |
| A package is changed or set inactive | New jobs get the new content; an inactive package is not offered and leaves the «Schnellwahl» (`package_quick_choice.py`). No order that exists changes | – |
| A package gets its name in another language | Read in that language; without a translation, as typed (ruling 176) | – |

**The package is the aggregate:** it carries the `version`, and a change
replaces its name, translations, state and positions in one write with
If-Match. A position sent with its `id` and the same time keeps the unit and
the work units per hour it was typed with (ruling 183, as check 48 rules for
a workshop position); a new or changed time is read in the unit in force for
the Betrieb now (`platform.public.labour_time_unit`, the Betrieb's own
value), and a client that typed it in another unit is refused rather than
relabelled (409 `service_package_time_unit_changed`).

**Names are unique per Betrieb, ignoring case**, as every named list of a
Betrieb is (labour categories, the planner lists), so «copy from a sister
Betrieb» can match a package by its name. The check runs under the
Betrieb's catalogue lock (a transaction advisory lock).

**Copied, never linked** (section 10; check 45): a copied workshop position
names no package; changing a package, or setting it inactive, touches no
order. An inactive package is not offered and cannot be copied (409
`service_package_inactive`). A package is never deleted.

**Pricing on the job** (check 44): a labour position becomes labour by
time with the package's time, in the unit it was typed in, and its rate is
the one «which applies here» — `positions.propose_rate`: an agreement with
the invoice recipient first, else the category rate at the order's location
on the order's day (check 11), keeping its source. No rate for one of the
package's categories refuses the whole copy (409
`service_package_labour_rate_missing`, the category named): a package lands
whole or not at all.

**An article in a package** (KAN-964 PR-6; slice 2, section 3.10; check
151): the article and a quantity in its unit — Parts' article by rule 2's
three-column pattern (`parts.public.articles_for_package`), its number and
name refreshed nightly with the categories. The quantity follows Parts' one
rule for a quantity (`parts.public.check_quantity`). An article that is not
the Betrieb's is refused (`service_package_article_unknown`); an inactive one
cannot be added (`service_package_article_inactive`), though a package that
already holds it keeps it. Put onto a job, the position is priced like a
typed one: the price Parts proposes at the order's location that day, with its
source, and its cost (`positions` builds the line — one rule for an article
line). An article inactive by then, without a price there, or whose unit no
longer takes the quantity refuses the whole copy (409
`service_package_article_inactive`, `…_price_missing`, `…_quantity_unfit`).
It is held only when the job is accepted — the hold comes with AS2-04
(KAN-965). From a sister Betrieb, an article is found in the target by its
number (an article is the Betrieb's own); a package one of whose articles the
target lacks is skipped whole (`article_missing`), as is one whose quantity
the target's unit does not take (`article_quantity_unfit`) —
`service_catalogue_copier.py`. An article position typed without a text
keeps it empty: the job takes the article's name of that day, as a typed
line does.

The caller (the API) checks the role, the Betrieb and the module. Every
write is audited; writes commit here.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.aftersales.models.service_order import (
    TIME_TYPE,
    WORK_UNITS_PER_HOUR_TYPE,
    ArticlePriceSource,
    BillingCategory,
    LabourTimeUnit,
    PositionKind,
    ServiceOrder,
    ServiceOrderJob,
    ServiceOrderPosition,
)
from app.aftersales.models.service_package import (
    ARTICLE_LABEL_LENGTH,
    CATEGORY_LABEL_LENGTH,
    PACKAGE_NAME_LENGTH,
    POSITION_TEXT_LENGTH,
    PackagePositionKind,
    ServicePackage,
    ServicePackagePosition,
)
from app.aftersales.models.work_needs import ServicePackageQualification
from app.aftersales.services import additions, answers, job_needs, package_quick_choice, work_needs, workshop_status
from app.aftersales.services import positions as order_positions
from app.aftersales.services.catalogue_lock import lock_catalogue
from app.aftersales.services.positions import _snapshot as position_snapshot
from app.aftersales.services.positions import propose_rate
from app.aftersales.services.service_order import ENTITY_TYPE as ORDER_ENTITY_TYPE
from app.aftersales.services.service_order import record_order_change, refuse_frozen
from app.aftersales.services.work_needs import NeedSet, NeedsInput
from app.core.audit import record_audit_event
from app.core.base import utcnow
from app.core.concurrency import check_version
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.core.i18n import SwissLanguage
from app.core.text_collation import TextSortKey
from app.parts.public import (
    ArticleForLine,
    ArticleForPackage,
    article_for_line,
    articles_for_package,
    check_quantity,
)
from app.platform.public import (
    get_dealership_or_404,
    labour_category_labels,
    labour_time_unit,
)

ENTITY_TYPE = "service_package"
_TIME_PLACES = 2
_LANGUAGES = frozenset(language.value for language in SwissLanguage)


# --- input ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PackagePositionInput:
    kind: PackagePositionKind
    text: str
    id: uuid.UUID | None = None
    labour_category_id: uuid.UUID | None = None
    time: Decimal | None = None
    # The unit the client typed the time in; absent = the unit in force.
    time_unit: LabourTimeUnit | None = None
    check_needed: bool = False
    # KAN-964 PR-6: an article position's article and its quantity in the article's unit.
    article_id: uuid.UUID | None = None
    quantity: Decimal | None = None


@dataclass(frozen=True)
class PackageInput:
    name: str
    name_translations: dict[str, str] | None = None
    is_active: bool = True
    positions: list[PackagePositionInput] = field(default_factory=list)
    # KAN-1389 (slice 6, 3.1): what the package's work needs; None keeps what it has.
    needs: NeedsInput | None = None


# --- the reads --------------------------------------------------------------------------------


def list_packages(db: Session, *, dealership_id: uuid.UUID, active_only: bool = False) -> list[ServicePackage]:
    stmt = select(ServicePackage).where(ServicePackage.tenant_id == dealership_id)
    if active_only:
        stmt = stmt.where(ServicePackage.is_active.is_(True))
    return list(db.scalars(stmt.order_by(TextSortKey(ServicePackage.name), ServicePackage.id)))


def positions_of(db: Session, package_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[ServicePackagePosition]]:
    out: dict[uuid.UUID, list[ServicePackagePosition]] = {package_id: [] for package_id in package_ids}
    if not package_ids:
        return out
    rows = db.scalars(
        select(ServicePackagePosition)
        .where(ServicePackagePosition.package_id.in_(package_ids))
        .order_by(ServicePackagePosition.package_id, ServicePackagePosition.sort_index)
    )
    for row in rows:
        out[row.package_id].append(row)
    return out


def get_package_or_404(
    db: Session, *, dealership_id: uuid.UUID, package_id: uuid.UUID, lock: bool = False
) -> ServicePackage:
    stmt = select(ServicePackage).where(ServicePackage.id == package_id, ServicePackage.tenant_id == dealership_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    package = db.scalar(stmt)
    if package is None:
        raise NotFoundError(f"Service package {package_id} was not found.")
    return package


# --- validation -------------------------------------------------------------------------------


def clean_text(value: str) -> str:
    return " ".join((value or "").split())


def _refuse(reason: str, message: str, **details: Any) -> UnprocessableEntityError:
    return UnprocessableEntityError(message, details={"reason": reason, **details})


def clean_name(name: str) -> str:
    cleaned = clean_text(name)
    if not cleaned:
        raise _refuse("service_package_name_required", "A service package needs a name.")
    if len(cleaned) > PACKAGE_NAME_LENGTH:
        raise _refuse(
            "service_package_name_too_long", f"A service package's name has at most {PACKAGE_NAME_LENGTH} characters."
        )
    return cleaned


def clean_translations(translations: dict[str, str] | None) -> dict[str, str] | None:
    """Only the languages given (ruling 176); an empty one is dropped."""

    if not translations:
        return None
    cleaned: dict[str, str] = {}
    for language, value in sorted(translations.items()):
        code = str(getattr(language, "value", language))
        if code not in _LANGUAGES:
            raise _refuse("service_package_name_language", f"{code!r} is no language of Nexotec.")
        name = clean_text(value)
        if len(name) > PACKAGE_NAME_LENGTH:
            raise _refuse(
                "service_package_name_too_long",
                f"A service package's name has at most {PACKAGE_NAME_LENGTH} characters.",
            )
        if name:
            cleaned[code] = name
    return cleaned or None


def _places(value: Decimal) -> int:
    exponent = value.as_tuple().exponent
    return -exponent if isinstance(exponent, int) and exponent < 0 else 0


def _check_position(index: int, data: PackagePositionInput) -> str:
    """The shape of one position (table 3.10); returns its cleaned text — for an article, empty
    means the article's name on the day the package is put onto a job, so it is kept empty."""

    position_text = clean_text(data.text)
    if data.kind is PackagePositionKind.ARTICLE:
        if len(position_text) > POSITION_TEXT_LENGTH:
            raise _refuse(
                "service_package_position_text_too_long",
                f"A package position's text has at most {POSITION_TEXT_LENGTH} characters.",
                position=index,
            )
        if data.labour_category_id is not None or data.time is not None or data.check_needed:
            raise _refuse(
                "service_package_position_incomplete",
                "An article position carries no labour category, time or «check needed».",
                field="kind",
                position=index,
            )
        if data.article_id is None:
            raise _refuse("service_package_article_required", "An article position names its article.",
                          position=index)
        if data.quantity is None:
            raise _refuse("service_package_article_quantity_required", "An article position needs its quantity.",
                          position=index)
        return position_text
    if data.article_id is not None or data.quantity is not None:
        raise _refuse(
            "service_package_position_incomplete",
            "Only an article position names an article and a quantity.",
            field="kind",
            position=index,
        )
    if not position_text:
        raise _refuse("service_package_position_text_required", "A package position needs its text.", position=index)
    if len(position_text) > POSITION_TEXT_LENGTH:
        raise _refuse(
            "service_package_position_text_too_long",
            f"A package position's text has at most {POSITION_TEXT_LENGTH} characters.",
            position=index,
        )
    if data.kind is PackagePositionKind.TEXT:
        if data.labour_category_id is not None or data.time is not None or data.check_needed:
            raise _refuse(
                "service_package_position_incomplete",
                "A text position carries no labour category, time or «check needed».",
                field="kind",
                position=index,
            )
        return position_text
    if data.time is None:
        raise _refuse("service_package_labour_time_required", "A labour position needs its time.", position=index)
    if data.time <= 0:
        raise _refuse("service_package_labour_time_not_positive", "A labour time is above zero.", position=index)
    if _places(data.time) > _TIME_PLACES:
        raise _refuse(
            "service_package_labour_time_too_many_decimals",
            f"A labour time has at most {_TIME_PLACES} decimals.",
            position=index,
        )
    if data.labour_category_id is None:
        raise _refuse(
            "service_package_labour_category_required", "A labour position names its labour category.", position=index
        )
    return position_text


def _category_labels(db: Session, dealership_id: uuid.UUID, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    labels = labour_category_labels(db, dealership_id=dealership_id, category_ids=sorted(ids))
    unknown = sorted(str(category_id) for category_id in ids if category_id not in labels)
    if unknown:
        raise _refuse(
            "service_package_labour_category_unknown",
            "This labour category is not one of this business's.",
            labourCategoryIds=unknown,
        )
    return {category_id: label.name[:CATEGORY_LABEL_LENGTH] for category_id, label in labels.items()}


def _articles(
    db: Session, dealership_id: uuid.UUID, data: list[PackagePositionInput], *, held: set[uuid.UUID]
) -> dict[uuid.UUID, ArticleForPackage]:
    """The package's articles, read once from Parts. One that is not the Betrieb's is refused; an
    inactive one only where the package does not hold it already (`held`). Each quantity follows
    Parts' one rule for its unit (section 3.1)."""

    wanted = {item.article_id for item in data if item.article_id is not None}
    found = articles_for_package(db, dealership_id=dealership_id, article_ids=wanted)
    unknown = sorted(str(article_id) for article_id in wanted if article_id not in found)
    if unknown:
        raise _refuse(
            "service_package_article_unknown", "This article is not one of this business's.", articleIds=unknown,
        )
    for index, item in enumerate(data, start=1):
        if item.article_id is None or item.quantity is None:
            continue
        article = found[item.article_id]
        if not article.is_active and item.article_id not in held:
            raise _refuse(
                "service_package_article_inactive",
                f"The article «{article.name}» is no longer active, so it is not put into a package.",
                position=index,
            )
        check_quantity(item.quantity, takes_decimals=article.unit_takes_decimals, field="quantity")
    return found


def _name_taken(db: Session, dealership_id: uuid.UUID, name: str, *, other_than: uuid.UUID | None) -> bool:
    stmt = select(ServicePackage.id).where(
        ServicePackage.tenant_id == dealership_id, func.lower(ServicePackage.name) == name.lower()
    )
    if other_than is not None:
        stmt = stmt.where(ServicePackage.id != other_than)
    return db.scalar(stmt.limit(1)) is not None


# --- snapshots --------------------------------------------------------------------------------


def _at_scale(value: Decimal | None, scale: int | None) -> str | None:
    """A decimal as its column stores it (KAN-871): O19 «10» from the settings store and
    a stored «10.00» are one number, so the snapshot — what «nothing changed» compares
    and the history records — writes both at the column's scale."""

    if value is None:
        return None
    return str(value.quantize(Decimal(1).scaleb(-(scale or 0))))


def _position_snapshot(position: ServicePackagePosition) -> dict[str, Any]:
    return {
        "kind": position.kind.value,
        "text": position.text,
        "labourCategoryId": str(position.labour_category_id) if position.labour_category_id else None,
        "time": _at_scale(position.time_quantity, TIME_TYPE.scale),
        "timeUnit": position.time_unit.value if position.time_unit else None,
        "workUnitsPerHour": _at_scale(position.work_units_per_hour, WORK_UNITS_PER_HOUR_TYPE.scale),
        "checkNeeded": position.check_needed,
        "articleId": str(position.article_id) if position.article_id else None,
        "quantity": _at_scale(position.quantity, 3),
    }


def snapshot(package: ServicePackage, positions: list[ServicePackagePosition], needs: NeedSet) -> dict[str, Any]:
    return {
        "name": package.name,
        "nameTranslations": package.name_translations,
        "isActive": package.is_active,
        "positions": [_position_snapshot(position) for position in positions],
        # KAN-1389: its needs (`technicianTypeId`, `qualificationIds`, `workplaceTypeId`, `noWorkplaceNeeded`).
        **work_needs.snapshot(needs),
    }


def needs_of_packages(db: Session, packages: list[ServicePackage]) -> dict[uuid.UUID, NeedSet]:
    """KAN-1389: each package's needs."""

    rows = work_needs.qualification_rows(
        db, ServicePackageQualification, ServicePackageQualification.package_id, [package.id for package in packages]
    )
    return {package.id: work_needs.stored(package, rows[package.id]) for package in packages}


def _write_needs(db: Session, package: ServicePackage, needs: NeedSet, actor_id: uuid.UUID | None) -> None:
    work_needs.write(
        db, owner=package, tenant_id=package.tenant_id, needs=needs, model=ServicePackageQualification,
        owner_column=ServicePackageQualification.package_id, actor_id=actor_id, now=utcnow(),
    )


# --- writes -----------------------------------------------------------------------------------


def _write_positions(
    db: Session,
    *,
    package: ServicePackage,
    old: list[ServicePackagePosition],
    data: list[PackagePositionInput],
    actor_id: uuid.UUID | None,
    unit_in_force: Callable[[], tuple[LabourTimeUnit, Decimal | None]],
    labels: dict[uuid.UUID, str],
    articles: dict[uuid.UUID, ArticleForPackage],
) -> list[ServicePackagePosition]:
    """Replaces the package's positions. A labour position sent with its `id` and
    the time it holds keeps the unit it was typed in (ruling 183)."""

    kept = {position.id: position for position in old}
    for position in old:
        db.delete(position)
    db.flush()
    now = utcnow()
    written: list[ServicePackagePosition] = []
    for index, item in enumerate(data, start=1):
        # An article's empty text stays empty: the job takes the article's name of that day.
        position_text = _check_position(index, item)
        position = ServicePackagePosition(
            tenant_id=package.tenant_id,
            package_id=package.id,
            sort_index=index,
            kind=item.kind,
            text=position_text,
            check_needed=bool(item.check_needed) if item.kind is PackagePositionKind.LABOUR else False,
            created_by=actor_id,
            updated_by=actor_id,
        )
        if item.kind is PackagePositionKind.LABOUR:
            assert item.labour_category_id is not None and item.time is not None
            position.labour_category_id = item.labour_category_id
            position.labour_category_label = labels[item.labour_category_id]
            position.labour_category_label_refreshed_at = now
            previous = kept.get(item.id) if item.id is not None else None
            same_time = (
                previous is not None
                and previous.kind is PackagePositionKind.LABOUR
                and previous.time_quantity == item.time
                and (item.time_unit is None or item.time_unit is previous.time_unit)
            )
            if previous is not None and same_time:
                position.time_unit = previous.time_unit
                position.work_units_per_hour = previous.work_units_per_hour
            else:
                unit, per_hour = unit_in_force()
                if item.time_unit is not None and item.time_unit is not unit:
                    raise ConflictError(
                        f"Labour time is entered in {unit.value.replace('_', ' ')} here now — "
                        "check the time and enter it again.",
                        details={"reason": "service_package_time_unit_changed", "timeUnit": unit.value,
                                 "position": index},
                    )
                position.time_unit, position.work_units_per_hour = unit, per_hour
            position.time_quantity = item.time
        if item.kind is PackagePositionKind.ARTICLE:
            assert item.article_id is not None and item.quantity is not None
            article = articles[item.article_id]
            position.article_id = article.article_id
            position.article_number = article.number
            position.article_label = article.name[:ARTICLE_LABEL_LENGTH]
            position.article_label_refreshed_at = now
            position.quantity = item.quantity
        db.add(position)
        written.append(position)
    db.flush()
    return written


def unit_in_force_of(db: Session, dealership_id: uuid.UUID) -> Callable[[], tuple[LabourTimeUnit, Decimal | None]]:
    """O18/O19 of the Betrieb itself (a package is Betrieb-wide), read once when first needed."""

    cache: list[tuple[LabourTimeUnit, Decimal | None]] = []

    def read() -> tuple[LabourTimeUnit, Decimal | None]:
        if not cache:
            unit = labour_time_unit(db, dealership_id=dealership_id, location_id=None)
            if unit.unit == LabourTimeUnit.WORK_UNITS.value:
                cache.append((LabourTimeUnit.WORK_UNITS, unit.work_units_per_hour))
            else:
                cache.append((LabourTimeUnit.HOURS, None))
        return cache[0]

    return read


@dataclass(frozen=True)
class _Prepared:
    name: str
    translations: dict[str, str] | None
    labels: dict[uuid.UUID, str]
    articles: dict[uuid.UUID, ArticleForPackage]
    needs: NeedSet | None


def _prepare(db: Session, dealership_id: uuid.UUID, data: PackageInput, *,
             held: set[uuid.UUID] | None = None) -> _Prepared:
    """`held`: the articles the package holds now (a change keeps an article set inactive since)."""

    name = clean_name(data.name)
    translations = clean_translations(data.name_translations)
    for index, item in enumerate(data.positions, start=1):
        _check_position(index, item)
    category_ids = {item.labour_category_id for item in data.positions if item.labour_category_id is not None}
    return _Prepared(
        name=name,
        translations=translations,
        labels=_category_labels(db, dealership_id, category_ids),
        articles=_articles(db, dealership_id, data.positions, held=held or set()),
        needs=work_needs.resolve(db, dealership_id=dealership_id, data=data.needs) if data.needs is not None else None,
    )


def create_package(
    db: Session, *, dealership_id: uuid.UUID, actor_id: uuid.UUID | None, data: PackageInput, commit: bool = True
) -> tuple[ServicePackage, list[ServicePackagePosition]]:
    prepared = _prepare(db, dealership_id, data)
    name, translations = prepared.name, prepared.translations
    lock_catalogue(db, dealership_id)
    if _name_taken(db, dealership_id, name, other_than=None):
        raise ConflictError(
            "The service catalogue already has a package of this name.",
            details={"reason": "service_package_name_taken"},
        )
    package = ServicePackage(
        tenant_id=dealership_id,
        name=name,
        name_translations=translations,
        is_active=data.is_active,
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(package)
    db.flush()
    positions = _write_positions(
        db, package=package, old=[], data=data.positions, actor_id=actor_id,
        unit_in_force=unit_in_force_of(db, dealership_id), labels=prepared.labels, articles=prepared.articles,
    )
    needs = prepared.needs or work_needs.NO_NEEDS
    _write_needs(db, package, needs, actor_id)
    record_audit_event(
        db, entity_type=ENTITY_TYPE, entity_id=package.id, tenant_id=dealership_id, action="create",
        actor_id=actor_id, after=snapshot(package, positions, needs),
    )
    if commit:
        db.commit()
    return package, positions


def change_package(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    package_id: uuid.UUID,
    expected_version: int | None,
    actor_id: uuid.UUID | None,
    data: PackageInput,
    commit: bool = True,
) -> tuple[ServicePackage, list[ServicePackagePosition]]:
    """Replaces the package's content (the aggregate, If-Match). A write that
    changes nothing writes nothing: no version, no audit row. Its input is
    checked under the catalogue lock and the package's row lock (KAN-964
    PR-6): it needs the articles the package holds now, which keep an
    article set inactive since; the Platform and Parts reads run under them. `expected_version`
    None is the configuration copy's own write, which holds the row lock."""

    lock_catalogue(db, dealership_id)
    package = get_package_or_404(db, dealership_id=dealership_id, package_id=package_id, lock=True)
    old = positions_of(db, [package.id])[package.id]
    prepared = _prepare(db, dealership_id, data,
                        held={position.article_id for position in old if position.article_id is not None})
    name, translations = prepared.name, prepared.translations
    if expected_version is not None:
        check_version(package.version, expected_version, entity_name="Service package")
    if _name_taken(db, dealership_id, name, other_than=package.id):
        raise ConflictError(
            "The service catalogue already has a package of this name.",
            details={"reason": "service_package_name_taken"},
        )
    current_needs = needs_of_packages(db, [package])[package.id]
    before = snapshot(package, old, current_needs)
    nested = db.begin_nested()
    package.name, package.name_translations, package.is_active = name, translations, data.is_active
    positions = _write_positions(
        db, package=package, old=old, data=data.positions, actor_id=actor_id,
        unit_in_force=unit_in_force_of(db, dealership_id), labels=prepared.labels, articles=prepared.articles,
    )
    needs = prepared.needs if prepared.needs is not None else current_needs
    if needs != current_needs:
        _write_needs(db, package, needs, actor_id)
    after = snapshot(package, positions, needs)
    if after == before:
        nested.rollback()
        db.expire_all()
        package = get_package_or_404(db, dealership_id=dealership_id, package_id=package_id)
        if commit:
            db.commit()
        return package, positions_of(db, [package.id])[package.id]
    nested.commit()
    package.version += 1
    package.updated_by = actor_id
    package.updated_at = utcnow()
    action = "update"
    if before["isActive"] != after["isActive"] and {**before, "isActive": None} == {**after, "isActive": None}:
        action = "activate" if data.is_active else "deactivate"
    record_audit_event(
        db, entity_type=ENTITY_TYPE, entity_id=package.id, tenant_id=dealership_id, action=action,
        actor_id=actor_id, before=before, after=after,
    )
    if before["isActive"] and not data.is_active:
        # KAN-1667: an inactive package is not offered, so it leaves the «Schnellwahl» with this write.
        package_quick_choice.drop_package(
            db, dealership_id=dealership_id, package_id=package.id, actor_id=actor_id
        )
    if commit:
        db.commit()
    return package, positions


# --- «from the catalogue» on a job (check 44), and as a job of its own (KAN-1667) ---------------


def _lines_of_package(
    db: Session, *, order: ServiceOrder, package_id: uuid.UUID, actor_id: uuid.UUID
) -> tuple[ServicePackage, list[ServiceOrderPosition]]:
    """The one body of both writes below: an active package's positions as lines of the order, priced
    as of now and not yet on a job. Every refusal of the package is here; nothing is written."""

    package = get_package_or_404(db, dealership_id=order.tenant_id, package_id=package_id)
    if not package.is_active:
        raise ConflictError(
            f"The service package «{package.name}» is inactive and is no longer offered.",
            details={"reason": "service_package_inactive"},
        )
    items = positions_of(db, [package.id])[package.id]
    categories = {item.labour_category_id for item in items if item.labour_category_id is not None}
    labels = labour_category_labels(db, dealership_id=order.tenant_id, category_ids=sorted(categories))
    vat_rate = get_dealership_or_404(db, order.tenant_id).vat_rate
    priced = categories or any(item.kind is PackagePositionKind.ARTICLE for item in items)
    if priced and vat_rate is None:
        raise ConflictError(
            "No VAT rate is set for this business yet, so no price can be entered.",
            details={"reason": "service_order_vat_rate_not_set"},
        )
    proposals = {}
    for category_id in sorted(categories):
        label = labels.get(category_id)
        if label is None:
            raise ConflictError(
                "A labour category of this package no longer exists here.",
                details={"reason": "service_order_labour_category_unknown"},
            )
        proposal = propose_rate(db, order=order, category_id=category_id)
        if not proposal.found or proposal.amount is None:
            raise ConflictError(
                f"No labour rate applies to the category «{label.name}» at this location on the order's day, "
                "so the package cannot be put onto the job.",
                details={"reason": "service_package_labour_rate_missing", "labourCategoryId": str(category_id)},
            )
        proposals[category_id] = proposal
    articles = _articles_for_job(db, order=order, items=items)

    now = utcnow()
    copied: list[ServiceOrderPosition] = []
    for item in items:
        position = ServiceOrderPosition(
            tenant_id=order.tenant_id,
            service_order_id=order.id,
            kind=_JOB_KIND[item.kind],
            # An article's empty text is its name of that day (as a typed line takes it).
            text=item.text or (articles[item.article_id].name[:POSITION_TEXT_LENGTH]
                               if item.article_id is not None else item.text),
            check_needed=item.check_needed,
            created_by=actor_id,
            updated_by=actor_id,
        )
        if item.kind is PackagePositionKind.LABOUR:
            assert item.labour_category_id is not None
            proposal = proposals[item.labour_category_id]
            position.labour_category_id = item.labour_category_id
            position.labour_category_label = labels[item.labour_category_id].name[:CATEGORY_LABEL_LENGTH]
            position.labour_category_label_refreshed_at = now
            # The time as the package holds it, in the unit it was typed in (ruling 183):
            # the amount is hours × the hourly rate, whatever the unit.
            position.time_quantity = item.time_quantity
            position.time_unit = item.time_unit
            position.work_units_per_hour = item.work_units_per_hour
            position.unit_price, position.price_entered = proposal.amount, proposal.entered
            position.rate_source, position.labour_rate_id = proposal.source, proposal.rate_id
            position.rate_valid_from = proposal.valid_from
            position.vat_rate = vat_rate
            position.priced_at, position.priced_by = now, actor_id
        elif item.kind is PackagePositionKind.ARTICLE:
            # Priced like a typed article line (check 151): the price Parts proposes at the order's
            # location now, with its source; the cost and «in the house» as the article has them.
            assert item.article_id is not None and item.quantity is not None
            article = articles[item.article_id]
            order_positions.apply_article(position, article)
            position.quantity = item.quantity
            assert article.proposed_price is not None and article.price_source is not None
            position.unit_price, position.price_entered = article.proposed_price, article.price_entered
            position.price_source = ArticlePriceSource(article.price_source)
            position.vat_rate = vat_rate
            position.priced_at, position.priced_by = now, actor_id
        copied.append(position)
    return package, copied


def _put_lines(
    db: Session, *, order: ServiceOrder, job: ServiceOrderJob, lines: list[ServiceOrderPosition]
) -> None:
    """Onto the job, after its own positions."""

    last = db.scalar(select(func.max(ServiceOrderPosition.sort_index)).where(ServiceOrderPosition.job_id == job.id))
    for offset, position in enumerate(lines, start=1):
        position.job_id, position.sort_index = job.id, (last or 0) + offset
    db.add_all(lines)
    db.flush()


def _line_added(package: ServicePackage, position: ServiceOrderPosition) -> dict[str, Any]:
    """The history says which package the position came from; the position does not (check 45)."""

    return {**position_snapshot(position), "servicePackageName": package.name}


def _record_line(
    db: Session, *, order: ServiceOrder, package: ServicePackage, position: ServiceOrderPosition, actor_id: uuid.UUID
) -> None:
    """A position's own history row, beside the one change that moved the order's version."""

    record_audit_event(
        db, entity_type=ORDER_ENTITY_TYPE, entity_id=order.id, tenant_id=order.tenant_id,
        action="service_order_position_added", actor_id=actor_id, after=_line_added(package, position),
    )


def copy_package_onto_job(
    db: Session,
    *,
    order: ServiceOrder,
    job: ServiceOrderJob,
    package_id: uuid.UUID,
    actor_id: uuid.UUID,
    confirmed: bool = False,
) -> list[ServiceOrderPosition]:
    """Copies an active package's positions into the job, after its own
    (section 3.10). From then on they are positions like typed ones: nothing
    names the package (check 45). Refused on a stopped job; an accepted job
    takes it as an asked addition, onto its «Ergänzung» (KAN-1005 PR-6, check 136). Commits."""

    refuse_frozen(order)
    answers.refuse_stopped(job)
    answers.refuse_unconfirmed_change_while_clocked(db, order=order, job=job, confirmed=confirmed)
    package, copied = _lines_of_package(db, order=order, package_id=package_id, actor_id=actor_id)
    # KAN-1005 PR-6 (check 136): priced lines copied onto a job accepted with a price are an asked
    # addition (the one function, `additions.additions_of`) — the package lands whole on the
    # job's «Ergänzung», which alone waits for the answer.
    target = additions.target_job(db, order=order, job=job, new_lines=copied, actor_id=actor_id)
    _put_lines(db, order=order, job=target, lines=copied)
    # KAN-1389 (check 601): the job the lines landed on takes the package's needs as a copy.
    job_needs.take_package_needs(db, order=order, job=target, package=package, actor_id=actor_id)
    # One request, one change of the order: its version moves once; each position gets its row.
    for index, position in enumerate(copied):
        if index == 0:
            record_order_change(db, order, action="service_order_position_added", actor_id=actor_id,
                                after=_line_added(package, position))
        else:
            _record_line(db, order=order, package=package, position=position, actor_id=actor_id)
    db.commit()
    return copied


def add_package_job(
    db: Session, *, order: ServiceOrder, package_id: uuid.UUID, actor_id: uuid.UUID
) -> ServiceOrderJob:
    """KAN-1667: a package put onto the order as a job of its own — its name as typed, billed to the
    customer, its answer still open — with the package's positions in it, in one transaction: both
    or neither. No rule of its own: the job is `positions.stage_job`'s, the lines are those a
    package put onto a job brings, and either's refusal refuses the write before anything is
    written. The order's version moves once. Commits."""

    refuse_frozen(order)
    package, lines = _lines_of_package(db, order=order, package_id=package_id, actor_id=actor_id)
    job = order_positions.stage_job(
        db, order=order, actor_id=actor_id, name=package.name, billing_category=BillingCategory.CUSTOMER,
        refresh=False,
    )
    _put_lines(db, order=order, job=job, lines=lines)
    for position in lines:
        _record_line(db, order=order, package=package, position=position, actor_id=actor_id)
    # KAN-1389 (check 601): the job takes the package's needs as a copy.
    job_needs.take_package_needs(db, order=order, job=job, package=package, actor_id=actor_id)
    workshop_status.refresh(db, order)
    db.commit()
    return job


_JOB_KIND = {
    PackagePositionKind.TEXT: PositionKind.TEXT,
    PackagePositionKind.LABOUR: PositionKind.LABOUR_TIME,
    PackagePositionKind.ARTICLE: PositionKind.ARTICLE,
}


def _articles_for_job(
    db: Session, *, order: ServiceOrder, items: list[ServicePackagePosition]
) -> dict[uuid.UUID, ArticleForLine]:
    """Each article of the package as a line takes it at the order's location now (check 151). A
    package lands whole or not at all: an article no longer the Betrieb's or inactive, one without
    a price there, or one whose unit no longer takes the package's quantity refuses the copy."""

    found: dict[uuid.UUID, ArticleForLine] = {}
    for item in items:
        if item.kind is not PackagePositionKind.ARTICLE:
            continue
        assert item.article_id is not None and item.quantity is not None
        named = item.article_label or item.article_number or ""
        article = article_for_line(
            db, dealership_id=order.tenant_id, article_id=item.article_id, location_id=order.location_id
        )
        if article is None or not article.is_active:
            raise ConflictError(
                f"The article «{named}» of this package is no longer active, so the package cannot be put "
                "onto the job.",
                details={"reason": "service_package_article_inactive", "articleId": str(item.article_id)},
            )
        if article.proposed_price is None or article.price_entered is None or article.price_source is None:
            raise ConflictError(
                f"No price is kept for the article «{article.name}» at this location, so the package cannot be "
                "put onto the job.",
                details={"reason": "service_package_article_price_missing", "articleId": str(item.article_id)},
            )
        try:
            check_quantity(item.quantity, takes_decimals=article.unit_takes_decimals, field="quantity")
        except UnprocessableEntityError:
            raise ConflictError(
                f"The unit of the article «{article.name}» no longer takes the package's quantity "
                f"{item.quantity.normalize():f} — correct the package.",
                details={"reason": "service_package_article_quantity_unfit", "articleId": str(item.article_id)},
            ) from None
        found[item.article_id] = article
    return found
