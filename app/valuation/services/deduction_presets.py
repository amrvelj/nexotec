"""The one writer of a Betrieb's deductions (KAN-1435; FR-V-19, FR-A-67).

Every write takes the Betrieb's advisory lock first and then reads its rows, so the name check, the
limit and the order (0..n-1 without a gap) are judged on what the previous writer committed. A move
renumbers its neighbours without touching their versions: an arrow pressed on one row must not make
another row's open editor stale. Audited per row; no event, since no other context reads the list."""

import hashlib
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.concurrency import check_version
from app.core.errors import ConflictError, NotFoundError
from app.core.text_fold import fold_name
from app.valuation.models.deduction_preset import ValuationDeductionPreset

LABEL_LENGTH = 200
LIMIT = 50


def presets_of(db: Session, tenant_id: uuid.UUID) -> list[ValuationDeductionPreset]:
    return list(db.scalars(_in_order(tenant_id)))


def _in_order(tenant_id: uuid.UUID):
    preset = ValuationDeductionPreset
    return select(preset).where(preset.tenant_id == tenant_id).order_by(preset.sort_index, preset.id)


def _locked(db: Session, tenant_id: uuid.UUID) -> list[ValuationDeductionPreset]:
    """The Betrieb's rows in order, held against every other writer until the commit. No lock on
    SQLite (the fast lane, ADR-011), which serialises writers itself."""

    if db.get_bind().dialect.name == "postgresql":
        digest = hashlib.sha256(f"valuation.deduction_presets:{tenant_id}".encode()).digest()
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": int.from_bytes(digest[:8], "big", signed=True)})
    return list(db.scalars(_in_order(tenant_id).with_for_update().execution_options(populate_existing=True)))


def _one_of(rows: list[ValuationDeductionPreset], preset_id: uuid.UUID, if_match: int) -> ValuationDeductionPreset:
    preset = next((row for row in rows if row.id == preset_id), None)
    if preset is None:
        raise NotFoundError("Deduction not found.")
    check_version(preset.version, if_match, entity_name="Deduction")
    return preset


def _refuse_taken_label(
    rows: list[ValuationDeductionPreset], label: str, *, other_than: ValuationDeductionPreset | None = None
) -> None:
    wanted = fold_name(label)
    if any(row is not other_than and fold_name(row.label) == wanted for row in rows):
        raise ConflictError(
            "The business has a deduction of this name already.",
            details={"reason": "valuation_deduction_preset_label_taken", "field": "label"},
        )


def _snapshot(preset: ValuationDeductionPreset) -> dict[str, Any]:
    return {
        "label": preset.label,
        "amount": format(preset.amount, "f") if preset.amount is not None else None,
        "sortIndex": preset.sort_index,
    }


def _audit(
    db: Session,
    preset: ValuationDeductionPreset,
    action: str,
    actor_id: uuid.UUID | None,
    *,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    record_audit_event(
        db,
        entity_type="valuation_deduction_preset",
        entity_id=preset.id,
        tenant_id=preset.tenant_id,
        action=action,
        actor_id=actor_id,
        before=before,
        after=after,
    )


def _renumber(rows: list[ValuationDeductionPreset]) -> None:
    for index, row in enumerate(rows):
        row.sort_index = index


def add_preset(
    db: Session, *, tenant_id: uuid.UUID, label: str, amount: Decimal | None, actor_id: uuid.UUID | None
) -> ValuationDeductionPreset:
    """A new row at the end of the list."""

    rows = _locked(db, tenant_id)
    if len(rows) >= LIMIT:
        raise ConflictError(
            f"A business keeps at most {LIMIT} deductions.",
            details={"reason": "valuation_deduction_preset_limit", "limit": LIMIT},
        )
    _refuse_taken_label(rows, label)
    preset = ValuationDeductionPreset(
        tenant_id=tenant_id,
        label=label,
        amount=amount,
        sort_index=len(rows),
        created_by=actor_id,
        updated_by=actor_id,
    )
    db.add(preset)
    db.flush()
    db.refresh(preset)
    _audit(db, preset, "deduction_preset_created", actor_id, after=_snapshot(preset))
    db.commit()
    return preset


def change_preset(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    preset_id: uuid.UUID,
    if_match: int,
    changes: dict[str, Any],
    actor_id: uuid.UUID | None,
) -> ValuationDeductionPreset:
    """The fields of `changes` (`label`, `amount`, `sort_index`: the place the row moves to). A
    change that leaves the row as it is writes nothing."""

    rows = _locked(db, tenant_id)
    preset = _one_of(rows, preset_id, if_match)
    before = _snapshot(preset)
    if "label" in changes:
        _refuse_taken_label(rows, changes["label"], other_than=preset)
        preset.label = changes["label"]
    if "amount" in changes:
        preset.amount = changes["amount"]
    if "sort_index" in changes:
        others = [row for row in rows if row is not preset]
        # Past the end is the end: the list may have got shorter since the screen read it.
        others.insert(min(changes["sort_index"], len(others)), preset)
        _renumber(others)
    db.flush()
    db.refresh(preset)  # the amount as the column holds it
    after = _snapshot(preset)
    if after != before:
        preset.version += 1
        preset.updated_by = actor_id
        _audit(db, preset, "deduction_preset_changed", actor_id, before=before, after=after)
    db.commit()
    return preset


def remove_preset(
    db: Session, *, tenant_id: uuid.UUID, preset_id: uuid.UUID, if_match: int, actor_id: uuid.UUID | None
) -> None:
    rows = _locked(db, tenant_id)
    preset = _one_of(rows, preset_id, if_match)
    _audit(db, preset, "deduction_preset_deleted", actor_id, before=_snapshot(preset))
    db.delete(preset)
    _renumber([row for row in rows if row is not preset])
    db.commit()
