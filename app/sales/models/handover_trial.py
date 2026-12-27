"""SalesHandoverTrialSample (KAN-1777, HO-14; ADR-408 (f)): what the server keeps of one sample
handover sent by the trial page `/handover-trial`.

A trial, not a feature: it finds out whether a phone's browser keeps an unsent handover. The
sample is fixed text, drawn lines and test photos; none of it is stored, only each piece's SHA-256
(`pieces`) and what the phone reported about itself (`report`). A row lives seven days. The table
goes with the ticket's last PR.
"""

import datetime as dt
from typing import Any

from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base import PrimaryKeyMixin, TenantScopedMixin, TimestampMixin
from app.core.types import UTCDateTime
from app.db import Base


class SalesHandoverTrialSample(PrimaryKeyMixin, TenantScopedMixin, TimestampMixin, Base):
    """`id` is the one the phone gave the sample; `created_by` is the user it belongs to."""

    __tablename__ = "sales_handover_trial_sample"

    report: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    # piece name -> SHA-256 of the bytes received. The same piece again replaces its own entry.
    pieces: Mapped[dict[str, str]] = mapped_column(JSON, nullable=False)
    # When the last new piece arrived, by the server's clock.
    received_at: Mapped[dt.datetime | None] = mapped_column(UTCDateTime(), nullable=True)
