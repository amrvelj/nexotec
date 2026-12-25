"""WP-8 PR-7: sales_document generation (append-only, version-on-
generation-never-on-edit) and the margin-never-on-the-document guarantee.
"""

import uuid
from decimal import ROUND_HALF_UP, Decimal

import pytest

from app.core.auth import AccessRole, create_access_token
from app.core.errors import ConflictError
from app.core.i18n import SwissLanguage
from app.platform.organisation.models.dealership import DealerGroup, Dealership, FranchiseType
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.document import DocumentOwnerType
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.services.deal_projection import count_documents
from app.sales.services.document import (
    _compute_vat_amount,
    build_contract_content,
    build_offer_content,
    generate_contract_document,
    generate_offer_document,
    list_documents,
)
from tests.dealership_support import valid_uid
from tests.token_support import dealer_group_of

# Sentinel figures that must NEVER surface on a customer-facing document —
# the seller-only margin panel is a separate surface entirely (ADR-063).
_MARGIN_SENTINEL = Decimal("999999.00")
_COST_BASIS_SENTINEL = Decimal("888888.00")
_TRADE_IN_PURCHASE_SENTINEL = Decimal("777777.00")


def _bare_offer(**overrides) -> SalesOffer:
    defaults = {
        "tenant_id": uuid.uuid4(),
        "offer_number": "O-000001",
        "status": OfferStatus.OPEN,
        "contact_label": "Peter Beispiel",
        "vehicle_label": "VW Golf GTI",
        "base_price": Decimal("38000.00"),
        "list_price": Decimal("38000.00"),
        "gross_price": Decimal("36000.00"),
        "discount_amount": Decimal("2000.00"),
        "margin": _MARGIN_SENTINEL,
        "cost_basis": _COST_BASIS_SENTINEL,
        "trade_in_purchase_price": _TRADE_IN_PURCHASE_SENTINEL,
    }
    defaults.update(overrides)
    return SalesOffer(**defaults)


def _bare_contract(**overrides) -> SalesContract:
    defaults = {
        "tenant_id": uuid.uuid4(),
        "contract_number": "C-000001",
        "status": ContractStatus.PENDING,
        "contact_label": "Peter Beispiel",
        "vehicle_source": "manual",
        "vehicle_label": "VW Golf GTI",
        "base_price": Decimal("38000.00"),
        "list_price": Decimal("38000.00"),
        "gross_price": Decimal("36000.00"),
        "discount_amount": Decimal("2000.00"),
        "margin": _MARGIN_SENTINEL,
        "trade_in_purchase_price": _TRADE_IN_PURCHASE_SENTINEL,
    }
    defaults.update(overrides)
    return SalesContract(**defaults)


def _dump_text(content) -> str:
    return content.model_dump_json()


def _make_dealership(db_session, *, tenant_id: uuid.UUID | None = None, vat_rate: Decimal = Decimal("8.10")) -> Dealership:
    group = DealerGroup(name="Garage AG group")
    db_session.add(group)
    db_session.flush()
    dealership = Dealership(
        id=tenant_id or uuid.uuid4(), dealer_group_id=group.id, legal_name="Garage AG",
        franchise_type=FranchiseType.INDEPENDENT, address_street="Bahnhofstrasse",
        address_house_number="1", address_postal_code="8001", address_locality="Zürich", address_canton="ZH",
        phone="+41441234567", uid=valid_uid(), vat_rate=vat_rate,
    )
    db_session.add(dealership)
    db_session.commit()
    return dealership


# --- the structural guarantee (ADR-063) -------------------------------------


def test_offer_document_never_carries_margin_cost_or_trade_in_purchase_price():
    offer = _bare_offer()
    dumped = _dump_text(build_offer_content(offer, language=SwissLanguage.DE, vat_rate=Decimal("8.10")))
    assert str(_MARGIN_SENTINEL) not in dumped
    assert str(_COST_BASIS_SENTINEL) not in dumped
    assert str(_TRADE_IN_PURCHASE_SENTINEL) not in dumped
    assert "margin" not in dumped.lower()
    assert "cost_basis" not in dumped.lower() and "costbasis" not in dumped.lower()


def test_contract_document_never_carries_margin_or_trade_in_purchase_price():
    contract = _bare_contract()
    dumped = _dump_text(build_contract_content(contract, language=SwissLanguage.DE, vat_rate=Decimal("8.10")))
    assert str(_MARGIN_SENTINEL) not in dumped
    assert str(_TRADE_IN_PURCHASE_SENTINEL) not in dumped
    assert "margin" not in dumped.lower()


