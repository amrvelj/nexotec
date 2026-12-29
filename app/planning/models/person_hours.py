"""Planning's copy of a person's working hours, owned by worktime (ADR-522 (3), (4); KAN-1872).

One row per user and Betrieb, whether or not the user is a planner person yet: hours entered before
somebody joins the planner are then already there. `patterns` is what the fact
`worktime.pattern.changed` states, unchanged, so comparing it with the owner is plain equality
(`app/planning/reconciliation.py`); it is only ever read whole. An empty list, like no row, means
the hours are unknown; a pattern without days is a person who does not work.

`source_version` is the owner's version of the person: an older fact arriving late changes nothing.
The person's name is not copied: the planner shows the resource's. No actor columns: only the
consumer writes here.
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import JSON, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, utcnow
from app.core.types import GUID, UTCDateTime
from app.db import Base
from app.planning.models.tenancy import PlanningTenantMixin


class PersonHours(PrimaryKeyMixin, PlanningTenantMixin, Base):
    __tablename__ = "planning_person_hours"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_planning_person_hours_tenant_user"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (User.id). No DB-level FK."
    )
    source_version: Mapped[int] = mapped_column(Integer, nullable=False)
    patterns: Mapped[list[dict[str, Any]]] = mapped_column(JSON(), nullable=False)
    applied_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
