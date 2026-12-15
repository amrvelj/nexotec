"""A reset of Nexotec's own test Betrieb, asked for by its Geschäftsführer (KAN-962 PR-7; ADR-310
as amended; Anto's D1 = A, 2026-12-05).

D1 = A: a reset deactivates the current «Claude Testgarage AG» and its users, renames it «Claude
Testgarage AG (archiviert, Datum)», and seeds a new Betrieb with the same three sign-ins; nothing is
deleted. Only the seed can seed a Betrieb (it runs at every staging deploy and holds the test users'
passwords), so a reset is asked for here and carried out at the seed's next run: the request is
this row, the archive stamps `archived_at` (`services/dealership_reset.py`).

One open request per Betrieb: asking again while one is open answers the open one.
"""

import datetime as dt
import uuid

from sqlalchemy import ForeignKey, Index, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, utcnow
from app.core.types import GUID, UTCDateTime
from app.db import Base


class TestDealershipReset(PrimaryKeyMixin, Base):
    __tablename__ = "test_dealership_reset"
    __table_args__ = (
        Index(
            "uq_test_dealership_reset_open",
            "dealership_id",
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
            sqlite_where=text("archived_at IS NULL"),
        ),
    )
    # Not a test class: pytest collects classes named Test* from the modules it imports.
    __test__ = False

    dealership_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("dealership.id"), nullable=False, comment="The test Betrieb to reset."
    )
    requested_at: Mapped[dt.datetime] = mapped_column(UTCDateTime(), nullable=False, default=utcnow)
    requested_by: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("user.id"), nullable=False, comment="Its Geschäftsführer, who asked for the reset."
    )
    archived_at: Mapped[dt.datetime | None] = mapped_column(
        UTCDateTime(), nullable=True, comment="When the seed archived the Betrieb; NULL while the request is open."
    )
