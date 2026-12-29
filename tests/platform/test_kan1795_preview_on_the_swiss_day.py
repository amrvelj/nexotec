"""KAN-1795: the sample paper of the document-template preview is dated on the Swiss day, the day it
would print, not the UTC clock's (late in the evening the two differ)."""

import datetime as dt

from app.core.i18n import SwissLanguage
from app.platform.documents.services import document_template_preview as preview

_LATE_EVENING_UTC = dt.datetime(2026, 12, 31, 23, 30, tzinfo=dt.UTC)  # already 1 January in Switzerland


def _metadata(document: preview.PreviewDocument) -> list[str]:
    content = preview.sample_content(document, language=SwissLanguage.DE, signer_user_id=None)
    return [row.value for row in content.metadata]


def test_the_sample_offer_and_invoice_are_dated_on_the_swiss_day(monkeypatch):
    monkeypatch.setattr(preview, "utcnow", lambda: _LATE_EVENING_UTC)

    assert _metadata(preview.PreviewDocument.OFFER) == ["01.01.2027"]
    assert _metadata(preview.PreviewDocument.INVOICE) == ["01.01.2027", "31.01.2027"]
