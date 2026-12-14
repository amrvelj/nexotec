"""KAN-1129 PR-2: drop the audit_event partial index that served the per-user plate-read limit

KAN-231 (a3d8f6c2e917) built `ix_audit_event_plate_read_actor_created` so the plate-read guard
could count a user's recent plate reads from audit_event. ADR-361 (Anto, 2026-12-11) supersedes
ADR-085: plate reads are neither limited nor audited, and KAN-1129 PR-1 (PR #572) deleted the
guard. Nothing reads by this index any more, and every audit write of a `vehicle_plate_history`
row still pays to maintain it.

The audit rows themselves stay: the log is append-only (ADR-276); only the index goes.

`audit_event` is large and nothing purges it, so the drop runs CONCURRENTLY in an autocommit block
(ADR-134; migrations.md) and never takes the ACCESS EXCLUSIVE lock a plain DROP INDEX would hold
over every audit write. `IF EXISTS` makes a rerun a no-op. The downgrade rebuilds it the same way,
after a DROP ... IF EXISTS so a rerun repairs an INVALID one.

Revision ID: 9e4c2a7b1f63
Revises: 7b3e91c4d2a6
Create Date: 2026-12-14 11:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9e4c2a7b1f63"
down_revision: str | Sequence[str] | None = "7b3e91c4d2a6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Written out rather than imported: a migration keeps the statements it ran.
_INDEX = "ix_audit_event_plate_read_actor_created"


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {_INDEX}")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {_INDEX}")
        op.execute(
            f"CREATE INDEX CONCURRENTLY {_INDEX} ON audit_event (actor_id, created_at) "
            "WHERE entity_type = 'vehicle_plate_history'"
        )
