"""KAN-892 PR-2: the catalogue tree cache

auto-i-dat's brand-level catalogue data (its mail of 2026-12-01; ADR-112 and
ADR-023 as amended), stored once for every Betrieb — global like the variant
master data (ADR-075), so no `tenant_id`: a snapshot per (provider, vehicle
type, brand) with its versions, and the brand list per (provider, vehicle
type). New tables only; nothing is backfilled — a snapshot is fetched the first
time a user opens that brand.

Revision ID: e2df5198b920
Revises: 792de2ffce6f
Create Date: 2026-12-01 14:46:34.408224

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e2df5198b920"
down_revision: str | Sequence[str] | None = "792de2ffce6f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "vehicle_catalogue_brand_list",
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("vehicle_kind_code", sa.String(length=8), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("fetched_at", app.core.types.UTCDateTime(timezone=True), nullable=True),
        sa.Column("last_attempt_at", app.core.types.UTCDateTime(timezone=True), nullable=True),
        sa.Column("last_failed_at", app.core.types.UTCDateTime(timezone=True), nullable=True),
        sa.Column("last_failure", sa.String(length=64), nullable=True),
        sa.Column("id", app.core.types.GUID(), nullable=False),
        sa.Column("created_at", app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column("updated_at", app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column("created_by", app.core.types.GUID(), nullable=True),
        sa.Column("updated_by", app.core.types.GUID(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider_code", "vehicle_kind_code", name="uq_vehicle_catalogue_brand_list_scope"),
    )
    op.create_table(
        "vehicle_catalogue_tree_snapshot",
        sa.Column("provider_code", sa.String(length=64), nullable=False),
        sa.Column("vehicle_kind_code", sa.String(length=8), nullable=False),
        sa.Column("brand_key", sa.String(length=120), nullable=False),
        sa.Column("brand", sa.String(length=120), nullable=False),
        sa.Column("version_count", sa.Integer(), nullable=False),
        sa.Column("fetch_duration_ms", sa.Integer(), nullable=True),
        sa.Column("fetched_at", app.core.types.UTCDateTime(timezone=True), nullable=True),
        sa.Column("last_attempt_at", app.core.types.UTCDateTime(timezone=True), nullable=True),
        sa.Column("last_failed_at", app.core.types.UTCDateTime(timezone=True), nullable=True),
        sa.Column("last_failure", sa.String(length=64), nullable=True),
        sa.Column("id", app.core.types.GUID(), nullable=False),
        sa.Column("created_at", app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column("updated_at", app.core.types.UTCDateTime(timezone=True), nullable=False),
        sa.Column("created_by", app.core.types.GUID(), nullable=True),
        sa.Column("updated_by", app.core.types.GUID(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "provider_code", "vehicle_kind_code", "brand_key", name="uq_vehicle_catalogue_tree_snapshot_scope"
        ),
    )
    op.create_table(
        "vehicle_catalogue_tree_version",
        sa.Column("snapshot_id", app.core.types.GUID(), nullable=False),
        sa.Column("fz_key", sa.String(length=32), nullable=False),
        sa.Column("vehicle_type", sa.String(length=32), nullable=True),
        sa.Column("vehicle_type_nr", sa.String(length=32), nullable=True),
        sa.Column("brand_nr", sa.String(length=32), nullable=True),
        sa.Column("model_search", sa.String(length=120), nullable=True),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("model_fr", sa.String(length=200), nullable=True),
        sa.Column("model_group_key", sa.String(length=32), nullable=True),
        sa.Column("model_production_year_from", sa.Integer(), nullable=True),
        sa.Column("model_production_year_to", sa.Integer(), nullable=True),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("version_fr", sa.Text(), nullable=True),
        sa.Column("production_from", sa.Integer(), nullable=True),
        sa.Column("production_to", sa.Integer(), nullable=True),
        sa.Column("body_code", sa.String(length=32), nullable=True),
        sa.Column("gearbox_code", sa.String(length=32), nullable=True),
        sa.Column("drive_code", sa.String(length=32), nullable=True),
        sa.Column("fuel_code", sa.String(length=32), nullable=True),
        sa.Column("gears", sa.Integer(), nullable=True),
        sa.Column("displacement_ccm", sa.Integer(), nullable=True),
        sa.Column("cylinders", sa.Integer(), nullable=True),
        sa.Column("kw", sa.Integer(), nullable=True),
        sa.Column("ps", sa.Integer(), nullable=True),
        sa.Column("total_kw", sa.Integer(), nullable=True),
        sa.Column("total_ps", sa.Integer(), nullable=True),
        sa.Column("doors", sa.Integer(), nullable=True),
        sa.Column("seats", sa.Integer(), nullable=True),
        sa.Column("weight_empty_kg", sa.Integer(), nullable=True),
        sa.Column("weight_total_kg", sa.Integer(), nullable=True),
        sa.Column("type_approval_numbers", sa.JSON(), nullable=False),
        sa.Column("catalogue_prices", sa.JSON(), nullable=False),
        sa.Column("id", app.core.types.GUID(), nullable=False),
        sa.ForeignKeyConstraint(["snapshot_id"], ["vehicle_catalogue_tree_snapshot.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_vehicle_catalogue_tree_version_fuel",
        "vehicle_catalogue_tree_version",
        ["snapshot_id", "fuel_code"],
        unique=False,
    )
    op.create_index(
        "ix_vehicle_catalogue_tree_version_fz_key",
        "vehicle_catalogue_tree_version",
        ["snapshot_id", "fz_key"],
        unique=False,
    )
    op.create_index(
        "ix_vehicle_catalogue_tree_version_kw", "vehicle_catalogue_tree_version", ["snapshot_id", "kw"], unique=False
    )
    op.create_index(
        "ix_vehicle_catalogue_tree_version_model_group",
        "vehicle_catalogue_tree_version",
        ["snapshot_id", "model_group_key"],
        unique=False,
    )
    op.create_index(
        "ix_vehicle_catalogue_tree_version_order",
        "vehicle_catalogue_tree_version",
        ["snapshot_id", "model", "version", "fz_key"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_vehicle_catalogue_tree_version_order", table_name="vehicle_catalogue_tree_version")
    op.drop_index("ix_vehicle_catalogue_tree_version_model_group", table_name="vehicle_catalogue_tree_version")
    op.drop_index("ix_vehicle_catalogue_tree_version_kw", table_name="vehicle_catalogue_tree_version")
    op.drop_index("ix_vehicle_catalogue_tree_version_fz_key", table_name="vehicle_catalogue_tree_version")
    op.drop_index("ix_vehicle_catalogue_tree_version_fuel", table_name="vehicle_catalogue_tree_version")
    op.drop_table("vehicle_catalogue_tree_version")
    op.drop_table("vehicle_catalogue_tree_snapshot")
    op.drop_table("vehicle_catalogue_brand_list")
