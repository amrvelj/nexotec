"""KAN-872 PR-2: `role_read_access` — what each role may read is the Betrieb's setting

ADR-348; Dealer Administration PRD, «Read access per role». One row per (Betrieb, role, module)
the dealer manager has set: «darf lesen» and «mit Preisen». No row means the default (today's
permission matrix; the technician per KAN-869), so the table starts empty and nothing changes for
any Betrieb on deploy. Kontakte and Fahrzeuge are always readable and platform staff pass every
gate: two CHECKs keep both out of the table. «Mit Preisen» without «darf lesen» is no state.

Revision ID: 3fa9e1ae621d
Revises: 9b256b6455df
Create Date: 2026-12-11 14:14:41.202241

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3fa9e1ae621d"
down_revision: str | Sequence[str] | None = "9b256b6455df"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "role_read_access",
        sa.Column("dealership_id", app.core.types.GUID(), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("module", sa.String(length=16), nullable=False),
        sa.Column("may_read", sa.Boolean(), nullable=False),
        sa.Column("with_prices", sa.Boolean(), nullable=False),
        sa.Column("id", app.core.types.GUID(), nullable=False),
        sa.Column("created_at", app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column("updated_at", app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column("created_by", app.core.types.GUID(), nullable=True),
        sa.Column("updated_by", app.core.types.GUID(), nullable=True),
        sa.CheckConstraint(
            "module IN ('stock', 'sales', 'valuations', 'workshop', 'contacts', 'vehicles')",
            name="ck_role_read_access_module_enum",
        ),
        sa.CheckConstraint("module NOT IN ('contacts', 'vehicles')", name="ck_role_read_access_module_configurable"),
        sa.CheckConstraint("role <> 'platform_admin'", name="ck_role_read_access_role_functional"),
        sa.CheckConstraint(
            "role IN ('platform_admin', 'sales', 'aftersales', 'parts', 'inventory', 'finance', 'technician', "
            "'auditor')",
            name="ck_role_read_access_role_enum",
        ),
        sa.CheckConstraint("may_read OR NOT with_prices", name="ck_role_read_access_prices_need_read"),
        sa.ForeignKeyConstraint(["dealership_id"], ["dealership.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dealership_id", "role", "module", name="uq_role_read_access_dealership_id_role_module"),
    )
    op.create_index(op.f("ix_role_read_access_dealership_id"), "role_read_access", ["dealership_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_role_read_access_dealership_id"), table_name="role_read_access")
    op.drop_table("role_read_access")
