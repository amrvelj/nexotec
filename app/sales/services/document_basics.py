"""What every printed offer, contract and contract text starts from: the language it is written
in and the day it is printed. One definition for the documents (`document.py`) and the contract's
legal texts (`contract_terms.py`), which the contract's page shows without a document."""

import datetime as dt
import uuid

from sqlalchemy.orm import Session

from app.core.i18n import SwissLanguage, format_date_ch
from app.core.relative_dates import today_in_session_zone
from app.platform.public import get_dealership_default_correspondence_language


def document_language(db: Session, *, tenant_id: uuid.UUID, contact_language: str | None) -> SwissLanguage:
    """The language a document is printed in: the contact's correspondence
    language, else the Betrieb's own default for contacts (KAN-104 item 5,
    Anto 2026-11-03, decision 3 A; Contacts FR-13) — never a silent German."""

    if contact_language:
        return SwissLanguage(contact_language)
    return get_dealership_default_correspondence_language(db, tenant_id)


def printed_day(at: dt.datetime | None = None) -> str:
    """The day a document is generated, as a Swiss reader writes it: the
    calendar day in Switzerland, never the UTC one (yesterday until 01:00 or
    02:00). `at` is the moment it was generated, now unless given (KAN-955:
    a signing compares a print with the one made earlier)."""

    return format_date_ch(today_in_session_zone(at)[0])
