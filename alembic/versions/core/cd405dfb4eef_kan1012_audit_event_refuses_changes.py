"""KAN-1012: the audit log refuses changes in the database too

Anto's yes of 5.12.2026 (option A); ADR-276, ADR-121.

- `audit_event`: the database refuses every DELETE and every UPDATE (`app.core.append_only`,
  Postgres only), except an UPDATE of `before`/`after` while ADR-121's one rewrite,
  `app.core.audit.redact_audit_values`, holds the door `audit_redaction` open (a setting local
  to its transaction).
- No data changes: the rows stay as they are.

Downgrade: the refusal goes; the rule is the program's alone again.

Revision ID: cd405dfb4eef
Revises: 5e1c7a9d3b20
Create Date: 2026-12-13 16:30:36.643610

"""
from typing import Sequence, Union

from alembic import op

from app.core.append_only import allow_changes, refuse_changes

# revision identifiers, used by Alembic.
revision: str = 'cd405dfb4eef'
down_revision: Union[str, Sequence[str], None] = '5e1c7a9d3b20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    refuse_changes(op.get_bind(), 'audit_event', updatable_columns=('before', 'after'), door='audit_redaction')


def downgrade() -> None:
    """Downgrade schema."""
    allow_changes(op.get_bind(), 'audit_event')
