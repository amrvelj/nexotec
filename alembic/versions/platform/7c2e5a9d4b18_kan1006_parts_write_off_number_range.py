"""KAN-1006 PR-2: the number range «Abschreibung» for a part written off

Slice 2, section 5 and check 206: a write-off carries a number from the Betrieb's own range,
proposed like its other ranges (seed `AS-{year}-{counter:5}`, owned by the module Aftersales).
The document type's CHECK widens, and every existing dealer Betrieb (never the platform tenant,
KAN-221) gets its range unfrozen, as the
first eleven were seeded (the seed a literal here, ADR-133; `test_number_ranges.py` holds it equal
to the service's). Downgrade removes the unfrozen rows and narrows the CHECK again; a range that has
handed out a number stops it — said here, since a downgrade cannot keep a write-off's number.

Revision ID: 7c2e5a9d4b18
Revises: 3fa9e1ae621d
Create Date: 2026-12-12 23:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.core.enum_type import enum_check_condition, enum_check_name

revision: str = "7c2e5a9d4b18"
down_revision: str | Sequence[str] | None = "3fa9e1ae621d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# NumberRangeDocumentType's values on the day of this revision (ADR-133: literals, never the enum).
_BEFORE = [
    "offer",
    "order_confirmation",
    "sales_contract",
    "purchase_contract",
    "invoice",
    "credit_note",
    "dunning",
    "service_order",
    "parts_order",
    "workshop_job",
    "stock_number",
]
_AFTER = [*_BEFORE, "parts_write_off"]
_CHECK = enum_check_name("number_range", "document_type")
# The seed of the new range (the service's `SEEDS`, as of this revision).
_SEEDS = (("parts_write_off", "AS-{year}-{counter:5}", True),)
_SEED_SQL = """
INSERT INTO number_range (
    id, tenant_id, document_type, pattern, start_value, yearly_reset, last_value, last_year, frozen_at,
    version, created_at, updated_at, created_by, updated_by
)
SELECT gen_random_uuid(), d.id, :document_type, :pattern, 1, :yearly_reset, NULL, NULL, NULL, 1, now(), now(), NULL, NULL
FROM dealership d
WHERE d.kind <> 'platform'
  AND NOT EXISTS (SELECT 1 FROM number_range r WHERE r.tenant_id = d.id AND r.document_type = :document_type)
"""


def upgrade() -> None:
    op.drop_constraint(_CHECK, "number_range", type_="check")
    op.create_check_constraint(_CHECK, "number_range", enum_check_condition("document_type", _AFTER))
    for document_type, pattern, yearly_reset in _SEEDS:
        op.execute(
            sa.text(_SEED_SQL).bindparams(document_type=document_type, pattern=pattern, yearly_reset=yearly_reset)
        )


def downgrade() -> None:
    op.execute("DELETE FROM number_range WHERE document_type = 'parts_write_off' AND frozen_at IS NULL")
    op.drop_constraint(_CHECK, "number_range", type_="check")
    op.create_check_constraint(_CHECK, "number_range", enum_check_condition("document_type", _BEFORE))
