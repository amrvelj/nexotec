"""«Änderungen durch Nexotec» (KAN-914, D-A-54): what Nexotec staff entered or changed in one Betrieb, for
its Betriebs-Admin. The columns and the read behind them: `staff_change_grid.py`."""

import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.list_query import ListQuery, run_list_query
from app.core.schemas import to_camel
from app.platform.administration.schemas.staff_change import StaffChangeField, StaffChangeRead
from app.platform.administration.services.staff_change_grid import StaffChange, staff_change_scope
from app.platform.documents.models.standard_text import StandardText
from app.platform.identity.models.user import User
from app.platform.organisation.models.dealership import Location
from app.platform.organisation.models.dealership_bank_account import DealershipBankAccount
from app.platform.organisation.models.labour_rate import LabourRateCategory
from app.platform.organisation.models.location_schedule import LocationClosure
from app.platform.organisation.models.number_range import NumberRange

# The fields an audit row names its record by, first match first.
_NAME_FIELDS = ("name", "title", "bank_name", "reason", "code", "label")
# Never listed: ids and marks of the storage, which say nothing to a reader.
_NOT_LISTED = frozenset({
    "key", "seedCode", "isSample", "defaultChosen", "sortOrder", "dealershipId", "contrast", "overriddenFromId",
    "overriddenSeedVersion", "seedReviewed", "imageId", "byteSize", "bytes", "contentType", "seedVersion",
})
# Named, never with their values: contact details of a person (KAN-201).
_VALUES_WITHHELD = frozenset({"email", "phone", "directDial"})


def _values(row: Any) -> dict[str, Any]:
    return {**(row.before or {}), **(row.after or {})}


def _scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, bool, int, float))


def _shown(value: Any) -> str | bool | None:
    return value if value is None or isinstance(value, (bool, str)) else str(value)


def _changes(entity_type: str, before: dict | None, after: dict | None) -> list[StaffChangeField]:
    """The fields whose value differs, in the order the row holds them. A row that keeps the whole record
    on both sides (the planner, the catalogue) lists only what changed."""

    was, now = before or {}, after or {}
    if entity_type == "user" and {"from", "to"} <= now.keys():
        # A new sign-in address (`identity/services/recovery.py::change_email`) is written as «from, to».
        now = {**{name: value for name, value in now.items() if name not in ("from", "to")}, "changed": ["email"]}
    # `changed`: the names of contact details, written without their values (`identity/services/user.py`).
    named = [*was.get("changed", ()), *now.get("changed", ())]
    fields = [
        StaffChangeField(field=to_camel(name), has_values=False, before=None, after=None) for name in dict.fromkeys(named)
    ]
    for name in dict.fromkeys((*now, *was)):
        field = to_camel(name)
        old, new = was.get(name), now.get(name)
        if name == "changed" or field in _NOT_LISTED or old == new:
            continue
        shown = _scalar(old) and _scalar(new) and not field.endswith("Id")
        if entity_type == "user" and field in _VALUES_WITHHELD:
            shown = False
        fields.append(
            StaffChangeField(
                field=field, has_values=shown, before=_shown(old) if shown else None, after=_shown(new) if shown else None
            )
        )
    return fields


def _names(db: Session, rows: Iterable[Any]) -> dict[uuid.UUID, str]:
    """The names of the records whose audit row holds only what changed, as they read today."""

    wanted: dict[str, set[uuid.UUID]] = {}
    for row in rows:
        wanted.setdefault(row.entity_type, set()).add(row.entity_id)
        values = _values(row)
        if row.entity_type == "labour_rate" and (category := values.get("categoryId")):
            wanted.setdefault("labour_rate_category", set()).add(uuid.UUID(category))
        if person := values.get("userId"):  # a technician of the planner, a member of a labour category
            wanted.setdefault("user", set()).add(uuid.UUID(person))
    sources: tuple[tuple[tuple[str, ...], Any, Any], ...] = (
        (("user",), User.id, func.concat_ws(" ", User.first_name, User.last_name)),
        (("location", "location_opening_hours"), Location.id, Location.name),
        (("location_closure",), LocationClosure.id, LocationClosure.reason),
        (("standard_text",), StandardText.id, StandardText.title),
        (("dealership_bank_account",), DealershipBankAccount.id, DealershipBankAccount.bank_name),
        (("labour_rate_category",), LabourRateCategory.id, LabourRateCategory.name),
    )
    names: dict[uuid.UUID, str] = {}
    for entity_types, id_column, name_column in sources:
        ids = set().union(*(wanted.get(entity, set()) for entity in entity_types))
        if ids:
            names.update({key: name for key, name in db.execute(select(id_column, name_column).where(id_column.in_(ids)))})
    return names


def _document_types(db: Session, rows: Iterable[Any]) -> dict[uuid.UUID, str]:
    ids = {row.entity_id for row in rows if row.entity_type == "number_range"}
    if not ids:
        return {}
    found = db.execute(select(NumberRange.id, NumberRange.document_type).where(NumberRange.id.in_(ids)))
    return {key: document_type.value for key, document_type in found}


def _subject(row: Any, names: dict[uuid.UUID, str]) -> str | None:
    values = _values(row)
    if row.entity_type in ("dealership", "dealership_settings", "number_range", "setting_value"):
        return None
    if row.entity_id in names:
        return names[row.entity_id]
    if written := next((values[name] for name in _NAME_FIELDS if isinstance(values.get(name), str)), None):
        return written
    other = values.get("categoryId") if row.entity_type == "labour_rate" else values.get("userId")
    return names.get(uuid.UUID(other)) if other else None


def _subject_code(row: Any, document_types: dict[uuid.UUID, str]) -> str | None:
    if row.entity_type == "setting_value":
        return _values(row).get("key")
    return document_types.get(row.entity_id)


def list_staff_changes(
    db: Session, *, dealership_id: uuid.UUID, query: ListQuery
) -> tuple[list[StaffChangeRead], str | None, int, bool]:
    rows, next_cursor, total, total_is_estimate = run_list_query(
        db, select(StaffChange), model=StaffChange, scope=staff_change_scope(dealership_id), query=query,
        count_threshold=get_settings().count_exact_threshold,
    )
    names, document_types = _names(db, rows), _document_types(db, rows)
    items = [
        StaffChangeRead(
            id=row.id,
            created_at=row.created_at,
            staff_user_id=row.actor_id,
            staff_name=row.staff_name,
            area=row.area,
            kind=row.kind,
            subject=_subject(row, names),
            subject_code=_subject_code(row, document_types),
            changes=_changes(row.entity_type, row.before, row.after),
            reason=row.stated_reason,
        )
        for row in rows
    ]
    return items, next_cursor, total, total_is_estimate