def test_offer_document_does_carry_the_customer_facing_price_build_up():
    offer = _bare_offer()
    dumped = _dump_text(build_offer_content(offer, language=SwissLanguage.DE, vat_rate=Decimal("8.10")))
    assert str(offer.gross_price) in dumped
    assert offer.vehicle_label in dumped
    assert offer.contact_label in dumped


# --- KAN-23: correspondence language and the single VAT line -----------------


def _line_items_lines(content) -> list:
    from app.platform.public import LineItemsBlock

    for block in content.blocks:
        if isinstance(block, LineItemsBlock):
            return block.lines
    raise AssertionError("no LineItemsBlock in this document")


def test_offer_renders_in_all_four_languages_and_the_body_changes_not_just_the_letterhead():
    """WP-6b's own exit criterion: a document rendered in each of the four
    languages must differ in its BODY content, not only in whatever the
    render layer adds around it (the letterhead is a separate concern,
    tested in app/platform's own suite) — this asserts the
    ContentDefinition build_offer_content itself produces, which is what
    gets frozen.
    """

    offer = _bare_offer()
    rendered = {
        language: _dump_text(build_offer_content(offer, language=language, vat_rate=Decimal("8.10")))
        for language in SwissLanguage
    }
    assert len(set(rendered.values())) == 4, "all four languages must produce distinct body content"

    # Spot-check the actual label text, not just "the strings differ somehow".
    assert "Fahrzeugpreis" in rendered[SwissLanguage.DE]
    assert "Prix du véhicule" in rendered[SwissLanguage.FR]
    assert "Prezzo del veicolo" in rendered[SwissLanguage.IT]
    assert "Vehicle price" in rendered[SwissLanguage.EN]
    # The introduction paragraph is the Betrieb's standard text since
    # KAN-208, resolved per language through platform's resolver —
    # tests/sales/test_sales_offer_standard_texts.py proves it changes with it.


def test_a_french_offer_never_shows_a_german_label():
    """Read for text-expansion too (French labels run longer than German
    — "Total des options" vs "Optionen total", "Montant à payer" vs "Zu
    bezahlen") — visually eyeballed against the rendered PDF layout
    separately (WP-6b's own exit criterion); this asserts the content
    itself carries no German leftover, which a layout review alone
    wouldn't catch.
    """

    offer = _bare_offer()
    content = build_offer_content(offer, language=SwissLanguage.FR, vat_rate=Decimal("8.10"))
    dumped = _dump_text(content)
    for german_label in ("Fahrzeugpreis", "Bezeichnung", "Grundpreis", "Listenpreis", "Verkaufspreis", "Zu bezahlen", "Rabatt"):
        assert german_label not in dumped


def test_exactly_one_vat_line_on_the_offer():
    """Asserted by COUNT, not by presence — a test that only checks a VAT
    line exists would pass with three (the ticket's own warning).
    """

    offer = _bare_offer()
    content = build_offer_content(offer, language=SwissLanguage.DE, vat_rate=Decimal("8.10"))
    lines = _line_items_lines(content)
    vat_lines = [line for line in lines if "MWST" in line.label or "VAT" in line.label]
    assert len(vat_lines) == 1


def test_exactly_one_vat_line_on_the_contract():
    contract = _bare_contract()
    content = build_contract_content(contract, language=SwissLanguage.DE, vat_rate=Decimal("8.10"))
    lines = _line_items_lines(content)
    vat_lines = [line for line in lines if "MWST" in line.label]
    assert len(vat_lines) == 1


