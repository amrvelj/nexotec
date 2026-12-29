"""KAN-1329 slice B: the Kaufvertrag prints its four legal texts (Anto, 2026-12-22, option A;
PRD-Sales FR-S-15; ADR-437) — the warranty and the payment line the seller picked, the
reservation of ownership and the general terms, all the Betrieb's standard texts. Signing freezes
the wording; a signed contract prints the words it was signed with."""

import uuid

import pytest
from sqlalchemy import func, select, update

from app.core.i18n import SwissLanguage
from app.core.outbox_model import OutboxMessage
from app.platform.documents.models.standard_text import (
    StandardText,
    StandardTextAppliesTo,
    StandardTextCategory,
    StandardTextScope,
    StandardTextSlot,
    StandardTextSource,
)
from app.sales.i18n import t
from app.sales.models.contract import SalesContract
from app.sales.models.document import SalesDocument
from app.sales.models.version import SalesContractVersion, VersionKind
from app.sales.services.document import build_contract_content
from tests.sales.test_kan1375_contract_handover import _headers
from tests.sales.test_sales_contract_edit import _as_before_the_migration
from tests.sales.test_sales_documents import _bare_contract
from tests.sales.test_sales_idempotency import (  # noqa: F401 - the fixture is used by name
    _confirmable_contract,
    _dealership,
    _with_address,
    app_sessions_on_the_test_engine,
)

DE = SwissLanguage.DE
NO_WARRANTY, TWELVE_MONTHS = "contract.warranty.without_warranty", "contract.warranty.twelve_months"
AT_HANDOVER, DEPOSIT = "contract.payment.at_handover", "contract.payment.deposit_and_rest"
HEADINGS = {
    SwissLanguage.DE: ["Garantie", "Zahlung", "Eigentumsvorbehalt", "Allgemeine Geschäftsbedingungen (AGB)"],
    SwissLanguage.FR: ["Garantie", "Paiement", "Réserve de propriété", "Conditions générales (CG)"],
    SwissLanguage.IT: ["Garanzia", "Pagamento", "Riserva di proprietà", "Condizioni generali (CG)"],
    SwissLanguage.EN: ["Warranty", "Payment", "Reservation of ownership", "General terms and conditions"],
}

pytestmark = pytest.mark.usefixtures("app_sessions_on_the_test_engine", "standard_text_seeds")


def _pending(db_session, *, language: SwissLanguage = DE):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    contract = _with_address(db_session, _confirmable_contract(db_session, dealership.id, group_id), group_id)
    contract.contact_language = language.value
    db_session.commit()
    return contract, _headers(dealership.id, group_id), dealership


def _patch(client, contract, headers, **body):
    version = client.get(f"/v1/sales/contracts/{contract.id}", headers=headers).json()["version"]
    return client.patch(f"/v1/sales/contracts/{contract.id}", json=body, headers={**headers, "If-Match": str(version)})


def _confirm(client, contract, headers):
    version = client.get(f"/v1/sales/contracts/{contract.id}", headers=headers).json()["version"]
    return client.post(f"/v1/sales/contracts/{contract.id}/confirm", headers={**headers, "If-Match": str(version)})


def _print(client, contract, headers):
    return client.post(f"/v1/sales/contracts/{contract.id}/documents", headers=headers)


def _printed(db_session, response) -> dict[str, str]:
    """The headed texts of the generated document, in order."""

    assert response.status_code == 201, response.text
    document = db_session.get(SalesDocument, uuid.UUID(response.json()["id"]))
    return {
        b["heading"]: b["text"]
        for b in document.content_definition["blocks"]
        if b["kind"] == "paragraph" and b.get("heading") in HEADINGS[SwissLanguage(document.correspondence_language)]
    }


def _terms(client, contract, headers) -> dict[str, dict]:
    response = client.get(f"/v1/sales/contracts/{contract.id}/terms", headers=headers)
    assert response.status_code == 200, response.text
    return {term["slot"]: term for term in response.json()["terms"]}


def _versions(db_session) -> int:
    return db_session.scalar(select(func.count()).select_from(SalesContractVersion))


def _own_text(db_session, dealership, *, code, slot, body, language=DE, active=True, is_default=True):
    row = StandardText(
        dealership_id=dealership.id, scope=StandardTextScope.DEALERSHIP, code=code,
        category=StandardTextCategory.DOCUMENT, applies_to=StandardTextAppliesTo.CONTRACT, slot=slot,
        language=language, title="Eigene", body=body, source=StandardTextSource.DEALER,
        is_default=is_default, active=active, sort_order=10, version=1,
    )
    db_session.add(row)
    db_session.commit()
    return row


