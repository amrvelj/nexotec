import datetime as dt
import uuid

from sqlalchemy import JSON, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.append_only import refuse_changes_on
from app.core.base import PrimaryKeyMixin, utcnow
from app.core.types import GUID, UTCDateTime
from app.db import Base

# ADR-276, ADR-364 (KAN-1012): the one door the database opens on the audit log, for ADR-121's rewrite.
AUDIT_REDACTION_DOOR = "audit_redaction"


class AuditEvent(PrimaryKeyMixin, Base):
    """Append-only audit trail (spec cross-cutting #7). Rows are never
    deleted after insert, and never updated — with one exception (ADR-121,
    KAN-564): a retention purge blanks the personal values of the entity it
    deletes in that entity's own rows, through `app.core.audit.redact_audit_values`
    alone, which leaves every other column as written and records itself.

    The database holds the rule too (ADR-276, ADR-364, KAN-1012): it refuses every DELETE and every
    UPDATE, except an UPDATE of `before`/`after` while `redact_audit_values` holds the door
    `AUDIT_REDACTION_DOOR` open.
    """

    __tablename__ = "audit_event"
    __table_args__ = (
        # The composite entity lookup the initial migration created
        # (c0a737bad71f), next to the single-column indexes below (KAN-170).
        Index("ix_audit_event_entity_type_entity_id", "entity_type", "entity_id"),
        # KAN-231: the per-user plate-read limit counts this user's recent
        # plate reads on every plate read. Partial, so it covers only those
        # rows and costs nothing on every other audit write.
        Index(
            "ix_audit_event_plate_read_actor_created",
            "actor_id",
            "created_at",
            postgresql_where=text("entity_type = 'vehicle_plate_history'"),
        ),
    )

    entity_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    # KAN-722: the Betrieb the write was made in — owner: platform
    # (dealership.id), a plain GUID as for tenant_id. `tenant_id` says whose
    # record it is; for a group-owned contact that is the group, so this is
    # what attributes a History entry to one Betrieb
    # (`app.core.audit_attribution`). NULL on rows written before KAN-722
    # and on writes no Betrieb made (a consumer, a system job).
    acting_dealership_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)


refuse_changes_on(AuditEvent.__table__, updatable_columns=("before", "after"), door=AUDIT_REDACTION_DOOR)  # type: ignore[arg-type]
