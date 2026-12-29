"""The due rows of `app/core/due_work.py` and the worker's heartbeat (KAN-1592, ADR-427).

Neither table carries `created_by` / `updated_by`: nothing a person does writes them — a caller's
transaction writes a due row on its own behalf, the worker the rest — so there is no actor to
reconcile (tests/architecture/test_actor_columns_reconciled.py).
"""

import datetime as dt
import enum
import uuid

from sqlalchemy import Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, utcnow
from app.core.enum_type import StoredEnum
from app.core.types import GUID, UTCDateTime
from app.db import Base


class DueState(str, enum.Enum):
    PENDING = "pending"
    DONE = "done"
    WITHDRAWN = "withdrawn"
    DEAD = "dead"


class DueWork(PrimaryKeyMixin, Base):
    """One piece of work that falls due at a moment (a reminder at 18:00 the day before, a message
    sent once an answer has waited 48 hours). Written by the owning context inside its own
    transaction (`schedule_due`), picked up by the worker once `next_attempt_at` has passed.

    `state`: pending → done (the handler returned), withdrawn (the caller took it back), dead (the
    last attempt failed: the dead-letter list, alarmed). A row is never deleted by the harness."""

    __tablename__ = "due_work"
    __table_args__ = (
        UniqueConstraint("handler_name", "key", name="uq_due_work_handler_name_key"),
        # The worker's one read: pending rows whose next attempt has come, oldest first.
        Index(
            "ix_due_work_pending_next_attempt_at",
            "next_attempt_at",
            postgresql_where=text("state = 'pending'"),
            sqlite_where=text("state = 'pending'"),
        ),
    )

    # The registered handler that does the work (`aftersales.appointment_reminder`).
    handler_name: Mapped[str] = mapped_column(String(120), nullable=False)
    # The caller's own key for the work, unique per handler: the same key scheduled again moves
    # the row, never adds a second one (`<order id>:reminder`).
    key: Mapped[str] = mapped_column(String(200), nullable=False)
    # The Betrieb the work is for (owner: platform, a plain id — no foreign key; rule 2); None for
    # work that belongs to no Betrieb.
    dealership_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    due_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    state: Mapped[DueState] = mapped_column(StoredEnum(DueState, length=16), nullable=False, default=DueState.PENDING)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # When the worker may try it next: `due_at` at first, later after a growing pause.
    next_attempt_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    done_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), default=utcnow, nullable=False)
    updated_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow, nullable=False)


class WorkerHeartbeat(PrimaryKeyMixin, Base):
    """The last moment a background process said it was alive, one row per process. Read by
    anyone who needs to know whether the worker runs in this environment (Nexotec's status page)."""

    __tablename__ = "worker_heartbeat"
    __table_args__ = (UniqueConstraint("process", name="uq_worker_heartbeat_process"),)

    process: Mapped[str] = mapped_column(String(60), nullable=False)
    beat_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False)
