"""KAN-1592 (ADR-427): due rows picked up by the worker, and the worker's heartbeat

`due_work`: one row per piece of work that falls due at a moment, written by the owning context in
its own transaction and handled by the worker (`app/core/due_work.py`). `worker_heartbeat`: the
last moment the worker said it was alive, which Nexotec's status page reads.

Both tables are new and empty, so a plain CREATE INDEX holds no lock anyone waits for.

Revision ID: 8f3d1c6a2e57
Revises: 9e4c2a7b1f63
Create Date: 2026-12-29 15:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "8f3d1c6a2e57"
down_revision: str | Sequence[str] | None = "9e4c2a7b1f63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "due_work",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("handler_name", sa.String(length=120), nullable=False),
        sa.Column("key", sa.String(length=200), nullable=False),
        sa.Column("dealership_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("handler_name", "key", name="uq_due_work_handler_name_key"),
        sa.CheckConstraint(
            "\"state\" IN ('pending', 'done', 'withdrawn', 'dead')",
            name="ck_due_work_state_enum",
        ),
    )
    op.create_index(
        "ix_due_work_pending_next_attempt_at",
        "due_work",
        ["next_attempt_at"],
        postgresql_where=sa.text("state = 'pending'"),
    )
    op.create_table(
        "worker_heartbeat",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("process", sa.String(length=60), nullable=False),
        sa.Column("beat_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("process", name="uq_worker_heartbeat_process"),
    )


def downgrade() -> None:
    op.drop_table("worker_heartbeat")
    op.drop_index("ix_due_work_pending_next_attempt_at", table_name="due_work")
    op.drop_table("due_work")
