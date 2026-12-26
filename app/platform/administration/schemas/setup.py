"""Setup checklist and activation (KAN-214). The legal documents' schemas
are in `legal.py`."""

import datetime as dt
import uuid

from pydantic import Field

from app.core.schemas import CamelModel
from app.platform.identity.schemas.legal import LegalAcceptanceDue
from app.platform.organisation.models.dealership import DealershipStatus


class SetupChecklistItemRead(CamelModel):
    code: str = Field(
        description=(
            "The item: branding, vat_and_rounding, bank_account, number_ranges, …; a code with a dot is a "
            "setting's key (`<area>.<name>`), titled by the setting's label."
        )
    )
    complete: bool
    blocks: str | None = Field(
        description="What an incomplete item refuses once the Betrieb is active; null = nothing, and once active "
        "the daily job only notifies the managers."
    )
    link: str = Field(description="The SPA path that completes the item.")
    required_for_activation: bool = Field(
        description=(
            "KAN-1267 (ADR-380 (10)): true for what a document needs — vat_and_rounding, bank_account, "
            "number_ranges, labour_rates — which activation waits for; false for a reminder («Kann warten»), "
            "which never holds activation back."
        )
    )
    refuses_its_use: bool = Field(
        default=False,
        description=(
            "KAN-1267: an item whose absence makes its own area refuse the work that needs it, though `blocks` names "
            "no action — the checklist says so instead of «blocks nothing». Any kind of item: a setting whose «not "
            "set» refuses what reads it (the planner's grid and slot, P7), a platform item (labour_rates: a "
            "rate-priced position is refused without a rate) or an item another module contributes "
            "(parts_article_groups: the article dialog refuses without a group; planner_resources: the planner "
            "plans no work without a workplace)."
        ),
    )


class SetupChecklistRead(CamelModel):
    dealership_id: uuid.UUID
    status: DealershipStatus
    complete: bool = Field(description="Every item complete, reminders included.")
    ready_for_activation: bool = Field(
        description="Every item activation waits for is complete; reminders may be open (KAN-1267)."
    )
    items: list[SetupChecklistItemRead]
    # The legal step of activation: the current versions still to accept.
    legal_acceptance: LegalAcceptanceDue
    legal_documents_final: bool = Field(
        description="False in production while a current version is a draft: activation is refused."
    )
    may_activate: bool = Field(description="Every item activation waits for complete, both documents accepted, and the texts final enough.")
    number_ranges_confirmed_at: dt.datetime | None
    version: int = Field(description="The dealership's version — If-Match for the activation.")


class ActivationRead(CamelModel):
    dealership_id: uuid.UUID
    status: DealershipStatus
    activated_at: dt.datetime | None
    version: int
