"""KAN-964 PR-6: an article in the service catalogue

Slice 2, section 3.10 (check 151): a package can hold article positions — the article and a
quantity.

- `service_package_position.kind` takes `article`. An article position names Parts' article by
  rule 2's three-column pattern (`article_id` with its owner, `article_label` — its name — with
  `article_number` beside it, `article_label_refreshed_at`) and its `quantity` in the article's
  unit (`Numeric(12, 3)`, as the order's line, ADR-261 (1)).
- `ck_service_package_position_shape` gains the article's shape, and labour and text rows say they
  hold no article. Every existing row is labour or text: the new columns are null and the new
  shape holds for them — no backfill.

Downgrade: the article positions of the catalogue go (as a downgrade loses what was built on the
revision; a package keeps its other positions), then the columns and the enum value.

Revision ID: c5e1a7d3f902
Revises: 9b2d4f6a8c13
Create Date: 2026-12-12 09:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op
from app.core.enum_type import enum_check_condition, enum_check_name

# revision identifiers, used by Alembic.
revision: str = 'c5e1a7d3f902'
down_revision: str | Sequence[str] | None = '9b2d4f6a8c13'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OWNER = 'Owned by the parts context (Article.id). No DB-level FK.'
_KINDS = ['labour', 'text']
_KIND = enum_check_name('service_package_position', 'kind')
_SHAPE = 'ck_service_package_position_shape'

_OLD_SHAPE = (
    "(kind = 'labour' AND labour_category_id IS NOT NULL AND time_quantity IS NOT NULL "
    "AND time_quantity > 0 AND time_unit IS NOT NULL) "
    "OR (kind = 'text' AND labour_category_id IS NULL AND time_quantity IS NULL AND NOT check_needed)"
)
# The model's `POSITION_SHAPE` (app/aftersales/models/service_package.py), as a literal (ADR-133).
_NEW_SHAPE = (
    "(kind = 'labour' AND labour_category_id IS NOT NULL AND time_quantity IS NOT NULL "
    "AND time_quantity > 0 AND time_unit IS NOT NULL AND article_id IS NULL AND quantity IS NULL) "
    "OR (kind = 'text' AND labour_category_id IS NULL AND time_quantity IS NULL AND NOT check_needed "
    "AND article_id IS NULL AND quantity IS NULL) "
    "OR (kind = 'article' AND labour_category_id IS NULL AND time_quantity IS NULL AND NOT check_needed "
    "AND article_id IS NOT NULL AND article_number IS NOT NULL AND article_label IS NOT NULL "
    "AND article_label_refreshed_at IS NOT NULL AND quantity IS NOT NULL AND quantity > 0)"
)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('service_package_position', sa.Column('article_id', app.core.types.GUID(), nullable=True, comment=_OWNER))
    op.add_column('service_package_position', sa.Column('article_number', sa.String(length=60), nullable=True))
    op.add_column('service_package_position', sa.Column('article_label', sa.String(length=200), nullable=True))
    op.add_column('service_package_position', sa.Column(
        'article_label_refreshed_at', app.core.types.UTCDateTime(timezone=True), nullable=True,
    ))
    op.add_column('service_package_position', sa.Column('quantity', sa.Numeric(precision=12, scale=3), nullable=True))
    op.create_index(
        op.f('ix_service_package_position_article_id'), 'service_package_position', ['article_id'], unique=False,
    )
    op.drop_constraint(_KIND, 'service_package_position', type_='check')
    op.create_check_constraint(_KIND, 'service_package_position', enum_check_condition('kind', [*_KINDS, 'article']))
    op.drop_constraint(_SHAPE, 'service_package_position', type_='check')
    op.create_check_constraint(_SHAPE, 'service_package_position', _NEW_SHAPE)


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM service_package_position WHERE kind = 'article'")
    op.drop_constraint(_SHAPE, 'service_package_position', type_='check')
    op.create_check_constraint(_SHAPE, 'service_package_position', _OLD_SHAPE)
    op.drop_constraint(_KIND, 'service_package_position', type_='check')
    op.create_check_constraint(_KIND, 'service_package_position', enum_check_condition('kind', _KINDS))
    op.drop_index(op.f('ix_service_package_position_article_id'), table_name='service_package_position')
    op.drop_column('service_package_position', 'quantity')
    op.drop_column('service_package_position', 'article_label_refreshed_at')
    op.drop_column('service_package_position', 'article_label')
    op.drop_column('service_package_position', 'article_number')
    op.drop_column('service_package_position', 'article_id')
