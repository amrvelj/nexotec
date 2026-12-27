"""The number on a draft offer's document (KAN-1695, ADR-NEW-1695).

A draft offer has no number, and the document the seller checks before «Offerte generieren» is the one
that is kept. So its content holds `NUMBER_AT_PRINT` where the number stands, and the number is filled in
when the document is printed, as the watermark is: without one the title says «Offerte» and a standard
text's `{{document.number}}` that the number follows.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.i18n import SwissLanguage
from app.platform.public import ContentDefinition, ParagraphBlock
from app.sales.i18n import t
from app.sales.models.document import SalesDocument
from app.sales.models.offer import OfferStatus, SalesOffer

# Where a draft's document will name its offer's number; `with_offer_number` fills it.
NUMBER_AT_PRINT = "{{offer.number}}"


def offer_at_print(db: Session, document: SalesDocument) -> tuple[bool, str | None]:
    """Whether the document's offer is a draft, and its number, read when the document is printed:
    the same document prints clean (KAN-206) and with its number (KAN-1695) once the offer is
    generated. A contract's document is never a draft and always has its number."""

    row = db.execute(
        select(SalesOffer.status, SalesOffer.offer_number).where(
            SalesOffer.id == document.owner_id, SalesOffer.tenant_id == document.tenant_id
        )
    ).one_or_none()
    return (row.status == OfferStatus.DRAFT, row.offer_number) if row is not None else (False, None)


def with_offer_number(content: ContentDefinition, *, language: SwissLanguage, number: str | None) -> ContentDefinition:
    """`content` with the offer's number where a draft's document left it open; without a number yet,
    the title names none and a standard text says that it follows. Only the title and the standard
    texts (introduction, footer) can hold the mark."""

    open_title = t(language, "offer.title", number=NUMBER_AT_PRINT)
    title = t(language, "offer.titleWithoutNumber") if number is None and content.title == open_title else content.title
    in_text = number if number is not None else t(language, "offer.numberFollows")

    def filled(text: str) -> str:
        return text.replace(NUMBER_AT_PRINT, in_text)

    return content.model_copy(
        update={
            "title": filled(title),
            "footer_text": filled(content.footer_text) if content.footer_text is not None else None,
            "blocks": [
                block.model_copy(update={"text": filled(block.text)}) if isinstance(block, ParagraphBlock) else block
                for block in content.blocks
            ],
        }
    )
