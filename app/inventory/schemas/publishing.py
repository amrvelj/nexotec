import datetime as dt
import uuid

from pydantic import Field

from app.core.i18n import SwissLanguage
from app.core.schemas import CamelModel
from app.inventory.models.stock_item_publishing import MarketplaceChannel, PublishingState, TransmissionStatus


class BlockingCondition(CamelModel):
    """`field` is the marketplace's OWN field name (never inventory's own
    internal name) — computed and named before send, per ADR-062."""

    field: str
    message: str
    # KAN-225: a stable code the SPA renders in the dealer's words, when the
    # refusal is not a marketplace field (the website's publishing-profile
    # items, `publishingValidation.<code>`; `message` then carries only the
    # location's name, if any), or when one field has more than one reason
    # (KAN-1665: «Aufbau» with `body_style_not_worded`, a body the channel
    # cannot word).
    code: str | None = None


class ListingCheck(CamelModel):
    """KAN-1265 PR 5: one condition the listing needs, met or not — the car
    page's ✓/✗ chip. `field` (and `code`) are the BlockingCondition's own
    keys; the unmet checks are exactly the read's `blocking_conditions`, in
    the same order."""

    field: str
    met: bool
    code: str | None = None


class ListingTextUpdate(CamelModel):
    zusatztitel: str | None = None
    bemerkungen: str | None = None
    zustandsbeschreibung: str | None = None
    haendlerbemerkungen: str | None = None
    youtube_url: str | None = None
    pdf_document_ref: str | None = None


class PublishingRead(CamelModel):
    # KAN-1285: None while the channel has no row yet — the GET writes
    # nothing, and the row (with its id) is created by the first write.
    id: uuid.UUID | None
    stock_item_id: uuid.UUID
    channel: MarketplaceChannel
    state: PublishingState
    zusatztitel: str | None
    bemerkungen: str | None
    zustandsbeschreibung: str | None
    haendlerbemerkungen: str | None
    youtube_url: str | None
    pdf_document_ref: str | None
    last_published_at: dt.datetime | None
    transmission_status: TransmissionStatus
    last_transmission_error: str | None
    last_attempted_at: dt.datetime | None
    blocking_conditions: list[BlockingCondition] = Field(default_factory=list)
    listing_checks: list[ListingCheck] = Field(default_factory=list)
    version: int


class WebsiteListingRead(CamelModel):
    stock_item_id: uuid.UUID
    is_listed: bool
    listed_at: dt.datetime | None
    unlisted_at: dt.datetime | None
    blocking_conditions: list[BlockingCondition] = Field(default_factory=list)
    listing_checks: list[ListingCheck] = Field(default_factory=list)
    version: int


class UnpublishRequest(CamelModel):
    confirm: bool


class EquipmentRead(CamelModel):
    """§ ADR-062 — the vehicle's equipment as the publishing tab reads it
    (owned and edited in app.vehicle). Declared so schema.d.ts carries
    the type rather than the frontend hand-writing one (KAN-35)."""

    ausstattung_codes: list[str]
    extras: list[str]
    eigenschaften: list[str]
    provider_ausstattung: dict[str, str]


class MediaRead(CamelModel):
    id: uuid.UUID
    position: int
    url: str


class AddMediaRequest(CamelModel):
    # KAN-1624: the column's length (stock_item_media.url, String(1000)): one more is 422, not a database failure.
    url: str = Field(max_length=1000)


class ReorderMediaRequest(CamelModel):
    ordered_media_ids: list[uuid.UUID]


class ListingTextSuggestionRequest(CamelModel):
    """KAN-227 «Text vorschlagen». `language`: the listing's language; left
    out, the Betrieb's correspondence language."""

    language: SwissLanguage | None = None


class ListingTextSuggestionRead(CamelModel):
    """A suggestion only: nothing was stored or published. The user takes it
    into the description and edits it."""

    text: str
    language: SwissLanguage
    # Whether the Betrieb's own adaptation of the prompt was used.
    prompt_adapted: bool
    provider_name: str