def test_vat_line_is_the_reverse_inclusive_component_of_the_gross_price_not_an_addition():
    """The gross price already INCLUDES VAT (ADR-057) — the VAT line is a
    component OF the gross price, computed with the same reverse-inclusive
    formula the fiktiver Vorsteuerabzug uses
    (app.inventory.services.purchase::_compute_notional_input_tax), never
    a separate charge added on top. Sign/magnitude asserted explicitly,
    not just "a line exists." No trade-in here; the trade-in case is
    test_vat_line_is_computed_on_the_full_gross_price_when_a_trade_in_reduces_payable.
    """

    offer = _bare_offer(payable=Decimal("36000.00"))
    content = build_offer_content(offer, language=SwissLanguage.DE, vat_rate=Decimal("8.10"))
    lines = _line_items_lines(content)
    vat_line = next(line for line in lines if "MWST" in line.label)

    # KAN-68: explicit ROUND_HALF_UP, matching _compute_vat_amount — the
    # bare .quantize() used here before used the ambient default
    # (ROUND_HALF_EVEN) and only passed because this particular gross/rate
    # combination isn't a rounding tie; see the dedicated tie test below.
    expected = (Decimal("36000.00") * Decimal("8.10") / Decimal("108.10")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    assert vat_line.amount == expected
    assert vat_line.amount > 0
    assert vat_line.amount < offer.gross_price  # the VAT component is smaller than the price it's a component of
    assert "8.1" in vat_line.label  # the rate itself is stated on the one line


_TRADE_IN_GROSS = Decimal("36000.00")
_TRADE_IN_VALUE = Decimal("10000.00")
_TRADE_IN_PAYABLE = Decimal("26000.00")
# KAN-68 worked example at 8.10 %: rate / (100 + rate) x base, ROUND_HALF_UP.
_VAT_ON_FULL_GROSS = Decimal("2697.50")  # base 36'000 — the ruled figure
_VAT_ON_PAYABLE = Decimal("1948.20")  # base 26'000 — what the document printed before the ruling


def test_the_worked_example_figures_are_what_the_formula_gives():
    """Pins the two constants above to the module's own _compute_vat_amount,
    so the trade-in tests below cannot drift from it."""

    rate = Decimal("8.10")
    assert _compute_vat_amount(gross_price=_TRADE_IN_GROSS, vat_rate=rate) == _VAT_ON_FULL_GROSS
    assert _compute_vat_amount(gross_price=_TRADE_IN_PAYABLE, vat_rate=rate) == _VAT_ON_PAYABLE


@pytest.mark.parametrize("kind", ["offer", "contract"])
def test_vat_line_is_computed_on_the_full_gross_price_when_a_trade_in_reduces_payable(kind):
    """KAN-68, Anto's ruling 2026-10-24 (option A, ADR-098): the sale and the
    trade-in are two separate supplies (MWSTG Art. 24 Abs. 3), so the one
    VAT line is the VAT contained in the full gross price. The trade-in is
    how the contact pays part of that price, not a reduction of it; its own
    VAT is the purchase side's fiktiver Vorsteuerabzug, owned by Stock.
    payable != gross_price here, so the two possible bases are told apart.
    """

    deal_fields = {
        "gross_price": _TRADE_IN_GROSS,
        "trade_in_value": _TRADE_IN_VALUE,
        "payable": _TRADE_IN_PAYABLE,
    }
    if kind == "offer":
        content = build_offer_content(_bare_offer(**deal_fields), language=SwissLanguage.DE, vat_rate=Decimal("8.10"))
    else:
        content = build_contract_content(
            _bare_contract(**deal_fields), language=SwissLanguage.DE, vat_rate=Decimal("8.10")
        )
    lines = _line_items_lines(content)

    vat_lines = [line for line in lines if "MWST" in line.label]
    assert len(vat_lines) == 1  # still exactly one VAT line (ADR-057)
    assert vat_lines[0].amount == _VAT_ON_FULL_GROSS
    assert vat_lines[0].amount != _VAT_ON_PAYABLE
    # The trade-in and payable lines themselves are unchanged by the ruling.
    amounts = [line.amount for line in lines]
    assert -_TRADE_IN_VALUE in amounts
    assert _TRADE_IN_PAYABLE in amounts


@pytest.mark.parametrize("kind", ["offer", "contract"])
@pytest.mark.parametrize("language", list(SwissLanguage))
def test_vat_line_prints_under_the_price_before_the_trade_in_and_payable(kind, language):
    """KAN-434, Anto's ruling 2026-10-28 (option A): the one VAT line is the
    VAT inside Verkaufspreis (ADR-098), so it prints directly under that
    line, before the trade-in and «Zu bezahlen». Printed last, it read as
    the VAT inside the payable amount directly above it.
    """

    from app.sales.i18n import t

    deal_fields = {
        "gross_price": _TRADE_IN_GROSS,
        "trade_in_value": _TRADE_IN_VALUE,
        "payable": _TRADE_IN_PAYABLE,
    }
    if kind == "offer":
        content = build_offer_content(_bare_offer(**deal_fields), language=language, vat_rate=Decimal("8.10"))
    else:
        content = build_contract_content(_bare_contract(**deal_fields), language=language, vat_rate=Decimal("8.10"))
    labels = [line.label for line in _line_items_lines(content)]

    vat_label = t(language, "priceBuildUp.includedVat", rate="8.1")
    tail = [
        t(language, "priceBuildUp.grossPrice"),
        vat_label,
        t(language, "priceBuildUp.tradeInValue"),
        t(language, "priceBuildUp.payable"),
    ]
    assert labels[-4:] == tail
    assert labels.count(vat_label) == 1  # still exactly one VAT line (ADR-057)


def test_vat_amount_rounds_a_genuine_tie_half_up_not_half_even():
    """KAN-68: _compute_vat_amount calls .quantize(..., rounding=ROUND_HALF_UP)
    explicitly, but nothing asserted the mode itself until this test — the
    line above passed under either mode because 36'000 @ 8.10% isn't a tie.
    A 60% rate is not a real Swiss VAT rate; no real two-decimal rate lands
    a two-decimal gross price exactly on a X.XX5 boundary. 60 % does
    (2.68 * 60 / 160 = 1.005 exactly), which is what this test needs to
    actually distinguish the two rounding modes: ROUND_HALF_EVEN would give
    1.00 (0 is even), production's half away from zero 1.01. KAN-824: the
    figure comes from core money, which refuses a rate of 100 % or more —
    the 100 % pair this test used before (24.69 → 12.345) is outside it.
    """

    offer = _bare_offer(gross_price=Decimal("2.68"), discount_amount=None, payable=Decimal("2.68"))
    content = build_offer_content(offer, language=SwissLanguage.DE, vat_rate=Decimal(60))
    lines = _line_items_lines(content)
    vat_line = next(line for line in lines if "MWST" in line.label)

    assert vat_line.amount == Decimal("1.01")
    assert vat_line.amount != Decimal("1.00")  # what ROUND_HALF_EVEN would have given


def test_vat_rate_label_renders_a_whole_number_dealer_rate_without_scientific_notation():
    """KAN-68: `Dealership.vat_rate` is a plain `DECIMAL(5,2)` with no
    format constraint against the statutory 8.1/2.6/3.8/0 — a dealer can
    enter a round number, and `str(vat_rate.normalize())` rendered one as
    "1E+1" instead of "10"."""

    offer = _bare_offer(payable=Decimal("36000.00"))
    content = build_offer_content(offer, language=SwissLanguage.DE, vat_rate=Decimal(10))
    lines = _line_items_lines(content)
    vat_line = next(line for line in lines if "MWST" in line.label)

    assert "10" in vat_line.label
    assert "E+1" not in vat_line.label  # the bug: "1E+1" instead of "10"


def test_no_vat_line_without_a_configured_rate():
    """No guessed rate, ever — a dealership that hasn't configured
    vat_rate gets no VAT line at all, not a wrong one.
    """

    offer = _bare_offer()
    content = build_offer_content(offer, language=SwissLanguage.DE, vat_rate=None)
    lines = _line_items_lines(content)
    assert not any("MWST" in line.label for line in lines)


def test_generated_document_freezes_the_dealerships_vat_rate_at_generation_time(db_session):
    dealership = _make_dealership(db_session, vat_rate=Decimal("7.70"))
    offer = _bare_offer(tenant_id=dealership.id)
    db_session.add(offer)
    db_session.commit()
    db_session.refresh(offer)

    document = generate_offer_document(db_session, offer=offer, actor_id=None)

    lines = document.content_definition["blocks"]
    line_items = next(b["lines"] for b in lines if b.get("kind") == "line_items")
    vat_line = next(line for line in line_items if "MWST" in line["label"])
    assert "7.7" in vat_line["label"]


# --- append-only, version-on-generation-never-on-edit ------------------------


def test_generate_offer_document_allocates_sequential_versions(db_session):
    dealership = _make_dealership(db_session)
    offer = _bare_offer(tenant_id=dealership.id)
    db_session.add(offer)
    db_session.commit()
    db_session.refresh(offer)

    first = generate_offer_document(db_session, offer=offer, actor_id=None)
    second = generate_offer_document(db_session, offer=offer, actor_id=None)

    assert first.version == 1
    assert second.version == 2
    assert first.id != second.id  # a NEW row, the old one is never edited

    documents = list_documents(
        db_session, tenant_id=offer.tenant_id, owner_type=DocumentOwnerType.OFFER, owner_id=offer.id
    )
    assert [d.version for d in documents] == [2, 1]  # newest first
    assert count_documents(
        db_session, tenant_id=offer.tenant_id, owner_type=DocumentOwnerType.OFFER, owner_id=offer.id
    ) == 2


def test_generate_contract_document_is_independent_of_the_offer_sequence(db_session):
    dealership = _make_dealership(db_session)
    offer = _bare_offer(tenant_id=dealership.id)
    db_session.add(offer)
    db_session.commit()
    db_session.refresh(offer)
    generate_offer_document(db_session, offer=offer, actor_id=None)  # offer's own v1

    contract = _bare_contract(tenant_id=offer.tenant_id, offer_id=offer.id, offer_number=offer.offer_number)
    db_session.add(contract)
    db_session.commit()
    db_session.refresh(contract)

    contract_document = generate_contract_document(db_session, contract=contract, actor_id=None)
    assert contract_document.version == 1  # its own sequence, not the offer's


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"vehicle_source": None, "vehicle_label": None}, "missing_vehicle"),
        ({"gross_price": None}, "missing_price"),
    ],
)
def test_contract_document_refuses_a_contract_with_no_vehicle_or_no_price(db_session, overrides, reason):
    """KAN-67 exit 3: an incomplete contract is refused with a specific
    reason, never rendered as an empty document — the same reasons, in the
    same order, as confirm_contract's KAN-66 guard."""

    dealership = _make_dealership(db_session)
    contract = _bare_contract(tenant_id=dealership.id, **overrides)
    db_session.add(contract)
    db_session.commit()
    db_session.refresh(contract)

    with pytest.raises(ConflictError) as exc:
        generate_contract_document(db_session, contract=contract, actor_id=None)
    assert exc.value.details["reason"] == reason
    assert count_documents(
        db_session, tenant_id=contract.tenant_id, owner_type=DocumentOwnerType.CONTRACT, owner_id=contract.id
    ) == 0


