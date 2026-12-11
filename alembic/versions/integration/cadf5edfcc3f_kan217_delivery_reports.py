"""KAN-217 PR-8: the providers' delivery reports.

- `integration_message_delivery.status` gains `delivered`, `undelivered` and
  `read` (Anto, 2026-12-11, Q1 option 2: «Gelesen» on WhatsApp);
  `status_updated_at` (when a report last moved it) and `callback_token_hash`
  (the SHA-256 of an SMS's one-time status-callback token; unique where set);
  an index on (`connection_id`, `provider_message_id`) for a WhatsApp report's
  `wamid` lookup within its connection.
- `integration_secret_ref.slot` gains `app_secret` (the Meta App Secret that
  signs the webhook calls).
- `integration_provider.optional_secret_slots` (a slot a connection may hold
  but works without); `meta_whatsapp` gets `["app_secret"]` (Q2 option 1).
- `integration_connection.webhook_verify_token`; every existing
  `meta_whatsapp` connection gets a generated one (256 random bits), as a new
  one does at creation.

The downgrade refuses while a delivery holds a reported status or an
`app_secret` reference is held: it does not drop references to secret
material it cannot reach (KAN-550's rule), nor turn a reported delivery into
something it was not.

Revision ID: cadf5edfcc3f
Revises: 7b2e4d9a1c35
Create Date: 2026-12-11 15:00:00.000000

"""

import secrets
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

from app.core.enum_type import enum_check_condition, enum_check_name
from app.core.types import UTCDateTime

# revision identifiers, used by Alembic.
revision: str = "cadf5edfcc3f"
down_revision: str | Sequence[str] | None = "7b2e4d9a1c35"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DELIVERY = "integration_message_delivery"
_STATUS_CHECK = enum_check_name(_DELIVERY, "status")
_STATUSES_BEFORE = ["sent", "failed"]
_STATUSES_AFTER = ["sent", "failed", "delivered", "undelivered", "read"]

_SECRET_REF = "integration_secret_ref"
_SLOT_CHECK = enum_check_name(_SECRET_REF, "slot")
# The model's member order (`SecretSlot`).
_SLOTS_BEFORE = ["password", "client_secret", "refresh_token", "certificate", "api_key", "access_token"]
_SLOTS_AFTER = [*_SLOTS_BEFORE, "app_secret"]

_TOKEN_INDEX = "uq_integration_message_delivery_callback_token_hash"
_WAMID_INDEX = "ix_integration_message_delivery_connection_provider_message"

# The seed: the one provider with an optional slot.
_OPTIONAL_SLOTS = {"meta_whatsapp": ["app_secret"]}


def upgrade() -> None:
    op.drop_constraint(_STATUS_CHECK, _DELIVERY, type_="check")
    op.create_check_constraint(_STATUS_CHECK, _DELIVERY, enum_check_condition("status", _STATUSES_AFTER))
    op.add_column(_DELIVERY, sa.Column("status_updated_at", UTCDateTime(timezone=True), nullable=True))
    op.add_column(_DELIVERY, sa.Column("callback_token_hash", sa.String(length=64), nullable=True))
    op.create_index(
        _TOKEN_INDEX,
        _DELIVERY,
        ["callback_token_hash"],
        unique=True,
        postgresql_where=sa.text("callback_token_hash IS NOT NULL"),
        sqlite_where=sa.text("callback_token_hash IS NOT NULL"),
    )
    op.create_index(_WAMID_INDEX, _DELIVERY, ["connection_id", "provider_message_id"], unique=False)

    op.drop_constraint(_SLOT_CHECK, _SECRET_REF, type_="check")
    op.create_check_constraint(_SLOT_CHECK, _SECRET_REF, enum_check_condition("slot", _SLOTS_AFTER))

    op.add_column(
        "integration_provider",
        sa.Column("optional_secret_slots", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    provider = sa.table(
        "integration_provider", sa.column("provider_code", sa.String()), sa.column("optional_secret_slots", sa.JSON())
    )
    for code, slots in _OPTIONAL_SLOTS.items():
        op.execute(provider.update().where(provider.c.provider_code == code).values(optional_secret_slots=slots))

    op.add_column("integration_connection", sa.Column("webhook_verify_token", sa.String(length=64), nullable=True))
    if context.is_offline_mode():
        op.execute("-- KAN-217 verify tokens of existing meta_whatsapp connections skipped: it reads rows")
    else:
        bind = op.get_bind()
        ids = bind.execute(
            sa.text(
                "SELECT c.id FROM integration_connection c JOIN integration_provider p ON p.id = c.provider_id "
                "WHERE p.provider_code = 'meta_whatsapp' AND c.webhook_verify_token IS NULL"
            )
        ).scalars().all()
        for connection_id in ids:
            bind.execute(
                sa.text("UPDATE integration_connection SET webhook_verify_token = :token WHERE id = :id"),
                {"token": secrets.token_urlsafe(32), "id": connection_id},
            )


def downgrade() -> None:
    if context.is_offline_mode():
        op.execute("-- KAN-217 delivery reports check skipped: it reads rows and needs a live database")
    else:
        bind = op.get_bind()
        reported = bind.execute(
            sa.text(f"SELECT count(*) FROM {_DELIVERY} WHERE status IN ('delivered', 'undelivered', 'read')")
        ).scalar_one()
        app_secrets = bind.execute(
            sa.text(f"SELECT count(*) FROM {_SECRET_REF} WHERE slot = 'app_secret'")
        ).scalar_one()
        if reported or app_secrets:
            raise RuntimeError(
                f"{reported} delivery record(s) hold a reported status and {app_secrets} 'app_secret' secret "
                "reference(s) exist. Remove the App Secrets on the release still running (and export the reported "
                "deliveries, which are kept as long as their document), then downgrade again (KAN-217 PR-8)."
            )
    op.drop_column("integration_connection", "webhook_verify_token")
    op.drop_column("integration_provider", "optional_secret_slots")
    op.drop_constraint(_SLOT_CHECK, _SECRET_REF, type_="check")
    op.create_check_constraint(_SLOT_CHECK, _SECRET_REF, enum_check_condition("slot", _SLOTS_BEFORE))
    op.drop_index(_WAMID_INDEX, table_name=_DELIVERY)
    op.drop_index(_TOKEN_INDEX, table_name=_DELIVERY, postgresql_where=sa.text("callback_token_hash IS NOT NULL"))
    op.drop_column(_DELIVERY, "callback_token_hash")
    op.drop_column(_DELIVERY, "status_updated_at")
    op.drop_constraint(_STATUS_CHECK, _DELIVERY, type_="check")
    op.create_check_constraint(_STATUS_CHECK, _DELIVERY, enum_check_condition("status", _STATUSES_BEFORE))
