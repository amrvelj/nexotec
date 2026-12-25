"""What each role may read is the Betrieb's setting (KAN-872, ADR-348; Dealer Administration PRD,
«Read access per role»).

The dealer manager sets, per role and module, «darf lesen» and «mit Preisen»
(`role_read_access`). A cell not stored is the default: today's matrix, and for the technician
KAN-869's interim rule (`app.core.permissions.default_read_setting`). Kontakte and Fahrzeuge are
always readable (Q3 A) and are no cell; the manager flag is no row (he reads everything with
prices). Writing stays the matrix's.

The gates in `app.core.permissions` (`require_read` for a module's rows, `require_module_read`
on a module's routers) read the stored cells through the reader this module registers at
import — core imports nothing from platform, as `require_entitlement` reads the entitlement
version. Importing this module is what registers it: the router imports it, so the API process
always has it.

Every change is audited on the Betrieb (who, when, before, after); the same state twice changes
nothing and writes no audit row. The copy from a sister Betrieb writes through `set_cell`
(`administration/services/configuration_copy.py`, subset `role_read_access`).
"""

import uuid
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.auth import AccessRole
from app.core.errors import UnprocessableEntityError
from app.core.export import ExportedTable, ExportScope, table_of
from app.core.permissions import (
    ALWAYS_READABLE_MODULES,
    CONFIGURABLE_READ_MODULES,
    CONFIGURABLE_READ_ROLES,
    FIXED_READ_ROLES,
    READ_MODULE_ROWS,
    ReadModule,
    ReadSetting,
    ReadSettings,
    default_is_partial,
    default_read_setting,
    effective_read_setting,
    fixed_read_setting,
    forget_read_settings,
    may_write,
    set_read_settings_reader,
)
from app.platform.organisation.models.dealership import Dealership
from app.platform.organisation.models.role_read_access import RoleReadAccess

AUDIT_FIELD = "role_read_access"


@dataclass(frozen=True)
class ReadAccessCell:
    """One cell as the Betrieb reads it: the setting in force, whether it is the default (no
    stored row), and whether it is a fixed «immer lesbar» module."""

    role: AccessRole
    module: ReadModule
    setting: ReadSetting
    is_default: bool
    always_readable: bool
    is_partial: bool = False
    # Finanzen's cells: «darf lesen, mit Preisen», fixed (Anto, 24.12.2026); never stored.
    is_fixed: bool = False


def reset_cell(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    role: AccessRole,
    module: ReadModule,
    actor_id: uuid.UUID,
    commit: bool = True,
) -> tuple[ReadAccessCell, bool]:
    """Put one cell back to its default — the stored row goes, so the matrix decides again (the
    review of 2026-12-11: without it a manager who closed a module could reopen it only «mit
    Preisen», opening more than the default did). Audited like a write; nothing stored, nothing
    written. Same lock as `set_cell`."""

    if module in ALWAYS_READABLE_MODULES or module not in CONFIGURABLE_READ_MODULES:
        raise UnprocessableEntityError(f"The module '{module.value}' is always readable; it has no setting.")
    if role not in CONFIGURABLE_READ_ROLES:
        raise UnprocessableEntityError(f"The role '{role.value}' has no read setting.")
    db.scalars(select(Dealership.id).where(Dealership.id == dealership_id).with_for_update(key_share=True)).one()
    row = db.scalars(
        select(RoleReadAccess).where(
            RoleReadAccess.dealership_id == dealership_id,
            RoleReadAccess.role == role,
            RoleReadAccess.module == module,
        )
    ).one_or_none()
    default = default_read_setting(role, module)
    changed = row is not None
    if row is not None:
        before = ReadSetting(may_read=row.may_read, with_prices=row.with_prices)
        db.delete(row)
        db.flush()
        forget_read_settings(db, dealership_id)
        record_audit_event(
            db,
            entity_type="dealership",
            entity_id=dealership_id,
            tenant_id=dealership_id,
            action="update",
            actor_id=actor_id,
            before=_audit_value(role, module, before, is_default=False),
            after=_audit_value(role, module, default, is_default=True),
        )
    if commit:
        db.commit()
    cell = ReadAccessCell(role=role, module=module, setting=default, is_default=True, always_readable=False,
                          is_partial=default_is_partial(role, module), is_fixed=role in FIXED_READ_ROLES)
    return cell, changed


def writes_module(role: AccessRole, module: ReadModule) -> bool:
    """Does the matrix let this role write any row of the module (KAN-872 PR-3)."""

    return any(may_write(row, roles=frozenset({role}), is_dealer_manager=False) for row in READ_MODULE_ROWS[module])


def takes_without_prices(role: AccessRole, module: ReadModule) -> bool:
    """Can «darf lesen, ohne Preise» be stored for the cell — `set_cell`'s own refusals, asked ahead
    by the screen (PR-4)."""

    return module in CONFIGURABLE_READ_MODULES and role not in FIXED_READ_ROLES and not writes_module(role, module)


def _rows(db: Session, dealership_id: uuid.UUID) -> list[RoleReadAccess]:
    return list(db.scalars(select(RoleReadAccess).where(RoleReadAccess.dealership_id == dealership_id)).all())


def read_settings(db: Session, dealership_id: uuid.UUID) -> ReadSettings:
    """The Betrieb's stored cells — what the gates ask (registered below)."""

    return MappingProxyType(
        {
            (row.role, row.module): ReadSetting(may_read=row.may_read, with_prices=row.with_prices)
            for row in _rows(db, dealership_id)
        }
    )