def test_a_cancelled_contract_generates_no_document_and_keeps_the_earlier_ones(db_session):
    """KAN-1047 (Anto, 2026-12-15, option A): a cancelled contract is closed —
    it prints no new document; the refusal names its reason (the screen
    translates it) and the versions printed before stay listed. The same rule
    as KAN-1034's for a cancelled offer."""

    dealership = _make_dealership(db_session)
    contract = _bare_contract(tenant_id=dealership.id)
    db_session.add(contract)
    db_session.commit()
    db_session.refresh(contract)
    generate_contract_document(db_session, contract=contract, actor_id=None)  # printed while pending
    contract.status = ContractStatus.CANCELLED
    db_session.commit()

    with pytest.raises(ConflictError) as exc:
        generate_contract_document(db_session, contract=contract, actor_id=None)
    assert exc.value.details == {"reason": "contract_cancelled", "contractNumber": "C-000001"}
    assert count_documents(
        db_session, tenant_id=contract.tenant_id, owner_type=DocumentOwnerType.CONTRACT, owner_id=contract.id
    ) == 1


def test_document_without_a_contact_language_prints_in_the_betriebs_default_never_german(db_session):
    """KAN-104 item 5 (Anto, 2026-11-03, decision 3 A): an offer or contract
    whose contact has no correspondence language prints in the Betrieb's own
    default for contacts (Contacts FR-13), not in a silent German."""

    dealership = _make_dealership(db_session)
    dealership.default_correspondence_language = SwissLanguage.IT
    db_session.commit()
    offer = _bare_offer(tenant_id=dealership.id, contact_language=None)
    db_session.add(offer)
    db_session.commit()
    db_session.refresh(offer)

    assert generate_offer_document(db_session, offer=offer, actor_id=None).correspondence_language == "it"

    contract = _bare_contract(
        tenant_id=offer.tenant_id, offer_id=offer.id, offer_number=offer.offer_number, contact_language=None
    )
    db_session.add(contract)
    db_session.commit()
    db_session.refresh(contract)

    assert generate_contract_document(db_session, contract=contract, actor_id=None).correspondence_language == "it"


