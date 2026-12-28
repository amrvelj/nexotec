"""The trial route's bodies (KAN-1777); removed with the trial."""

import datetime as dt
import enum
import uuid
from typing import Literal

from pydantic import Field

from app.core.schemas import CamelModel

TrialStep = Literal["1", "2", "3", "4", "5"]


class HandoverTrialPart(enum.StrEnum):
    ENTRIES = "entries"
    BUYER_SIGNATURE = "buyer-signature"
    SELLER_SIGNATURE = "seller-signature"
    PHOTO_1 = "photo-1"
    PHOTO_2 = "photo-2"
    PHOTO_3 = "photo-3"
    PHOTO_4 = "photo-4"
    PHOTO_5 = "photo-5"
    PHOTO_6 = "photo-6"


# A part travels in pieces of at most 1 MB, «photo-1.0» to «photo-1.9»: ten make the 10 MB a photo may
# have. Whole, one such photo would take about 180 MB of the server's memory (measured, KAN-1777).
PIECE_PATTERN = rf"^({'|'.join(HandoverTrialPart)})\.[0-9]$"


class HandoverTrialReport(CamelModel):
    """What the phone says about itself and the sample. No free text."""

    # The browser's own identification line: its name and version.
    browser: str = Field(max_length=400)
    # Opened from the home screen rather than in a browser tab.
    installed: bool
    # Whether the browser granted lasting storage when the sample was saved.
    persisted: bool | None
    # Null with no sample left on the phone: then the report says just that.
    saved_at: dt.datetime | None
    # What started the sending: the button, the connection coming back while the page was open,
    # the page coming back into view, or the page being opened.
    sent_by: Literal["button", "online", "visible", "start"] | None
    # False once the page was closed and opened again between saving and sending.
    saved_in_this_load: bool
    # When the page was opened on this phone, the latest thirty.
    openings: list[dt.datetime] = Field(max_length=30)
    # Parts whose bytes no longer have the hashes taken when they were saved.
    damaged_parts: list[HandoverTrialPart] = Field(max_length=len(HandoverTrialPart))
    # The five steps' «ja» (true) or «nein» (false).
    steps: dict[TrialStep, bool]


class HandoverTrialSampleWrite(CamelModel):
    id: uuid.UUID
    report: HandoverTrialReport


class HandoverTrialReceipt(CamelModel):
    received_at: dt.datetime | None
    piece_count: int
    # SHA-256 over the sorted «piece:sha256» lines; the phone builds the same one.
    hash: str
    # The caller's samples on the server: a sample sent twice counts once.
    sample_count: int
