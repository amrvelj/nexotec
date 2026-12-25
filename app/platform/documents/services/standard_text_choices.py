"""The texts a user picks from (KAN-1329; ADR-NEW-1329a; PRD "Standard texts": «several
texts may exist for one slot; one is the default and the user picks another from a dropdown
when writing the document»).

`list_standard_text_choices` is the list behind such a dropdown: every text of one place the
Betrieb has switched on, each resolved as `render_standard_text(code=…)` would resolve it —
the language chain outside, dealership before seed inside — and rendered with the caller's
values. A module shows it, stores the picked `code` and prints that code; it never stores the
wording as the pick.

A text whose placeholder cannot be filled stays in the list with no wording (`text` None): the
user sees that it cannot print instead of the whole list failing for one line. The print of
that text still fails (A-RULE-4).
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.errors import UnprocessableEntityError
from app.core.i18n import SwissLanguage
from app.platform.documents.models.standard_text import StandardText, StandardTextAppliesTo, StandardTextSlot
from app.platform.documents.services import standard_text as library
from app.platform.documents.services.standard_text_placeholders import render_body
from app.platform.identity.models.standard_text_delegation import StandardTextCategory
from app.platform.organisation.services.dealership import get_dealership_or_404


@dataclass(frozen=True)
class StandardTextChoice:
    """One line of the dropdown, as plain values."""

    code: str
    # The name a user picks it by, per language that has one — the reader's UI language is the
    # client's to choose, the wording's (`language`) is the document's.
    titles: dict[SwissLanguage, str]
    text: str | None
    language: SwissLanguage
    # What prints while nobody picked: the text `render_standard_text` resolves without a code.
    is_default: bool
    # Nexotec's sample, not adapted by the Betrieb («Vorlage — bitte prüfen», FR-A-08).
    is_sample: bool


def list_standard_text_choices(
    db: Session,
    *,
    dealership_id: uuid.UUID,
    category: StandardTextCategory,
    applies_to: StandardTextAppliesTo,
    slot: StandardTextSlot,
    language: SwissLanguage,
    values: Mapping[str, str | None],
) -> list[StandardTextChoice]:
    """The Betrieb's own scope only, as the module's print without a location reads it."""

    target = library.require_target(category, applies_to)
    dealership = get_dealership_or_404(db, dealership_id)
    rows = db.scalars(
        select(StandardText).where(
            StandardText.category == category,
            StandardText.applies_to == applies_to,
            StandardText.slot == slot,
            StandardText.location_id.is_(None),
            or_(StandardText.dealership_id.is_(None), StandardText.dealership_id == dealership_id),
        )
    ).all()
    effective = {
        spoken: library.effective_rows(row for row in rows if row.language == spoken) for spoken in SwissLanguage
    }
    titles: dict[str, dict[SwissLanguage, str]] = {}
    for spoken, resolved in effective.items():
        for row in resolved:
            titles.setdefault(row.code, {})[spoken] = row.title

    chosen: dict[str, StandardText] = {}
    default: StandardText | None = None
    for spoken in library.language_chain(language, dealership.default_correspondence_language):
        for row in effective[spoken]:
            chosen.setdefault(row.code, row)
        default = default or library.default_row(effective[spoken])

    merged = {**values, **library.platform_values(dealership, None)}
    choices = []
    for row in sorted(chosen.values(), key=lambda row: (row.sort_order, row.code)):
        try:
            text = render_body(row.body, target=target, values=merged)
        except UnprocessableEntityError:
            text = None
        choices.append(
            StandardTextChoice(
                code=row.code,
                titles=titles[row.code],
                text=text,
                language=row.language,
                is_default=default is not None and row.code == default.code,
                is_sample=row.dealership_id is None,
            )
        )
    return choices
