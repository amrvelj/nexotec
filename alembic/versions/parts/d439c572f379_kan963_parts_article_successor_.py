"""kan963 parts article successor alternatives merge (KAN-963; slice 2, section 3.1, decisions
121 and 178, ruling 205; ADR-267 (6), (o)–(s))

- `parts_article` gains `replaced_by_article_id` (the article that replaces it) and
  `merged_into_article_id` (the article it was merged into), each a composite foreign key to an
  article of the same Betrieb. Three checks: neither names the article itself, and a merged
  article is inactive.
- `parts_article_alternative`: a pair of articles that stand in for each other, stored once
  (the lower id first) and read both ways.

Seeds nothing; every existing article has neither link. The downgrade drops the links and the
pairs.

Revision ID: d439c572f379
Revises: 167bed955c6c
Create Date: 2026-12-06 21:09:56.627938

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types


# revision identifiers, used by Alembic.
revision: str = 'd439c572f379'
down_revision: Union[str, Sequence[str], None] = '167bed955c6c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('parts_article_alternative',
    sa.Column('article_id', app.core.types.GUID(), nullable=False),
    sa.Column('other_article_id', app.core.types.GUID(), nullable=False),
    sa.Column('created_at', app.core.types.UTCDateTime(timezone=True), nullable=False),
    sa.Column('created_by', app.core.types.GUID(), nullable=True),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.CheckConstraint('article_id < other_article_id', name='ck_parts_article_alternative_stored_once'),
    sa.ForeignKeyConstraint(['article_id', 'tenant_id'], ['parts_article.id', 'parts_article.tenant_id'], name='fk_parts_article_alternative_article', ondelete='RESTRICT'),
    sa.ForeignKeyConstraint(['other_article_id', 'tenant_id'], ['parts_article.id', 'parts_article.tenant_id'], name='fk_parts_article_alternative_other', ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('article_id', 'other_article_id', name='uq_parts_article_alternative_pair')
    )
    op.create_index(op.f('ix_parts_article_alternative_article_id'), 'parts_article_alternative', ['article_id'], unique=False)
    op.create_index(op.f('ix_parts_article_alternative_other_article_id'), 'parts_article_alternative', ['other_article_id'], unique=False)
    op.create_index(op.f('ix_parts_article_alternative_tenant_id'), 'parts_article_alternative', ['tenant_id'], unique=False)
    op.add_column('parts_article', sa.Column('replaced_by_article_id', app.core.types.GUID(), nullable=True))
    op.add_column('parts_article', sa.Column('merged_into_article_id', app.core.types.GUID(), nullable=True))
    op.create_index(op.f('ix_parts_article_merged_into_article_id'), 'parts_article', ['merged_into_article_id'], unique=False)
    op.create_index(op.f('ix_parts_article_replaced_by_article_id'), 'parts_article', ['replaced_by_article_id'], unique=False)
    op.create_foreign_key('fk_parts_article_replaced_by', 'parts_article', 'parts_article', ['replaced_by_article_id', 'tenant_id'], ['id', 'tenant_id'], ondelete='RESTRICT')
    op.create_foreign_key('fk_parts_article_merged_into', 'parts_article', 'parts_article', ['merged_into_article_id', 'tenant_id'], ['id', 'tenant_id'], ondelete='RESTRICT')
    op.create_check_constraint('ck_parts_article_not_its_own_successor', 'parts_article', 'replaced_by_article_id <> id')
    op.create_check_constraint('ck_parts_article_not_merged_into_itself', 'parts_article', 'merged_into_article_id <> id')
    op.create_check_constraint(
        'ck_parts_article_merged_inactive', 'parts_article', 'merged_into_article_id IS NULL OR is_active = false'
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint('ck_parts_article_merged_inactive', 'parts_article', type_='check')
    op.drop_constraint('ck_parts_article_not_merged_into_itself', 'parts_article', type_='check')
    op.drop_constraint('ck_parts_article_not_its_own_successor', 'parts_article', type_='check')
    op.drop_constraint('fk_parts_article_merged_into', 'parts_article', type_='foreignkey')
    op.drop_constraint('fk_parts_article_replaced_by', 'parts_article', type_='foreignkey')
    op.drop_index(op.f('ix_parts_article_replaced_by_article_id'), table_name='parts_article')
    op.drop_index(op.f('ix_parts_article_merged_into_article_id'), table_name='parts_article')
    op.drop_column('parts_article', 'merged_into_article_id')
    op.drop_column('parts_article', 'replaced_by_article_id')
    op.drop_index(op.f('ix_parts_article_alternative_tenant_id'), table_name='parts_article_alternative')
    op.drop_index(op.f('ix_parts_article_alternative_other_article_id'), table_name='parts_article_alternative')
    op.drop_index(op.f('ix_parts_article_alternative_article_id'), table_name='parts_article_alternative')
    op.drop_table('parts_article_alternative')
