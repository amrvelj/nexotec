"""kan963 parts article group starting set and default (KAN-963; slice 2, rulings 213 and 219,
check 209; ADR-222's pattern)

- `parts_article_group` gains `seed_code` and `is_sample` — a group of Nexotec's starting set is
  a sample until the Betrieb changes or confirms it, as a unit is — `is_default`, the group a new
  article proposes, and `default_chosen`, set when the manager made it the default (a default
  that only happened gives way to the starting set's «Ersatzteile»). A partial unique index keeps
  one default per Betrieb at most; another keeps a seed code once per Betrieb. Three checks: a
  sample has a seed code, a sample carries no markup and no tick (ruling 219: Nexotec ships the
  names only), and only the default can be a chosen default.
- `parts_starting_set` gains `set_code`: one marker per Betrieb **and set**, so the article
  groups are copied once beside the units. Every marker written before is the units' (the
  column's server default during this upgrade, dropped after it: a marker names its set), so the
  unique key moves from the Betrieb to (Betrieb, set).

Seeds nothing: the groups are copied by the consumer of
`platform.module_entitlement.granted`, and Betriebe that held Aftersales before get them by
`scripts/restate_module_entitlements.py --module aftersales`.

The downgrade removes the article groups' markers before the old unique key on the Betrieb
comes back (only the units' marker fits it); the copied groups stay, as ordinary groups.

Revision ID: 56d084ca8ceb
Revises: e99643420ced
Create Date: 2026-12-06 12:34:00.056688

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '56d084ca8ceb'
down_revision: Union[str, Sequence[str], None] = 'e99643420ced'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('parts_article_group', sa.Column('seed_code', sa.String(length=64), nullable=True))
    op.add_column('parts_article_group', sa.Column('is_sample', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('parts_article_group', sa.Column('is_default', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('parts_article_group', sa.Column('default_chosen', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.create_index('uq_parts_article_group_tenant_default', 'parts_article_group', ['tenant_id'], unique=True, postgresql_where=sa.text('is_default'), sqlite_where=sa.text('is_default'))
    op.create_index('uq_parts_article_group_tenant_seed_code', 'parts_article_group', ['tenant_id', 'seed_code'], unique=True, postgresql_where=sa.text('seed_code IS NOT NULL'), sqlite_where=sa.text('seed_code IS NOT NULL'))
    op.create_check_constraint('ck_parts_article_group_sample_has_seed', 'parts_article_group', 'is_sample = false OR seed_code IS NOT NULL')
    op.create_check_constraint(
        'ck_parts_article_group_sample_has_no_figure',
        'parts_article_group',
        'is_sample = false OR (markup_percent IS NULL AND may_add_without_asking = false AND pairwise = false)',
    )
    op.create_check_constraint('ck_parts_article_group_chosen_is_default', 'parts_article_group', 'default_chosen = false OR is_default')
    # Every marker written before is the units'; the default fills them and goes.
    op.add_column('parts_starting_set', sa.Column('set_code', sa.String(length=32), server_default='units', nullable=False))
    op.alter_column('parts_starting_set', 'set_code', server_default=None)
    op.drop_constraint('uq_parts_starting_set_tenant_id', 'parts_starting_set', type_='unique')
    op.create_unique_constraint('uq_parts_starting_set_tenant_set', 'parts_starting_set', ['tenant_id', 'set_code'])


def downgrade() -> None:
    """Downgrade schema."""
    # Only the units' marker fits the old key on the Betrieb.
    op.execute("DELETE FROM parts_starting_set WHERE set_code <> 'units'")
    op.drop_constraint('uq_parts_starting_set_tenant_set', 'parts_starting_set', type_='unique')
    op.create_unique_constraint('uq_parts_starting_set_tenant_id', 'parts_starting_set', ['tenant_id'])
    op.drop_column('parts_starting_set', 'set_code')
    op.drop_constraint('ck_parts_article_group_chosen_is_default', 'parts_article_group', type_='check')
    op.drop_constraint('ck_parts_article_group_sample_has_no_figure', 'parts_article_group', type_='check')
    op.drop_constraint('ck_parts_article_group_sample_has_seed', 'parts_article_group', type_='check')
    op.drop_index('uq_parts_article_group_tenant_seed_code', table_name='parts_article_group', postgresql_where=sa.text('seed_code IS NOT NULL'), sqlite_where=sa.text('seed_code IS NOT NULL'))
    op.drop_index('uq_parts_article_group_tenant_default', table_name='parts_article_group', postgresql_where=sa.text('is_default'), sqlite_where=sa.text('is_default'))
    op.drop_column('parts_article_group', 'default_chosen')
    op.drop_column('parts_article_group', 'is_default')
    op.drop_column('parts_article_group', 'is_sample')
    op.drop_column('parts_article_group', 'seed_code')