# --- printing -------------------------------------------------------------------------


@pytest.mark.parametrize("language", list(SwissLanguage))
def test_the_contract_prints_the_four_texts_in_the_buyers_language(client, db_session, language):
    contract, headers, dealership = _pending(db_session, language=language)

    printed = _printed(db_session, _print(client, contract, headers))

    assert list(printed) == HEADINGS[language]
    seeds = {
        row.slot: row.body.replace("{{dealership.name}}", dealership.legal_name)
        for row in db_session.scalars(
            select(StandardText).where(
                StandardText.dealership_id.is_(None),
                StandardText.applies_to == StandardTextAppliesTo.CONTRACT,
                StandardText.language == language,
                StandardText.is_default.is_(True),
            )
        )
    }
    assert list(printed.values()) == [
        seeds[slot]
        for slot in (
            StandardTextSlot.WARRANTY, StandardTextSlot.PAYMENT, StandardTextSlot.TITLE_RETENTION,
            StandardTextSlot.GENERAL_TERMS,
        )
    ]


def test_the_texts_stand_above_the_signatures():
    frozen = {"title_retention": {"code": "x", "language": "de", "text": "Bleibt Eigentum."}}
    content = build_contract_content(_bare_contract(), language=DE, vat_rate=None, terms=frozen)
    kinds = [block.kind for block in content.blocks]
    at = next(i for i, b in enumerate(content.blocks) if getattr(b, "text", None) == "Bleibt Eigentum.")
    assert content.blocks[at].heading == t(DE, "terms.title_retention") == "Eigentumsvorbehalt"
    assert kinds[at + 1 :] == ["signature", "signature"]


def test_the_sellers_two_picks_print_and_touch_no_price(client, db_session):
    contract, headers, _dealer = _pending(db_session)
    before = client.get(f"/v1/sales/contracts/{contract.id}", headers=headers).json()

    response = _patch(client, contract, headers, warrantyTextCode=TWELVE_MONTHS, paymentTextCode=DEPOSIT)

    assert response.status_code == 200, response.text
    after = response.json()
    assert (after["warrantyTextCode"], after["paymentTextCode"]) == (TWELVE_MONTHS, DEPOSIT)
    assert after["version"] == before["version"] + 1
    assert (after["grossPrice"], after["payable"]) == (before["grossPrice"], before["payable"])
    printed = _printed(db_session, _print(client, contract, headers))
    assert printed["Garantie"] == "Auf das Fahrzeug gewähren wir 12 Monate Garantie gemäss den beiliegenden Bedingungen."
    assert printed["Zahlung"].startswith("Bei der Unterzeichnung dieses Vertrags ist eine Anzahlung zu leisten")

    # Null goes back to the Betrieb's default; the other pick stands.
    assert _patch(client, contract, headers, warrantyTextCode=None).json()["paymentTextCode"] == DEPOSIT
    assert _printed(db_session, _print(client, contract, headers))["Garantie"].endswith("ohne Garantie verkauft.")


def test_the_betriebs_own_wording_prints_in_place_of_the_sample(client, db_session):
    contract, headers, dealership = _pending(db_session)
    _own_text(
        db_session, dealership, code="contract.general_terms.standard", slot=StandardTextSlot.GENERAL_TERMS,
        body="1. Lieferung\n2. Gerichtsstand Zürich",
    )
    assert _printed(db_session, _print(client, contract, headers))[HEADINGS[DE][3]] == "1. Lieferung\n2. Gerichtsstand Zürich"


# --- the picks ------------------------------------------------------------------------


def test_a_code_the_betrieb_does_not_have_for_that_place_is_refused(client, db_session):
    contract, headers, _dealer = _pending(db_session)
    _other, _other_headers, other_dealer = _pending(db_session)
    _own_text(
        db_session, other_dealer, code="contract.warranty.own", slot=StandardTextSlot.WARRANTY, body="x",
        is_default=False,
    )
    # Unknown, of another place, of another Betrieb.
    for code in ("contract.warranty.nope", AT_HANDOVER, "contract.warranty.own"):
        response = _patch(client, contract, headers, warrantyTextCode=code)
        assert response.status_code == 422, response.text
        details = response.json()["error"]["details"]
        assert (details["reason"], details["slot"], details["code"]) == ("contract_text_unknown", "warranty", code)
    db_session.expire_all()
    assert db_session.get(SalesContract, contract.id).warranty_text_code is None


