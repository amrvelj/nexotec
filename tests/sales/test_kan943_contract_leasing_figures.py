"""KAN-943: a leasing offer's three figures — down payment, term and
kilometres per year — travel to the contract made from it, are edited on the
pending contract through the one `deal_editing` code (ADR-083) and are frozen
once it is confirmed; the contract document prints them in the contact's
language.

`sales.contract.confirmed`'s pricing snapshot carries them too (Anto,
2026-12-09, 1A); there is no leasing partner on the contract (2A)."""

import importlib.util
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select, update

from app.core.auth import AccessRole
from app.core.i18n import SwissLanguage
from app.core.outbox_model import OutboxMessage
from app.platform.public import KeyValueBlock
from app.sales.i18n import t
from app.sales.models.contract import FinancingKind, SalesContract
from app.sales.services.document import build_contract_content
from tests.postgres_only import POSTGRES_SQL
from tests.sales.test_sales_contract_edit import app_sessions_on_the_test_engine  # noqa: F401 - used by name
from tests.sales.test_sales_documents import _bare_contract
from tests.sales.test_sales_offer_contract_api import _bearer, _buyer, _create_dealership, _token

_LEASING = {"leasingDownPayment": "5000.00", "leasingTermMonths": 48, "leasingKmPerYear": 15000}


