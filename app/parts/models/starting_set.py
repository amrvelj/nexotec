"""The marker of a starting set copied into a Betrieb (KAN-963; rulings 196, 213 and 219;
checks 201 and 209; ADR-222's pattern).

When a Betrieb first holds Aftersales, Parts copies Nexotec's five units and seven article
groups into its lists (`services/starting_sets.py`). A row says one set's copy happened: one
per Betrieb and set, ever (`uq_parts_starting_set_tenant_set`). The copy checks it under the
Betrieb's master-data lock, so a redelivered fact, a later re-grant or a restatement copies
nothing again — and an entry the Betrieb renamed or removed never comes back. Each set has its
own row, so a Betrieb that got the units before the article groups existed gets the groups
from the same restated fact.

- `set_code`: which set (`units`, `article_groups`).
- `edition`: which version of the set was copied (the set's `EDITION`).
- `source_event_id`: the outbox message whose fact caused the copy (core's
  `outbox_message.id`; no foreign key — the outbox is pruned, the marker is kept). None for a
  copy no fact caused.

The row carries no actor: the copy is the system's; its audit row `starting_set_copied` says
which fact caused it.
"""

import datetime as dt
import uuid

from sqlalchemy import String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, utcnow
from app.core.text_collation import IDENTIFIER_TEXT
from app.core.types import GUID, UTCDateTime
from app.db import Base

EDITION_LENGTH = 16
SET_CODE_LENGTH = 32
# The units' set: every marker written before the article groups had a set of their own.
UNITS_SET_CODE = "units"


class StartingSet(PrimaryKeyMixin, Base):
    __tablename__ = "parts_starting_set"
    __table_args__ = (UniqueConstraint("tenant_id", "set_code", name="uq_parts_starting_set_tenant_set"),)

    # Leads the unique constraint, so not the mixin's plain index.
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), nullable=False, comment="Owned by the platform context (Dealership.id). No DB-level FK."
    )
    # Named by every writer (no default: a marker that forgot its set must not claim the units').
    set_code: Mapped[str] = mapped_column(String(SET_CODE_LENGTH), nullable=False, info=IDENTIFIER_TEXT)
    edition: Mapped[str] = mapped_column(String(EDITION_LENGTH), nullable=False, info=IDENTIFIER_TEXT)
    copied_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    source_event_id: Mapped[uuid.UUID | None] = mapped_column(
        GUID(), nullable=True, comment="core's outbox_message.id of the fact that caused the copy. No DB-level FK."
    )