def test_a_picked_line_the_betrieb_switched_off_refuses_the_print_and_the_signing(client, db_session):
    contract, headers, dealership = _pending(db_session)
    assert _patch(client, contract, headers, warrantyTextCode=TWELVE_MONTHS).status_code == 200
    _own_text(
        db_session, dealership, code=TWELVE_MONTHS, slot=StandardTextSlot.WARRANTY, body="x", active=False,
        is_default=False,
    )

    term = _terms(client, contract, headers)["warranty"]
    assert (term["chosenCode"], term["chosenUnavailable"], term["text"]) == (TWELVE_MONTHS, True, None)
    written = _versions(db_session)  # the document its creation wrote (KAN-955)
    for response in (_print(client, contract, headers), _confirm(client, contract, headers)):
        assert response.status_code == 409, response.text
        details = response.json()["error"]["details"]
        assert (details["reason"], details["slot"]) == ("contract_text_unavailable", "warranty")
    db_session.expire_all()
    assert db_session.get(SalesContract, contract.id).status.value == "pending"
    assert _versions(db_session) == written

    assert _patch(client, contract, headers, warrantyTextCode=NO_WARRANTY).status_code == 200
    assert _confirm(client, contract, headers).status_code == 200


@pytest.mark.parametrize("slot", [StandardTextSlot.TITLE_RETENTION, StandardTextSlot.GENERAL_TERMS])
def test_a_switched_off_fixed_text_refuses_the_print_and_the_signing(client, db_session, slot):
    """Always on the contract (Anto, 2026-12-22): never a Kaufvertrag without it, silently."""

    contract, headers, dealership = _pending(db_session)
    held = contract.reservation_id
    assert held is not None  # since its creation (KAN-1588), and a refusal does not take the car away
    off = _own_text(
        db_session, dealership, code=f"contract.{slot.value}.standard", slot=slot, body="x", active=False,
    )

    term = _terms(client, contract, headers)[slot.value]
    assert (term["code"], term["text"]) == (None, None)
    written = _versions(db_session)  # the document its creation wrote (KAN-955)
    for response in (_print(client, contract, headers), _confirm(client, contract, headers)):
        assert response.status_code == 409, response.text
        assert response.json()["error"]["details"] == {"reason": "contract_text_missing", "slot": slot.value}
    db_session.expire_all()
    stored = db_session.get(SalesContract, contract.id)
    assert (stored.status.value, stored.reservation_id) == ("pending", held)
    assert _versions(db_session) == written

    db_session.delete(db_session.get(StandardText, off.id))
    db_session.commit()
    assert _confirm(client, contract, headers).status_code == 200


def test_a_betrieb_without_any_warranty_line_prints_none_and_can_sign(client, db_session):
    contract, headers, dealership = _pending(db_session)
    for code in (NO_WARRANTY, TWELVE_MONTHS, "contract.warranty.manufacturer"):
        _own_text(
            db_session, dealership, code=code, slot=StandardTextSlot.WARRANTY, body="x", active=False, is_default=False
        )
    assert list(_printed(db_session, _print(client, contract, headers))) == HEADINGS[DE][1:]
    assert _confirm(client, contract, headers).status_code == 200


def test_a_contract_priced_without_inputs_takes_the_two_picks_alone(client, db_session):
    contract, headers, _dealer = _pending(db_session)
    _as_before_the_migration(db_session, contract)
    price = db_session.get(SalesContract, contract.id).gross_price

    taken = _patch(client, contract, headers, warrantyTextCode=TWELVE_MONTHS)
    assert taken.status_code == 200, taken.text
    db_session.expire_all()
    assert db_session.get(SalesContract, contract.id).gross_price == price

    mixed = _patch(client, contract, headers, warrantyTextCode=None, discountValue="1.00")
    assert mixed.json()["error"]["details"]["reason"] == "contract_priced_without_inputs"


def test_picking_publishes_no_event(client, db_session):
    contract, headers, _dealer = _pending(db_session)
    before = db_session.scalar(select(func.count()).select_from(OutboxMessage))
    assert _patch(client, contract, headers, paymentTextCode=DEPOSIT).status_code == 200
    assert db_session.scalar(select(func.count()).select_from(OutboxMessage)) == before


# --- signing --------------------------------------------------------------------------