def _leasing_offer(client, token: str, **leasing) -> dict:
    buyer = _buyer(client, token)
    offer = client.post("/v1/sales/offers", headers=_bearer(token)).json()
    response = client.patch(
        f"/v1/sales/offers/{offer['id']}",
        json={
            "contactId": buyer["id"],
            "vehicleSource": "manual",
            "vehicleLabel": "Volkswagen ID.4 Pro",
            "manualVehicleCondition": "new",
            "manualBasePrice": "52000.00",
            **(leasing or _LEASING),
        },
        headers={**_bearer(token), "If-Match": str(offer["version"])},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _contract_from(client, token: str, offer: dict) -> dict:
    response = client.post("/v1/sales/contracts", json={"offerId": offer["id"]}, headers=_bearer(token))
    assert response.status_code == 201, response.text
    return response.json()


def _sales_token(client) -> str:
    return _token(role=AccessRole.SALES, tenant_id=uuid.UUID(_create_dealership(client)))


def test_a_contract_from_a_leasing_offer_carries_its_three_figures(client):
    token = _sales_token(client)
    contract = _contract_from(client, token, _leasing_offer(client, token))

    assert contract["financing"] == "leasing"
    assert Decimal(contract["leasingDownPayment"]) == Decimal("5000.00")
    assert contract["leasingTermMonths"] == 48
    assert contract["leasingKmPerYear"] == 15000

    fetched = client.get(f"/v1/sales/contracts/{contract['id']}", headers=_bearer(token)).json()
    assert (fetched["leasingTermMonths"], fetched["leasingKmPerYear"]) == (48, 15000)


def test_a_contract_from_a_cash_offer_has_no_leasing_figures(client):
    token = _sales_token(client)
    contract = _contract_from(client, token, _leasing_offer(client, token, leasingKmPerYear=None))

    assert contract["financing"] == "cash"
    assert contract["leasingDownPayment"] is None
    assert contract["leasingTermMonths"] is None
    assert contract["leasingKmPerYear"] is None


def test_the_pending_contract_edits_its_leasing_figures_with_if_match(client):
    token = _sales_token(client)
    contract = _contract_from(client, token, _leasing_offer(client, token))
    url = f"/v1/sales/contracts/{contract['id']}"

    assert client.patch(url, json={"leasingTermMonths": 36}, headers=_bearer(token)).status_code == 400

    patched = client.patch(
        url,
        json={"leasingDownPayment": "7500.00", "leasingTermMonths": 36, "leasingKmPerYear": 20000},
        headers={**_bearer(token), "If-Match": str(contract["version"])},
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert (Decimal(body["leasingDownPayment"]), body["leasingTermMonths"], body["leasingKmPerYear"]) == (
        Decimal("7500.00"),
        36,
        20000,
    )
    assert body["financing"] == "leasing"
    assert body["version"] == contract["version"] + 1
    # A leasing figure is no price input: the build-up stands as it was.
    assert body["grossPrice"] == contract["grossPrice"]

    # A stale version is the 409 every versioned write gives.
    stale = client.patch(
        url, json={"leasingTermMonths": 24}, headers={**_bearer(token), "If-Match": str(contract["version"])}
    )
    assert stale.status_code == 409, stale.text


def test_the_contract_takes_the_offers_bounds_for_its_leasing_figures(client):
    """One rule for both hosts: never a negative leasing figure (KAN-482)."""

    token = _sales_token(client)
    contract = _contract_from(client, token, _leasing_offer(client, token))

    for field, value in (("leasingDownPayment", "-1.00"), ("leasingTermMonths", -1), ("leasingKmPerYear", -1)):
        response = client.patch(
            f"/v1/sales/contracts/{contract['id']}",
            json={field: value},
            headers={**_bearer(token), "If-Match": str(contract["version"])},
        )
        assert response.status_code == 422, (field, response.text)


def test_removing_the_term_makes_the_pending_contract_a_cash_sale_and_setting_one_a_leasing_sale(client):
    """`financing` follows the figures by the rule `create_contract` applies:
    a deal with a leasing term is a leasing deal."""

    token = _sales_token(client)
    contract = _contract_from(client, token, _leasing_offer(client, token))
    url = f"/v1/sales/contracts/{contract['id']}"

    cash = client.patch(
        url, json={"leasingTermMonths": None}, headers={**_bearer(token), "If-Match": str(contract["version"])}
    )
    assert cash.status_code == 200, cash.text
    assert cash.json()["financing"] == "cash"

    leasing = client.patch(
        url, json={"leasingTermMonths": 60}, headers={**_bearer(token), "If-Match": str(cash.json()["version"])}
    )
    assert leasing.json()["financing"] == "leasing"


@pytest.mark.usefixtures("app_sessions_on_the_test_engine")
def test_a_confirmed_contract_freezes_its_leasing_figures(client):
    token = _sales_token(client)
    contract = _contract_from(client, token, _leasing_offer(client, token))
    confirmed = client.post(
        f"/v1/sales/contracts/{contract['id']}/confirm",
        headers={**_bearer(token), "If-Match": str(contract["version"])},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["leasingTermMonths"] == 48

    refused = client.patch(
        f"/v1/sales/contracts/{contract['id']}",
        json={"leasingTermMonths": 12},
        headers={**_bearer(token), "If-Match": str(confirmed.json()["version"])},
    )

    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"]["reason"] == "contract_not_pending"
    after = client.get(f"/v1/sales/contracts/{contract['id']}", headers=_bearer(token)).json()
    assert after["leasingTermMonths"] == 48


@pytest.mark.usefixtures("app_sessions_on_the_test_engine")
@pytest.mark.parametrize("leasing", ["leasing", "cash", "cash_with_figures"])
def test_the_confirmed_snapshot_carries_the_leasing_figures(client, db_session, leasing):
    """KAN-943 (Anto, 2026-12-09, 1A): the figures freeze into the confirmed
    contract's pricing snapshot; a cash sale carries the keys as null — also one
    that still holds a down payment and kilometres without a term, which its
    document does not print and nobody signed (review of KAN-943)."""

    token = _sales_token(client)
    offer = {
        "leasing": lambda: _leasing_offer(client, token),
        "cash": lambda: _leasing_offer(client, token, leasingTermMonths=None),
        "cash_with_figures": lambda: _leasing_offer(
            client, token, leasingDownPayment="5000.00", leasingKmPerYear=15000, leasingTermMonths=None
        ),
    }[leasing]()
    contract = _contract_from(client, token, offer)
    confirmed = client.post(
        f"/v1/sales/contracts/{contract['id']}/confirm",
        headers={**_bearer(token), "If-Match": str(contract["version"])},
    )
    assert confirmed.status_code == 200, confirmed.text

    message = db_session.scalars(
        select(OutboxMessage).where(
            OutboxMessage.aggregate_id == uuid.UUID(contract["id"]),
            OutboxMessage.event_type == "sales.contract.confirmed",
        )
    ).one()
    snapshot = message.payload["pricingSnapshot"]
    figures = {key: snapshot[key] for key in ("leasingDownPayment", "leasingTermMonths", "leasingKmPerYear")}
    if leasing == "leasing":
        assert figures == {"leasingDownPayment": "5000.00", "leasingTermMonths": 48, "leasingKmPerYear": 15000}
    else:
        assert figures == {"leasingDownPayment": None, "leasingTermMonths": None, "leasingKmPerYear": None}


# --- the contract document ---------------------------------------------------


_EXPECTED = {
    SwissLanguage.DE: (
        "Leasing",
        "Anzahlung",
        "CHF 5'000.00",
        "Laufzeit",
        "48 Monate",
        "Kilometer pro Jahr",
        "15'000 km",
    ),
    SwissLanguage.FR: ("Leasing", "Acompte", "CHF 5'000.00", "Durée", "48 mois", "Kilomètres par an", "15'000 km"),
    SwissLanguage.IT: ("Leasing", "Acconto", "CHF 5'000.00", "Durata", "48 mesi", "Chilometri all'anno", "15'000 km"),
    SwissLanguage.EN: (
        "Leasing",
        "Down payment",
        "CHF 5'000.00",
        "Term",
        "48 months",
        "Kilometres per year",
        "15'000 km",
    ),
}


@pytest.mark.parametrize("language", list(SwissLanguage))
def test_the_contract_document_prints_the_leasing_figures_in_the_contacts_language(language):
    contract = _bare_contract(
        financing=FinancingKind.LEASING,
        leasing_down_payment=Decimal("5000.00"),
        leasing_term_months=48,
        leasing_km_per_year=15000,
    )

    content = build_contract_content(contract, language=language, vat_rate=Decimal("8.10"))

    block = next(
        b for b in content.blocks if isinstance(b, KeyValueBlock) and b.heading == t(language, "leasing.heading")
    )
    heading, down_label, down, term_label, term, km_label, km = _EXPECTED[language]
    assert block.heading == heading
    assert [(row.label, row.value) for row in block.rows] == [(down_label, down), (term_label, term), (km_label, km)]


def test_a_cash_contract_document_prints_no_leasing_block():
    contract = _bare_contract(financing=FinancingKind.CASH)

    content = build_contract_content(contract, language=SwissLanguage.DE, vat_rate=Decimal("8.10"))

    headings = [b.heading for b in content.blocks if isinstance(b, KeyValueBlock)]
    assert headings == [t(SwissLanguage.DE, "vehicle.heading")]


def test_a_leasing_contract_prints_only_the_figures_it_holds():
    contract = _bare_contract(financing=FinancingKind.LEASING, leasing_term_months=36)

    content = build_contract_content(contract, language=SwissLanguage.DE, vat_rate=Decimal("8.10"))

    block = next(b for b in content.blocks if isinstance(b, KeyValueBlock) and b.heading == "Leasing")
    assert [(row.label, row.value) for row in block.rows] == [("Laufzeit", "36 Monate")]


# --- the migration's backfill (pending leasing contracts made before it) -----


def _load_migration():
    path = next(Path(__file__).resolve().parents[2].glob("alembic/versions/sales/*_kan943_contract_leasing_figures.py"))
    spec = importlib.util.spec_from_file_location("kan943_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _as_before_the_migration(db_session, contract_id: str) -> None:
    db_session.execute(
        update(SalesContract)
        .where(SalesContract.id == uuid.UUID(contract_id))
        .values(leasing_down_payment=None, leasing_term_months=None, leasing_km_per_year=None)
    )
    db_session.commit()


@POSTGRES_SQL
@pytest.mark.usefixtures("app_sessions_on_the_test_engine")
def test_the_migration_backfills_pending_leasing_contracts_only(client, db_session, engine):
    token = _sales_token(client)
    pending = _contract_from(client, token, _leasing_offer(client, token))
    signed = _contract_from(client, token, _leasing_offer(client, token))
    cash = _contract_from(client, token, _leasing_offer(client, token, leasingKmPerYear=None))
    confirmed = client.post(
        f"/v1/sales/contracts/{signed['id']}/confirm", headers={**_bearer(token), "If-Match": str(signed["version"])}
    )
    assert confirmed.status_code == 200, confirmed.text
    for contract in (pending, signed, cash):
        _as_before_the_migration(db_session, contract["id"])

    with engine.begin() as conn:
        assert _load_migration().backfill(conn) == 1
        assert _load_migration().backfill(conn) == 0  # re-runnable

    db_session.expire_all()
    figures = {}
    for name, contract in (("pending", pending), ("signed", signed), ("cash", cash)):
        row = db_session.get(SalesContract, uuid.UUID(contract["id"]))
        figures[name] = (row.leasing_down_payment, row.leasing_term_months, row.leasing_km_per_year)
    assert figures == {
        "pending": (Decimal("5000.00"), 48, 15000),
        "signed": (None, None, None),  # what was signed is not rewritten (ADR-041)
        "cash": (None, None, None),
    }
