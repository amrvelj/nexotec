"""KAN-1695: an offer takes its number when it is generated, and a draft can be removed

`sales_offer.offer_number` and `sales_deal.number` may be empty: a draft has no number until it is
generated or a contract is made from it. No row changes: a draft that already has a number keeps it.
`ck_sales_offer_open_has_number` keeps a sent offer from standing without one.

For the drafts removed 30 days after their last change:

- `sales_offer.edited_at`, when somebody last changed the offer. `updated_at` also moves when a label is
  refreshed or a stock price is flagged, which is no change of the draft. Filled from `updated_at`, so no
  draft counts as older than it is.
- `ix_sales_offer_drafts`, over the drafts only: the drafts a user started, and the ones that are due.
- the link from a copied offer to its source becomes empty when the source is removed.
- `sales_offer` refuses the DELETE of an offer that is no draft or that a contract was made from
  (`app/sales/models/offer.py`).
- `sales_offer_version` still refuses every UPDATE and DELETE, except the DELETE of a version whose offer
  is gone (`app/sales/models/version.py`), which by the line above was a draft.

The table is a Betrieb's own offers (small), so everything runs in the upgrade's transaction.

Downgrade: an offer without a number gets `D-` and the last 14 digits of its id, unique and no number of
any range, and its deal row the same; the next upgrade takes these away again, but from an offer that was
sent or made into a contract meanwhile. The rest goes back to what it was.

Revision ID: d5f2a8c03e71
Revises: b7d2e9f4c163
Create Date: 2026-12-27 23:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.core.types
from alembic import op
from app.core.append_only import refuse_changes

# revision identifiers, used by Alembic.
revision: str = "d5f2a8c03e71"
down_revision: str | Sequence[str] | None = "b7d2e9f4c163"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COPIED_FROM = "sales_offer_copied_from_offer_id_fkey"
_OPEN_HAS_NUMBER = "ck_sales_offer_open_has_number"
# An offer's stand-in number after a downgrade.
_STAND_IN = "'D-' || right(replace(id::text, '-', ''), 14)"

# As `app/sales/models/offer.py` installs them with the models' schema.
_REFUSE_DELETION = (
    (
        "CREATE OR REPLACE FUNCTION sales_offer_refuse_deletion() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
        "IF OLD.status = 'draft' AND NOT EXISTS (SELECT 1 FROM sales_contract WHERE offer_id = OLD.id) "
        "THEN RETURN OLD; END IF; "
        "RAISE EXCEPTION 'DELETE on sales_offer is refused: only a draft without a contract is removed (KAN-1695)' "
        "USING ERRCODE = '23001'; END $$"
    ),
    (
        "CREATE TRIGGER trg_sales_offer_refuse_deletion BEFORE DELETE ON sales_offer "
        "FOR EACH ROW EXECUTE FUNCTION sales_offer_refuse_deletion()"
    ),
)
# As `app/sales/models/version.py` does.
_REFUSE_WHILE_THE_OFFER_EXISTS = (
    "CREATE OR REPLACE FUNCTION sales_offer_version_refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
    "IF TG_OP = 'DELETE' AND NOT EXISTS (SELECT 1 FROM sales_offer WHERE id = OLD.offer_id) THEN RETURN OLD; END IF; "
    "RAISE EXCEPTION '% on sales_offer_version is refused: its rows are never changed (ADR-276)', TG_OP "
    "USING ERRCODE = '23001'; END $$"
)


def upgrade() -> None:
    op.alter_column("sales_offer", "offer_number", existing_type=sa.String(length=16), nullable=True)
    op.alter_column("sales_deal", "number", existing_type=sa.String(length=16), nullable=True)
    op.execute(
        f"UPDATE sales_offer SET offer_number = NULL WHERE offer_number = {_STAND_IN} AND status <> 'open' "
        "AND status_before_cancel IS DISTINCT FROM 'open' "
        "AND NOT EXISTS (SELECT 1 FROM sales_contract WHERE sales_contract.offer_id = sales_offer.id)"
    )
    op.execute(
        "UPDATE sales_deal SET number = NULL, offer_number = NULL FROM sales_offer "
        "WHERE sales_deal.offer_id = sales_offer.id AND sales_deal.entity_type = 'offer' "
        "AND sales_offer.offer_number IS NULL"
    )
    op.create_check_constraint(_OPEN_HAS_NUMBER, "sales_offer", "status <> 'open' OR offer_number IS NOT NULL")

    op.add_column("sales_offer", sa.Column("edited_at", app.core.types.UTCDateTime(timezone=True), nullable=True))
    op.execute("UPDATE sales_offer SET edited_at = updated_at")
    op.alter_column("sales_offer", "edited_at", nullable=False)
    op.create_index(
        "ix_sales_offer_drafts",
        "sales_offer",
        ["tenant_id", "created_by", "edited_at"],
        postgresql_where=sa.text("status = 'draft'"),
    )

    op.drop_constraint(_COPIED_FROM, "sales_offer", type_="foreignkey")
    op.create_foreign_key(
        _COPIED_FROM, "sales_offer", "sales_offer", ["copied_from_offer_id"], ["id"], ondelete="SET NULL"
    )
    for statement in _REFUSE_DELETION:
        op.execute(statement)
    op.execute(_REFUSE_WHILE_THE_OFFER_EXISTS)


def downgrade() -> None:
    refuse_changes(op.get_bind(), "sales_offer_version")
    op.execute("DROP TRIGGER IF EXISTS trg_sales_offer_refuse_deletion ON sales_offer")
    op.execute("DROP FUNCTION IF EXISTS sales_offer_refuse_deletion()")
    op.drop_constraint(_COPIED_FROM, "sales_offer", type_="foreignkey")
    op.create_foreign_key(_COPIED_FROM, "sales_offer", "sales_offer", ["copied_from_offer_id"], ["id"])
    op.drop_index("ix_sales_offer_drafts", table_name="sales_offer")
    op.drop_column("sales_offer", "edited_at")

    op.drop_constraint(_OPEN_HAS_NUMBER, "sales_offer", type_="check")
    op.execute(f"UPDATE sales_offer SET offer_number = {_STAND_IN} WHERE offer_number IS NULL")
    op.execute(
        "UPDATE sales_deal SET number = sales_offer.offer_number, offer_number = sales_offer.offer_number "
        "FROM sales_offer WHERE sales_deal.offer_id = sales_offer.id AND sales_deal.entity_type = 'offer' "
        "AND sales_deal.number IS NULL"
    )
    op.alter_column("sales_deal", "number", existing_type=sa.String(length=16), nullable=False)
    op.alter_column("sales_offer", "offer_number", existing_type=sa.String(length=16), nullable=False)
