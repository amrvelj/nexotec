"""KAN-1390 (AS6-02): departments on resources, «nur zusammen», the parking
place, the reasons of a block

Slice 6, section 3.2 (rulings 286, 293; ADR-518):

- `planning_resource_department`: the workshop departments (the shared core's
  fixed list: workshop, body_shop, paint_shop) a person or a workplace belongs
  to, one row each. Every resource that exists gets «Werkstatt» — what the
  slice ships when nobody said otherwise (section 5).
- `planning_resource.is_parking_place`: a workplace where a car only stands;
  false for every existing row, and always false for a person.
- `planning_technician_type.only_with_trained_person`: «nur zusammen mit einer
  ausgebildeten Person»; false for every existing type (nobody is held back).
- `planning_booking.block_reason`: «Abwesend», «Schule», «Kurs», «Sonstiges»
  on a block, null on every other kind. Every existing block gets «Sonstiges»
  (`other`) and keeps its note: nobody said why it was made.

The enum CHECK on the added column and the shape CHECKs are written by hand
(autogenerate does not compare CHECKs). The data steps are plain SQL over
planning's own tables, no row read in Python, so they render offline too.

Revision ID: c866f6b2d508
Revises: 8fb1233779c7
Create Date: 2026-12-28 15:18:04.395525

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

import app.core.types
from app.core.enum_type import enum_check_condition, enum_check_name

# revision identifiers, used by Alembic.
revision: str = 'c866f6b2d508'
down_revision: Union[str, Sequence[str], None] = '8fb1233779c7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DEPARTMENTS = ['workshop', 'body_shop', 'paint_shop']
_BLOCK_REASONS = ['absent', 'school', 'course', 'other']
_BLOCK_REASON_ENUM = enum_check_name('planning_booking', 'block_reason')


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('planning_resource_department',
    sa.Column('resource_id', app.core.types.GUID(), nullable=False),
    sa.Column('department', sa.String(length=16), nullable=False),
    sa.Column('id', app.core.types.GUID(), nullable=False),
    sa.Column('tenant_id', app.core.types.GUID(), nullable=False, comment='Owned by the platform context (Dealership.id). No DB-level FK.'),
    sa.CheckConstraint(enum_check_condition('department', _DEPARTMENTS), name=enum_check_name('planning_resource_department', 'department')),
    sa.ForeignKeyConstraint(['resource_id', 'tenant_id'], ['planning_resource.id', 'planning_resource.tenant_id'], name='fk_planning_resource_department_resource_tenant'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('resource_id', 'department', name='uq_planning_resource_department_resource_department')
    )
    op.create_index(op.f('ix_planning_resource_department_tenant_id'), 'planning_resource_department', ['tenant_id'], unique=False)
    # Every resource so far is «Werkstatt» (slice 6, section 5).
    op.execute(
        "INSERT INTO planning_resource_department (id, tenant_id, resource_id, department) "
        "SELECT gen_random_uuid(), tenant_id, id, 'workshop' FROM planning_resource"
    )

    op.add_column('planning_resource', sa.Column('is_parking_place', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.create_check_constraint(
        'ck_planning_resource_parking_place', 'planning_resource', "kind = 'workplace' OR is_parking_place = false"
    )
    op.add_column('planning_technician_type', sa.Column('only_with_trained_person', sa.Boolean(), server_default=sa.text('false'), nullable=False))

    op.add_column('planning_booking', sa.Column('block_reason', sa.String(length=16), nullable=True))
    # A block made before the reason existed: «Sonstiges», its note kept.
    op.execute("UPDATE planning_booking SET block_reason = 'other' WHERE kind = 'block'")
    op.create_check_constraint(_BLOCK_REASON_ENUM, 'planning_booking', enum_check_condition('block_reason', _BLOCK_REASONS))
    op.create_check_constraint(
        'ck_planning_booking_block_reason', 'planning_booking', "(kind = 'block') = (block_reason IS NOT NULL)"
    )


def downgrade() -> None:
    """Downgrade schema."""
    # The reasons, the marks and the departments have no place before this revision: they go.
    op.drop_constraint('ck_planning_booking_block_reason', 'planning_booking', type_='check')
    op.drop_constraint(_BLOCK_REASON_ENUM, 'planning_booking', type_='check')
    op.drop_column('planning_booking', 'block_reason')
    op.drop_column('planning_technician_type', 'only_with_trained_person')
    op.drop_constraint('ck_planning_resource_parking_place', 'planning_resource', type_='check')
    op.drop_column('planning_resource', 'is_parking_place')
    op.drop_index(op.f('ix_planning_resource_department_tenant_id'), table_name='planning_resource_department')
    op.drop_table('planning_resource_department')