def test_document_correspondence_language_follows_the_contact_never_the_actor(db_session):
    dealership = _make_dealership(db_session)
    offer = _bare_offer(tenant_id=dealership.id, contact_language="fr")
    db_session.add(offer)
    db_session.commit()
    db_session.refresh(offer)

    document = generate_offer_document(db_session, offer=offer, actor_id=None)
    assert document.correspondence_language == "fr"


# --- API surface ---------------------------------------------------------------


def _token(role: AccessRole | None = None, tenant_id: uuid.UUID | None = None) -> str:
    tid = tenant_id or uuid.uuid4()
    return create_access_token(
        user_id=uuid.uuid4(),
        tenant_id=tid,
        group_id=dealer_group_of(str(tid)),
        roles=frozenset({role}) if role else frozenset(),
    )


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


_VALID_ADDRESS = {
    "street": "Bahnhofstrasse",
    "houseNumber": "1",
    "postalCode": "8001",
    "locality": "Zürich",
    "canton": "ZH",
}


def _create_dealer(client) -> str:
    admin_token = _token(AccessRole.PLATFORM_ADMIN)
    payload = {
        "legalName": "Garage Musterbetrieb AG",
        "franchiseType": "independent",
        "address": _VALID_ADDRESS,
        "phone": "+41441234567",
        "uid": valid_uid(),
    }
    response = client.post("/v1/dealerships", json=payload, headers=_bearer(admin_token))
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_generate_and_list_offer_documents_via_api(client):
    dealer_id = _create_dealer(client)
    token = _token(role=AccessRole.SALES, tenant_id=uuid.UUID(dealer_id))
    offer = client.post("/v1/sales/offers", headers=_bearer(token)).json()

    generated = client.post(f"/v1/sales/offers/{offer['id']}/documents", headers=_bearer(token))
    assert generated.status_code == 201, generated.text
    assert generated.json()["version"] == 1

    listed = client.get(f"/v1/sales/offers/{offer['id']}/documents", headers=_bearer(token))
    assert listed.status_code == 200, listed.text
    assert len(listed.json()["items"]) == 1


