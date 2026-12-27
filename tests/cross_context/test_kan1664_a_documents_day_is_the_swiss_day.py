"""KAN-1664: an offer or contract made after midnight in Switzerland, when the day in UTC is still
yesterday, carries one date: the day it prints is the day the message that sends it names, and the day
in its file name in the data export."""

import datetime as dt
import uuid

import pytest

from app.core import relative_dates
from app.core.export import ExportScope
from app.core.i18n import format_date_ch
from app.platform.documents.services.standard_text import install_platform_seeds
from app.platform.public import get_dealership_or_404
from app.sales.services import document as document_service
from app.sales.services import document_basics
from app.sales.services.data_export import SalesExporter
from tests.cross_context.test_kan217_send_route import _as, _contact, _dealer, _offer_document
from tests.identapi_support import make_user

NIGHTS = [
    pytest.param(dt.datetime(2026, 12, 26, 23, 30, tzinfo=dt.UTC), dt.date(2026, 12, 27), id="winter"),
    pytest.param(dt.datetime(2026, 7, 14, 23, 30, tzinfo=dt.UTC), dt.date(2026, 7, 15), id="summer"),
]


def _made_at(monkeypatch, moment: dt.datetime) -> None:
    """The document service's two clocks, the day it prints and the moment it keeps, stand at `moment`."""

    real = relative_dates.today_in_session_zone
    monkeypatch.setattr(document_basics, "today_in_session_zone", lambda now=None: real(now or moment))
    monkeypatch.setattr(document_service, "utcnow", lambda: moment)


@pytest.mark.parametrize(("moment", "day"), NIGHTS)
def test_the_paper_the_message_and_the_export_name_one_day(client, db_session, monkeypatch, moment, day):
    install_platform_seeds(db_session)
    db_session.commit()
    dealer: uuid.UUID = _dealer(client)
    author = make_user(db_session, tenant_id=dealer, email="lea@garage-muster.ch", first_name="Lea", last_name="Senderin")
    contact_id = _contact(client, author)
    _made_at(monkeypatch, moment)
    document = _offer_document(db_session, tenant_id=dealer, contact_id=contact_id)

    assert document.rendered_at == moment
    assert {row["label"]: row["value"] for row in document.content_definition["metadata"]}["Datum"] == format_date_ch(day)

    response = client.get(f"/v1/sales/documents/{document.id}/send-options", headers=_as(author))
    assert response.status_code == 200, response.text
    [text] = [option["text"] for option in response.json()["channels"] if option["channel"] == "email"]
    assert f"vom {format_date_ch(day)}" in text

    scope = ExportScope(dealership_id=dealer, group_id=get_dealership_or_404(db_session, dealer).dealer_group_id)
    [exported] = SalesExporter().documents(db_session, scope)
    assert exported.path == f"documents/sales/offer-O-2026-000217-v1-{day.isoformat()}.pdf"
    assert exported.issued_at == moment  # the moment itself, with its zone, in the archive's index
