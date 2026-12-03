"""KAN-920: the stock list's `landedCost` column leaves stored grid state

ADR-PH920 retires the stock item's single landed-cost figure (the inventory
chain's `5080210c58cf` turns it into Wagenbuch `landed_cost` lines), and with
it the stock list's `landedCost` column. `user_preference` holds a user's grid
layout and saved views for that list (`grid:inventory.stock.list`,
`views:inventory.stock.list`); a stored sort on the column would now be
refused by the list (422 `unknown_field`) and the stock list would not load.
So the column leaves every stored sort, filter and column layout of that list:
an entry naming it — an object whose `field`, `fieldId` or `id` is
`landedCost`, a string `landedCost` in a list, or a key `landedCost` — is
dropped; nothing else changes.

Downgrade is a no-op: what was dropped is not kept, and a layout or view
without the column is valid on the old schema too.

Revision ID: b7d2e4f6a920
Revises: 7a3e5c9b1d42
Create Date: 2026-12-03 12:00:00.000000

"""

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa

from alembic import context, op

# revision identifiers, used by Alembic.
revision: str = "b7d2e4f6a920"
down_revision: str | Sequence[str] | None = "7a3e5c9b1d42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Written out (ADR-133): a migration keeps the names it ran with.
_SCOPES = ("grid:inventory.stock.list", "views:inventory.stock.list")
_COLUMN = "landedCost"
_NAME_KEYS = ("field", "fieldId", "id")


def _names_column(node: Any) -> bool:
    if isinstance(node, str):
        return node == _COLUMN
    if isinstance(node, dict):
        return any(node.get(key) == _COLUMN for key in _NAME_KEYS)
    return False


def without_column(node: Any) -> Any:
    """`node` with every entry naming the retired column dropped."""

    if isinstance(node, dict):
        return {key: without_column(value) for key, value in node.items() if key != _COLUMN}
    if isinstance(node, list):
        return [without_column(item) for item in node if not _names_column(item)]
    return node


def upgrade() -> None:
    if context.is_offline_mode():
        op.execute("-- user_preference step skipped: it reads rows and needs a live database")
        return
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT user_id, scope, payload FROM user_preference WHERE scope IN :scopes").bindparams(
            sa.bindparam("scopes", expanding=True)
        ),
        {"scopes": list(_SCOPES)},
    ).all()
    for user_id, scope, payload in rows:
        document = json.loads(payload) if isinstance(payload, str) else payload
        cleaned = without_column(document)
        if cleaned != document:
            bind.execute(
                sa.text("UPDATE user_preference SET payload = :payload WHERE user_id = :user_id AND scope = :scope"),
                {"payload": json.dumps(cleaned), "user_id": user_id, "scope": scope},
            )


def downgrade() -> None:
    pass