set_read_settings_reader(read_settings)


def list_cells(db: Session, dealership_id: uuid.UUID) -> list[ReadAccessCell]:
    """Every role × module, in the screen's order: the roles, then the modules of the sidebar."""

    stored = read_settings(db, dealership_id)
    return [
        ReadAccessCell(
            role=role,
            module=module,
            setting=effective_read_setting(role, module, stored),
            is_default=(role, module) not in stored,
            is_partial=(role, module) not in stored and default_is_partial(role, module),
            always_readable=module in ALWAYS_READABLE_MODULES,
            is_fixed=role in FIXED_READ_ROLES,
        )
        for role in CONFIGURABLE_READ_ROLES
        for module in ReadModule
    ]


def _audit_value(role: AccessRole, module: ReadModule, setting: ReadSetting, *, is_default: bool) -> dict[str, Any]:
    return {
        AUDIT_FIELD: {
            "role": role.value,
            "module": module.value,
            "mayRead": setting.may_read,
            "withPrices": setting.with_prices,
            "isDefault": is_default,
            "isPartial": is_default and default_is_partial(role, module),
        }
    }


def set_cell(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    role: AccessRole,
    module: ReadModule,
    may_read: bool,
    with_prices: bool,
    actor_id: uuid.UUID,
    commit: bool = True,
) -> tuple[ReadAccessCell, bool]:
    """Store one cell for the Betrieb (the dealer manager's write — the API checks who). Returns
    the cell as it now stands and whether anything changed. The same state again writes nothing.

    The dealership row is locked FOR NO KEY UPDATE first, as the contact-group switch does, so two
    writes of the same Betrieb serialise and each audit row's before is what it really changed."""

    if module in ALWAYS_READABLE_MODULES or module not in CONFIGURABLE_READ_MODULES:
        raise UnprocessableEntityError(f"The module '{module.value}' is always readable; it has no setting.")
    if role not in CONFIGURABLE_READ_ROLES:
        raise UnprocessableEntityError(f"The role '{role.value}' has no read setting.")
    if with_prices and not may_read:
        raise UnprocessableEntityError("«With prices» needs «may read».")
    fixed = fixed_read_setting(role)
    if fixed is not None:
        # Finanzen reads every figure (Anto, 24.12.2026): «ohne Preise» and a closed module would
        # both take figures away, so neither is stored; its own state again stores nothing.
        if (may_read, with_prices) != (fixed.may_read, fixed.with_prices):
            raise UnprocessableEntityError(
                "Finance reads every module with prices; its setting cannot be changed.",
                details={"reason": "finance_reads_every_figure"},
            )
        if commit:
            db.commit()
        return ReadAccessCell(role=role, module=module, setting=fixed, is_default=True, always_readable=False,
                              is_fixed=True), False
    if may_read and not with_prices and not takes_without_prices(role, module):
        # KAN-872 (ADR-370; Anto, 24.12.2026, Q1 A): who works in a module reads it with prices —
        # a writer would send the withheld nulls back on its next save (the offer's line items are
        # a full replace) and erase the figures. «Darf lesen, ohne Preise» is for a role that only
        # reads along; the two-role case is closed by `require_write` (403).
        raise UnprocessableEntityError(
            "«May read without prices» is not available for a role that writes this module.",
            details={"reason": "read_without_prices_writer"},
        )
    db.scalars(select(Dealership.id).where(Dealership.id == dealership_id).with_for_update(key_share=True)).one()
    row = db.scalars(
        select(RoleReadAccess).where(
            RoleReadAccess.dealership_id == dealership_id,
            RoleReadAccess.role == role,
            RoleReadAccess.module == module,
        )
    ).one_or_none()
    wanted = ReadSetting(may_read=may_read, with_prices=with_prices)
    if row is not None and row.may_read == may_read and row.with_prices == with_prices:
        changed = False
    else:
        before = (
            ReadSetting(may_read=row.may_read, with_prices=row.with_prices)
            if row is not None
            else default_read_setting(role, module)
        )
        was_default = row is None
        if row is None:
            db.add(
                RoleReadAccess(
                    dealership_id=dealership_id,
                    role=role,
                    module=module,
                    may_read=may_read,
                    with_prices=with_prices,
                    created_by=actor_id,
                    updated_by=actor_id,
                )
            )
        else:
            row.may_read = may_read
            row.with_prices = with_prices
            row.updated_by = actor_id
        db.flush()
        forget_read_settings(db, dealership_id)
        record_audit_event(
            db,
            entity_type="dealership",
            entity_id=dealership_id,
            tenant_id=dealership_id,
            action="update",
            actor_id=actor_id,
            before=_audit_value(role, module, before, is_default=was_default),
            after=_audit_value(role, module, wanted, is_default=False),
        )
        changed = True
    if commit:
        db.commit()
    cell = ReadAccessCell(role=role, module=module, setting=wanted, is_default=False, always_readable=False)
    return cell, changed


def export_table() -> ExportedTable:
    """KAN-218: the Betrieb's read settings in its export. Declared here, the setting's one module."""

    table = table_of(RoleReadAccess)

    def scope(export_scope: ExportScope):
        return table.c.dealership_id == export_scope.dealership_id

    return ExportedTable(table=table, scope=scope)