def test_signing_freezes_the_words_and_a_later_print_says_the_same(client, db_session):
    contract, headers, dealership = _pending(db_session)
    _patch(client, contract, headers, warrantyTextCode=TWELVE_MONTHS)
    before = _printed(db_session, _print(client, contract, headers))
    signed = _confirm(client, contract, headers)
    assert signed.status_code == 200, signed.text

    # The Betrieb rewrites every one of them, and even the contact's language changes.
    for row in db_session.scalars(
        select(StandardText).where(
            StandardText.dealership_id.is_(None), StandardText.slot.in_([
                StandardTextSlot.WARRANTY, StandardTextSlot.PAYMENT, StandardTextSlot.TITLE_RETENTION,
                StandardTextSlot.GENERAL_TERMS,
            ]), StandardText.language == DE,
        )
    ).all():
        _own_text(
            db_session, dealership, code=row.code, slot=row.slot, body="Neuer Text", is_default=row.is_default
        )
    assert _printed(db_session, _print(client, contract, headers)) == before

    terms = _terms(client, contract, headers)
    assert [term["text"] for term in terms.values()] == list(before.values())
    assert all(term["choices"] == [] and term["chosenCode"] is None for term in terms.values())
    versions = client.get(f"/v1/sales/contracts/{contract.id}/versions", headers=headers).json()["items"]
    # The oldest is the document its creation wrote, before the seller picked a line (KAN-955).
    assert [v["kind"] for v in versions] == ["generated", "confirmed", "generated", "generated"]
    assert [v["terms"]["warranty"]["code"] for v in versions] == [TWELVE_MONTHS] * 3 + [NO_WARRANTY]
    assert versions[1]["terms"]["payment"] == {"code": AT_HANDOVER, "language": "de", "text": before["Zahlung"]}


def test_a_signed_contract_takes_no_other_line(client, db_session):
    contract, headers, _dealer = _pending(db_session)
    assert _confirm(client, contract, headers).status_code == 200
    refused = _patch(client, contract, headers, warrantyTextCode=TWELVE_MONTHS)
    assert refused.status_code == 409
    assert refused.json()["error"]["details"]["reason"] == "contract_not_pending"


def test_a_contract_signed_before_the_texts_prints_none(client, db_session):
    """Its final version holds no `terms`: nothing nobody signed is added to a reprint."""

    contract, headers, dealership = _pending(db_session)
    assert _confirm(client, contract, headers).status_code == 200
    # What signing left before the texts existed: no confirmed version with words on it.
    db_session.add(
        SalesContract(
            tenant_id=dealership.id, contract_number="C-OLD", status="confirmed", contact_label="Alt",
            vehicle_source="manual", vehicle_label="VW Golf", gross_price=100,
        )
    )
    db_session.commit()
    old = db_session.scalar(select(SalesContract).where(SalesContract.contract_number == "C-OLD"))
    db_session.add(
        SalesContractVersion(
            tenant_id=dealership.id, contract_id=old.id, version_number=1, kind=VersionKind.CONFIRMED, pricing={}
        )
    )
    db_session.commit()
    assert _printed(db_session, _print(client, old, headers)) == {}
    assert _terms(client, old, headers) == {}


def test_a_text_that_cannot_print_refuses_the_signing_and_the_contract_keeps_its_car(client, db_session):
    contract, headers, dealership = _pending(db_session)
    held = contract.reservation_id
    db_session.execute(update(SalesContract).where(SalesContract.id == contract.id).values(owner_label=None))
    db_session.commit()
    _own_text(
        db_session, dealership, code="contract.general_terms.standard", slot=StandardTextSlot.GENERAL_TERMS,
        body="Ihr Berater: {{user.full_name}}",
    )
    refused = _confirm(client, contract, headers)
    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["details"]["reason"] == "standard_text_placeholder_unresolved"
    db_session.expire_all()
    stored = db_session.get(SalesContract, contract.id)
    assert held is not None and (stored.status.value, stored.reservation_id) == ("pending", held)


# --- the list -------------------------------------------------------------------------


def test_the_page_lists_the_lines_with_what_would_print(client, db_session):
    contract, headers, _dealer = _pending(db_session, language=SwissLanguage.FR)
    terms = _terms(client, contract, headers)
    assert list(terms) == ["warranty", "payment", "title_retention", "general_terms"]
    warranty = terms["warranty"]
    assert (warranty["code"], warranty["chosenCode"], warranty["chosenUnavailable"]) == (NO_WARRANTY, None, False)
    assert warranty["text"] == "Le véhicule est vendu départ garage et sans garantie."
    assert [c["code"] for c in warranty["choices"]] == [NO_WARRANTY, TWELVE_MONTHS, "contract.warranty.manufacturer"]
    assert [c["isDefault"] for c in warranty["choices"]] == [True, False, False]
    assert warranty["choices"][1]["titles"]["de"] == "12 Monate Garantie"
    assert all(c["isSample"] for c in warranty["choices"])


def test_another_betriebs_contract_is_a_404(client, db_session):
    contract, _own, _dealer = _pending(db_session)
    _other, stranger, _other_dealer = _pending(db_session)
    assert client.get(f"/v1/sales/contracts/{contract.id}/terms", headers=stranger).status_code == 404
