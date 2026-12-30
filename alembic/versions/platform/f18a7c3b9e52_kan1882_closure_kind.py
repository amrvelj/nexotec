"""the kind of a closure (KAN-1882)

`location_closure` gains `kind` (`extra_free_day`, `company_holidays`), `day_part` (`whole`,
`morning`, `afternoon`) and `every_year`. Every closure there is becomes Betriebsferien, whole days:
it closed the house, and nobody was given a paid day by it.

Downgrade deletes the extra free days first. The code before this revision reads every row as a
closure of whole days and would shut the house on a free afternoon, and on the first year only of a
yearly day.

Revision ID: f18a7c3b9e52
Revises: b60d2f8e417a
Create Date: 2026-12-30 09:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f18a7c3b9e52"
down_revision: str | Sequence[str] | None = "b60d2f8e417a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CHECKS = {
    "ck_location_closure_kind_enum": "kind IN ('extra_free_day', 'company_holidays')",
    "ck_location_closure_day_part_enum": "day_part IN ('whole', 'morning', 'afternoon')",
    "ck_location_closure_company_holidays": "kind <> 'company_holidays' OR (day_part = 'whole' AND NOT every_year)",
    "ck_location_closure_single_day": "(day_part = 'whole' AND NOT every_year) OR starts_on = ends_on",
}


def upgrade() -> None:
    # The defaults fill the rows there are; the application names all three from then on.
    op.add_column(
        "location_closure", sa.Column("kind", sa.String(length=32), nullable=False, server_default="company_holidays")
    )
    op.add_column("location_closure", sa.Column("day_part", sa.String(length=16), nullable=False, server_default="whole"))
    op.add_column("location_closure", sa.Column("every_year", sa.Boolean(), nullable=False, server_default=sa.false()))
    for column in ("kind", "day_part", "every_year"):
        op.alter_column("location_closure", column, server_default=None)
    for name, condition in _CHECKS.items():
        op.create_check_constraint(name, "location_closure", condition)


def downgrade() -> None:
    op.execute("DELETE FROM location_closure WHERE kind = 'extra_free_day'")
    for name in _CHECKS:
        op.drop_constraint(name, "location_closure", type_="check")
    for column in ("every_year", "day_part", "kind"):
        op.drop_column("location_closure", column)
