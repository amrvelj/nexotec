"""KAN-964 PR-4: the article on the job — the article position

Slice 2, section 3.3 (rulings 18, 69, 192; decisions 103 to 106, 189); ADR-275 (1), ADR-278 (1).

- `service_order_position.kind` takes `article`. An article line names Parts' article by rule 2's
  three-column pattern (`article_id` with its owner, `article_label` — its name — with
  `article_number` beside it, `article_label_refreshed_at`), its `quantity` in the article's unit
  (`Numeric(12, 3)`, ADR-261 (1)) and that unit's name (`unit_label`), where its price came from
  (`price_source`, its own enum and CHECK), its cost per unit net (`unit_cost`; null: «cost
  missing») and whether it was «in the house» (`in_house`, ruling 192). The price itself is the
  existing `unit_price`/`price_entered`/`vat_rate` (one money calculation). Every existing row is
  labour or text: the columns are null (`in_house` false by its server default) and
  `ck_service_order_position_article` holds for them — no backfill.
- `service_order_job_answer_line` keeps the article with the answer (ADR-278 (1)): `article_id`,
  `article_number`, `unit_label`, and `quantity` widens from `Numeric(9, 2)` to `Numeric(12, 3)`
  (a labour time keeps its two decimals). Changing a column's type and adding nullable columns
  fire no row trigger: the table stays append-only (ADR-276). Its `kind` takes `article` too.

Downgrade: refused while an answer kept an article line — that row cannot be deleted (ADR-276)
and would not fit the narrower schema; otherwise the article lines of the orders go (as a
downgrade loses what was built on the revision), then the columns and the enum value.

Revision ID: 9b2d4f6a8c13
Revises: e7a3c1d9b524
Create Date: 2026-12-11 15:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import context, op
from app.core.enum_type import enum_check_condition, enum_check_name

# revision identifiers, used by Alembic.
revision: str = '9b2d4f6a8c13'
down_revision: str | Sequence[str] | None = 'e7a3c1d9b524'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OWNER = 'Owned by the parts context (Article.id). No DB-level FK.'
_OWNER_COPY = 'Owned by the parts context (Article.id). No DB-level FK; a copy.'
_KINDS = ['labour_fixed', 'labour_time', 'text']
_SOURCES = ['manual', 'list', 'purchase_markup', 'typed']
_POSITION_KIND = enum_check_name('service_order_position', 'kind')
_LINE_KIND = enum_check_name('service_order_job_answer_line', 'kind')
_PRICE_SOURCE = enum_check_name('service_order_position', 'price_source')

# The model's `ARTICLE_SHAPE` (app/aftersales/models/service_order.py), as a literal (ADR-133).
_ARTICLE_SHAPE = (
    "(kind = 'article' AND article_id IS NOT NULL AND article_number IS NOT NULL AND article_label IS NOT NULL "
    "AND article_label_refreshed_at IS NOT NULL AND quantity IS NOT NULL AND unit_label IS NOT NULL "
    "AND time_quantity IS NULL AND labour_category_id IS NULL) "
    "OR (kind <> 'article' AND article_id IS NULL AND article_number IS NULL AND article_label IS NULL "
    "AND article_label_refreshed_at IS NULL AND quantity IS NULL AND unit_label IS NULL "
    "AND price_source IS NULL AND unit_cost IS NULL AND in_house = false)"
)


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('service_order_position', sa.Column('article_id', app.core.types.GUID(), nullable=True, comment=_OWNER))
    op.add_column('service_order_position', sa.Column('article_number', sa.String(length=60), nullable=True))
    op.add_column('service_order_position', sa.Column('article_label', sa.String(length=200), nullable=True))
    op.add_column('service_order_position', sa.Column(
        'article_label_refreshed_at', app.core.types.UTCDateTime(timezone=True), nullable=True,
    ))
    op.add_column('service_order_position', sa.Column('quantity', sa.Numeric(precision=12, scale=3), nullable=True))
    op.add_column('service_order_position', sa.Column('unit_label', sa.String(length=100), nullable=True))
    op.add_column('service_order_position', sa.Column('price_source', sa.String(length=16), nullable=True))
    op.add_column('service_order_position', sa.Column('unit_cost', sa.Numeric(precision=12, scale=4), nullable=True))
    op.add_column('service_order_position', sa.Column(
        'in_house', sa.Boolean(), server_default=sa.false(), nullable=False,
    ))
    op.create_index(
        op.f('ix_service_order_position_article_id'), 'service_order_position', ['article_id'], unique=False,
    )
    op.drop_constraint(_POSITION_KIND, 'service_order_position', type_='check')
    op.create_check_constraint(_POSITION_KIND, 'service_order_position', enum_check_condition('kind', [*_KINDS, 'article']))
    op.create_check_constraint(_PRICE_SOURCE, 'service_order_position', enum_check_condition('price_source', _SOURCES))
    op.create_check_constraint('ck_service_order_position_article', 'service_order_position', _ARTICLE_SHAPE)
    op.create_check_constraint(
        'ck_service_order_position_quantity', 'service_order_position', 'quantity IS NULL OR quantity > 0',
    )
    op.create_check_constraint(
        'ck_service_order_position_unit_cost', 'service_order_position', 'unit_cost IS NULL OR unit_cost >= 0',
    )

    op.alter_column(
        'service_order_job_answer_line', 'quantity',
        existing_type=sa.Numeric(precision=9, scale=2), type_=sa.Numeric(precision=12, scale=3), existing_nullable=True,
    )
    op.add_column('service_order_job_answer_line', sa.Column(
        'article_id', app.core.types.GUID(), nullable=True, comment=_OWNER_COPY,
    ))
    op.add_column('service_order_job_answer_line', sa.Column('article_number', sa.String(length=60), nullable=True))
    op.add_column('service_order_job_answer_line', sa.Column('unit_label', sa.String(length=100), nullable=True))
    op.drop_constraint(_LINE_KIND, 'service_order_job_answer_line', type_='check')
    op.create_check_constraint(
        _LINE_KIND, 'service_order_job_answer_line', enum_check_condition('kind', [*_KINDS, 'article']),
    )


def downgrade() -> None:
    """Downgrade schema."""
    if context.is_offline_mode():
        op.execute("-- the check for answer lines that kept an article skipped: it reads rows and needs a live database")
        kept = 0
    else:
        kept = op.get_bind().execute(
            sa.text("SELECT count(*) FROM service_order_job_answer_line WHERE kind = 'article'")
        ).scalar()
    if kept:
        raise RuntimeError(
            f"{kept} answer line(s) kept an article; an answer's lines are never deleted (ADR-276), "
            "so this revision cannot be taken back."
        )
    op.drop_constraint(_LINE_KIND, 'service_order_job_answer_line', type_='check')
    op.create_check_constraint(_LINE_KIND, 'service_order_job_answer_line', enum_check_condition('kind', _KINDS))
    op.drop_column('service_order_job_answer_line', 'unit_label')
    op.drop_column('service_order_job_answer_line', 'article_number')
    op.drop_column('service_order_job_answer_line', 'article_id')
    op.alter_column(
        'service_order_job_answer_line', 'quantity',
        existing_type=sa.Numeric(precision=12, scale=3), type_=sa.Numeric(precision=9, scale=2), existing_nullable=True,
    )

    op.execute("DELETE FROM service_order_position WHERE kind = 'article'")
    op.drop_constraint('ck_service_order_position_unit_cost', 'service_order_position', type_='check')
    op.drop_constraint('ck_service_order_position_quantity', 'service_order_position', type_='check')
    op.drop_constraint('ck_service_order_position_article', 'service_order_position', type_='check')
    op.drop_constraint(_PRICE_SOURCE, 'service_order_position', type_='check')
    op.drop_constraint(_POSITION_KIND, 'service_order_position', type_='check')
    op.create_check_constraint(_POSITION_KIND, 'service_order_position', enum_check_condition('kind', _KINDS))
    op.drop_index(op.f('ix_service_order_position_article_id'), table_name='service_order_position')
    op.drop_column('service_order_position', 'in_house')
    op.drop_column('service_order_position', 'unit_cost')
    op.drop_column('service_order_position', 'price_source')
    op.drop_column('service_order_position', 'unit_label')
    op.drop_column('service_order_position', 'quantity')
    op.drop_column('service_order_position', 'article_label_refreshed_at')
    op.drop_column('service_order_position', 'article_label')
    op.drop_column('service_order_position', 'article_number')
    op.drop_column('service_order_position', 'article_id')