def test_generating_a_document_for_a_contract_created_for_a_contact_is_409(client):
    """KAN-67 exit 3, through the API: the contact-born contract (KAN-58)
    has no vehicle yet, so the generate route refuses it by reason."""

    dealer_id = _create_dealer(client)
    token = _token(role=AccessRole.SALES, tenant_id=uuid.UUID(dealer_id))
    contact = client.post(
        "/v1/contacts",
        json={
            "firstName": "Ursula", "lastName": "Vogt", "language": "fr",
            "emails": [{"emailType": "personal", "emailAddress": "ursula.vogt@example.ch"}],
        },
        headers=_bearer(token),
    ).json()
    contract = client.post("/v1/sales/contracts", json={"contactId": contact["id"]}, headers=_bearer(token))
    assert contract.status_code == 201, contract.text

    response = client.post(f"/v1/sales/contracts/{contract.json()['id']}/documents", headers=_bearer(token))
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["reason"] == "missing_vehicle"
    listed = client.get(f"/v1/sales/contracts/{contract.json()['id']}/documents", headers=_bearer(token))
    assert listed.json()["items"] == []


def test_document_pdf_download_cross_tenant_is_404(client):
    owner_dealer_id = _create_dealer(client)
    other_dealer_id = _create_dealer(client)
    owner = _token(role=AccessRole.SALES, tenant_id=uuid.UUID(owner_dealer_id))
    other = _token(role=AccessRole.SALES, tenant_id=uuid.UUID(other_dealer_id))
    offer = client.post("/v1/sales/offers", headers=_bearer(owner)).json()
    document = client.post(f"/v1/sales/offers/{offer['id']}/documents", headers=_bearer(owner)).json()

    response = client.get(f"/v1/sales/documents/{document['id']}/pdf", headers=_bearer(other))
    assert response.status_code == 404, response.text


def test_document_pdf_download_produces_a_real_pdf(client):
    """The one end-to-end test that exercises the real WeasyPrint render
    path (mirrors test_document_render.py's own single end-to-end case) —
    everything else in this file works against the pure ContentDefinition/
    ORM layer so it runs without the system Pango/GLib libraries."""

    dealer_id = _create_dealer(client)
    token = _token(role=AccessRole.SALES, tenant_id=uuid.UUID(dealer_id))
    offer = client.post("/v1/sales/offers", headers=_bearer(token)).json()
    document = client.post(f"/v1/sales/offers/{offer['id']}/documents", headers=_bearer(token)).json()

    response = client.get(f"/v1/sales/documents/{document['id']}/pdf", headers=_bearer(token))
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF")
