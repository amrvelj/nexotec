"""Document generation (WP-8 PR-7) — builds a ContentDefinition from
app.platform.public's shared block vocabulary (WP-6b) and calls
render_document; never a second, local renderer. version-on-generation-
never-on-edit: a changed offer generates a NEW SalesDocument row with the
next version, the old one stays exactly as it was.

Margin, cost_basis and trade_in_purchase_price never appear in ANY block
built here — the seller-only figures live beside the document (the
margin panel, PR-8), never on it. Enforced structurally by these
functions simply never reading those fields, and pinned by
tests/architecture/test_margin_never_in_rendered_document.py.

KAN-23: every label is resolved through app.sales.i18n.t() at GENERATION
time, in the CONTACT's correspondence language (offer.contact_language/
contract.contact_language), never the generating seller's own UI
language — passed explicitly into build_offer_content/build_contract_
content rather than read from ambient context, which is what makes
"wrong language on the document" structurally impossible (CLAUDE.md's own
rule). The result is frozen into content_definition once; a later change
to app.sales.i18n never alters an already-generated document (ADR-041's
posture, applied to text).

KAN-208: the offer's wording around the figures — its introduction
(`offer` / `intro`) and footer (`offer` / `footer`), and the contract's
footer (`contract` / `footer`) — is the Betrieb's
standard text, resolved and rendered by platform's resolver
(app.platform.public.render_standard_text: the contact's language → the
Betrieb's default → DE, the Betrieb's own wording before the seed) with the
facts Sales holds as placeholder values. A token it cannot fill fails the
generation (422, A-RULE-4) before anything is written; the rendered text is
frozen into content_definition like every label.

KAN-206 (Anto, 2026-11-12, Q2 A): both documents end in signature lines —
the offer's for its responsible seller, the contract's for the buyer and the
seller — and the seller's line carries the seller's signature image. Only
the seller's user id is frozen; platform's renderer reads the image when the
document is printed, so a reprint shows the current one (stationery is
current). An offer document printed while its offer is still a draft carries
the Betrieb's draft watermark («ENTWURF», when its template has it on); a
contract document never does — a contract is printed to be signed.

KAN-1695 (ADR-NEW-1695): a draft offer has no number, and the document the
seller checks before «Offerte generieren» is the one that is kept. So its
content holds `NUMBER_AT_PRINT` where the number stands, and the number is
filled in when the document is printed, as the watermark is: without one the
title says «Offerte» and a standard text's `{{document.number}}` that the
number follows.

KAN-1329 (FR-S-15; ADR-436): both documents say which car is sold — the
facts frozen in the deal's `vehicle_snapshot` (`services/car_facts.py`),
completed when an unsigned deal is printed; an older snapshot prints what it
holds — name the buyer at his domicile address (D-20), and carry the trade-in
car and the leasing figures alike. The day printed is the Swiss one.

KAN-1329 (ADR-437): the contract also prints its four legal texts above
the signatures — the warranty and payment line the seller picked, the
reservation of ownership and the general terms (`services/contract_terms.py`);
a signed contract prints the words it was signed with.

ADR-057: exactly one VAT line, computed at the dealership's own
dealer_settings.vat_rate — never a second source of truth, never a net
price, never a rate breakdown across multiple lines.
"""

import dataclasses
import datetime as dt
import re
import uuid
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.contact.public import domicile_address
from app.core.base import utcnow
from app.core.errors import ConflictError, NotFoundError
from app.core.i18n import SwissLanguage, format_currency_chf, format_date_ch, format_number_ch
from app.core.money import included_vat
from app.platform.public import (
    Addressee,
    ContentDefinition,
    DocumentLine,
    DocumentWatermark,
    KeyValueBlock,
    KeyValueRow,
    LineItemsBlock,
    LineStyle,
    ParagraphBlock,
    Placeholder,
    RenderedDocument,
    SignatureBlock,
    StandardTextAppliesTo,
    StandardTextCategory,
    StandardTextSlot,
    get_dealership_or_404,
    get_primary_location_id,
    get_reference_value_label,
    render_document,
    render_standard_text,
)
from app.sales.i18n import t
from app.sales.models.contract import ContractStatus, FinancingKind, SalesContract
from app.sales.models.contract_handover import SalesContractHandover
from app.sales.models.document import DocumentOwnerType, SalesDocument
from app.sales.models.line_item import LineItemKind, SalesLineItem
from app.sales.models.offer import OfferStatus, SalesOffer
from app.sales.models.version import SalesContractVersion, VersionKind
from app.sales.services.car_facts import bring_car_facts_up_to_date
from app.sales.services.contract_completeness import require_complete
from app.sales.services.contract_handover import handover_of
from app.sales.services.contract_terms import FrozenTerms, contract_text_values, printed_terms, terms_of
from app.sales.services.deal_editing import financing_of
from app.sales.services.deal_projection import upsert_deal_projection
from app.sales.services.document_basics import document_language, printed_day
from app.sales.services.priced_deal import (
    PricedDeal,
    line_item_owner_clause,
    require_no_live_contract,
    vehicle_condition,
)
from app.sales.services.trade_in import bring_trade_in_facts_up_to_date
from app.sales.services.versions import record_contract_version, record_offer_version

_CONDITIONS = frozenset({"new", "used", "demo", "tagesz"})

# Where a draft's document will name its offer's number (KAN-1695); `_with_offer_number` fills it.
NUMBER_AT_PRINT = "{{offer.number}}"


def _vehicle_blocks(
    deal: PricedDeal, *, language: SwissLanguage, equipment: Sequence[str] = ()
) -> list[KeyValueBlock | ParagraphBlock]:
    """KAN-1329: the car, by the facts frozen with the deal, a row for each
    one it holds, then its options. A condition is printed when it is one of
    Stock's four; a contract without a snapshot prints the name alone."""

    snapshot: dict[str, Any] = deal.vehicle_snapshot or {}
    registered = snapshot.get("firstRegistrationDate")
    mileage = snapshot.get("odometerKm")
    condition = vehicle_condition(deal)
    values = [
        ("vehicle.description", deal.vehicle_label or "—"),
        ("vehicle.vin", snapshot.get("vin")),
        ("vehicle.stammnummer", _printed_stammnummer(snapshot.get("stammnummer"))),
        ("vehicle.firstRegistration", format_date_ch(dt.date.fromisoformat(registered)) if registered else None),
        (
            "vehicle.mileage",
            t(language, "vehicle.mileageValue", km=format_number_ch(mileage)) if mileage is not None else None,
        ),
        ("vehicle.exteriorColour", snapshot.get("exteriorColour")),
        ("vehicle.condition", t(language, f"vehicle.condition.{condition}") if condition in _CONDITIONS else None),
    ]
    blocks: list[KeyValueBlock | ParagraphBlock] = [
        KeyValueBlock(
            heading=t(language, "vehicle.heading"),
            boxed=True,
            rows=[KeyValueRow(label=t(language, key), value=value) for key, value in values if value],
        )
    ]
    if equipment:
        blocks.append(KeyValueBlock(heading=t(language, "vehicle.equipment"), rows=[]))
        blocks.append(ParagraphBlock(text=" · ".join(equipment)))
    return blocks


def _printed_stammnummer(value: str | None) -> str | None:
    """As the Fahrzeugausweis prints it, 123.456.789 (the screens' `formatStammnummer`)."""

    if value is None or not re.fullmatch(r"[0-9]{9}", value):
        return value
    return f"{value[:3]}.{value[3:6]}.{value[6:]}"


def _trade_in_blocks(deal: PricedDeal, *, language: SwissLanguage) -> list[KeyValueBlock]:
    """KAN-1329 (FR-S-15's trade-in block): the car taken in trade and the
    value credited for it, as the deal holds them; none without one. The
    figure is the final trade-in offer, the one the price lines take off.
    KAN-1621: with the first registration and km its valuation holds."""

    if deal.trade_in_label is None and deal.trade_in_vin is None:
        return []
    registered, mileage = deal.trade_in_first_registration, deal.trade_in_mileage
    values = [
        ("tradeIn.description", deal.trade_in_label),
        ("tradeIn.vin", deal.trade_in_vin),
        ("vehicle.firstRegistration", format_date_ch(registered) if registered is not None else None),
        (
            "vehicle.mileage",
            t(language, "vehicle.mileageValue", km=format_number_ch(mileage)) if mileage is not None else None,
        ),
        ("tradeIn.value", format_currency_chf(deal.trade_in_value) if deal.trade_in_value is not None else None),
    ]
    return [
        KeyValueBlock(
            heading=t(language, "tradeIn.heading"),
            boxed=True,
            rows=[KeyValueRow(label=t(language, key), value=value) for key, value in values if value],
        )
    ]


def _compute_vat_amount(*, gross_price: Decimal, vat_rate: Decimal) -> Decimal:
    """gross_price already INCLUDES VAT (ADR-057 — one gross price, no net
    line) — this is the VAT component OF it, the same reverse-inclusive
    formula app.inventory.services.purchase::_compute_notional_input_tax
    uses for the fiktiver Vorsteuerabzug (a different figure, same math):
    amount = rate / (100 + rate) * gross_price, to the Rappen, half away from
    zero — taken from core money (KAN-824, ADR-215), never a re-summed total.
    """

    return included_vat(gross_price, vat_rate)


def _price_build_up_lines(
    *,
    base_price: Decimal | None,
    option_lines: Sequence[tuple[str, Decimal]] = (),
    options_total: Decimal | None,
    list_price: Decimal | None,
    accessory_lines: Sequence[tuple[str, Decimal]] = (),
    accessories_total: Decimal | None,
    discount_amount: Decimal | None,
    gross_price: Decimal | None,
    trade_in_value: Decimal | None,
    payable: Decimal | None,
    vat_rate: Decimal | None,
    language: SwissLanguage,
) -> list[DocumentLine]:
    """The confirmed live Preisaufbau tab's own line order — base -> options
    -> list -> accessories -> discount -> price -> (KAN-23) included VAT of
    that price (KAN-434) -> trade-in -> payable. NEVER margin, cost_basis, or
    trade_in_purchase_price (see module docstring).

    KAN-1329: a car priced without options has one price, so it prints one
    «Fahrzeugpreis». «Grundpreis» and «Listenpreis» are printed where they are
    two figures; on a used car «Listenpreis» would name its asking price by
    the word the car page keeps for the new-car catalogue price.
    """

    lines: list[DocumentLine] = []
    one_price = not option_lines and not options_total and (base_price is None or list_price in (None, base_price))
    if one_price:
        vehicle_price = list_price if list_price is not None else base_price
        if vehicle_price is not None:
            lines.append(
                DocumentLine(label=t(language, "priceBuildUp.vehiclePrice"), amount=vehicle_price, style=LineStyle.TOTAL)
            )
    elif base_price is not None:
        lines.append(DocumentLine(label=t(language, "priceBuildUp.basePrice"), amount=base_price))
    # C-F (KAN-10, FR-C-12) — a configured car's factory-option lines,
    # itemised: the configuration's price lines (options, colour and
    # wheels surcharges; empty for any other offer). Provider text as delivered
    # (ADR-044); the amount is each line's own net after its own discount,
    # so the lines add up to the total below.
    for label, amount in option_lines:
        lines.append(DocumentLine(label=label, amount=amount))
    if options_total is not None and options_total > 0:
        lines.append(
            DocumentLine(label=t(language, "priceBuildUp.optionsTotal"), amount=options_total, style=LineStyle.SUB)
        )
    if list_price is not None and not one_price:
        lines.append(
            DocumentLine(label=t(language, "priceBuildUp.listPrice"), amount=list_price, style=LineStyle.TOTAL)
        )
    # KAN-1329: each accessory by its name, at its own price after its own
    # discount; their sum when there is more than one. A contract that holds
    # the sum without its lines (priced without inputs) prints the sum.
    for label, amount in accessory_lines:
        lines.append(DocumentLine(label=label, amount=amount))
    if accessories_total is not None and accessories_total > 0 and len(accessory_lines) != 1:
        key = "priceBuildUp.accessoriesSubtotal" if accessory_lines else "priceBuildUp.accessoriesTotal"
        lines.append(DocumentLine(label=t(language, key), amount=accessories_total, style=LineStyle.SUB))
    if discount_amount is not None and discount_amount > 0:
        lines.append(DocumentLine(label=t(language, "priceBuildUp.discountAmount"), amount=-discount_amount))
    if gross_price is not None:
        lines.append(
            DocumentLine(label=t(language, "priceBuildUp.grossPrice"), amount=gross_price, style=LineStyle.GRAND)
        )
    # ADR-057: exactly one VAT line, informational — never a second price,
    # never added to or subtracted from the totals around it. Needs BOTH a
    # price to compute against and a configured rate; either missing
    # means no line at all, never a guessed rate.
    # KAN-68 / ADR-098 (Anto's ruling 2026-10-24): the base is ALWAYS the
    # full gross price, never payable. The sale and the trade-in are two
    # supplies (MWSTG Art. 24 Abs. 3); the trade-in pays part of the price,
    # it does not reduce it, and its own VAT is Stock's fiktiver
    # Vorsteuerabzug on the purchase side.
    # KAN-434 (Anto's ruling 2026-10-28, option A): the line sits directly
    # under the price it is the VAT of, before the trade-in and «Zu bezahlen»
    # — printed after «Zu bezahlen» it read as the VAT inside the payable.
    if gross_price is not None and vat_rate is not None:
        vat_amount = _compute_vat_amount(gross_price=gross_price, vat_rate=vat_rate)
        # KAN-68: .normalize() alone renders a whole-number rate (10, 20.00)
        # in scientific notation (1E+1, 2E+1) — Dealership.vat_rate has no
        # format constraint stopping a dealer entering one. format(..., "f")
        # forces fixed-point on the normalized value, trailing zeros still
        # stripped (10.50 -> "10.5"), never exponential.
        rate_label = format(vat_rate.normalize(), "f")
        lines.append(
            DocumentLine(
                label=t(language, "priceBuildUp.includedVat", rate=rate_label), amount=vat_amount, style=LineStyle.SUB
            )
        )
    if trade_in_value is not None:
        lines.append(DocumentLine(label=t(language, "priceBuildUp.tradeInValue"), amount=-trade_in_value))
    if payable is not None:
        lines.append(
            DocumentLine(label=t(language, "priceBuildUp.payable"), amount=payable, style=LineStyle.GRAND)
        )
    return lines


def build_offer_content(
    offer: SalesOffer,
    *,
    language: SwissLanguage,
    vat_rate: Decimal | None,
    option_lines: Sequence[tuple[str, Decimal]] = (),
    accessory_lines: Sequence[tuple[str, Decimal]] = (),
    equipment: Sequence[str] = (),
    address: Sequence[str] = (),
    intro: str | None = None,
    footer: str | None = None,
) -> ContentDefinition:
    """`language` is the CONTACT's correspondence language (offer.
    contact_language), passed explicitly by the caller — never read from
    ambient/UI-locale context, which is what makes "wrong language on the
    document" structurally impossible. `vat_rate` is the dealership's own
    dealer_settings.vat_rate at generation time, also passed explicitly
    (this function does no lookup of its own) so a later rate change
    never alters an already-generated document. `intro` and `footer` are
    the offer's standard texts, already rendered (KAN-208,
    `offer_standard_texts`); None prints none. `accessory_lines`, `equipment`
    and `address` (KAN-1329) are read by the caller too, `address` being the
    lines under the buyer's name.
    """

    intro_blocks = [ParagraphBlock(text=intro)] if intro else []
    return ContentDefinition(
        title=t(language, "offer.title", number=offer.offer_number or NUMBER_AT_PRINT),
        metadata=[KeyValueRow(label=t(language, "date"), value=printed_day())],
        addressee=Addressee(lines=[offer.contact_label or "—", *address]),
        footer_text=footer,
        blocks=[
            *intro_blocks,
            *_vehicle_blocks(offer, language=language, equipment=equipment),
            LineItemsBlock(
                lines=_price_build_up_lines(
                    base_price=offer.base_price,
                    option_lines=option_lines,
                    options_total=offer.options_total,
                    list_price=offer.list_price,
                    accessory_lines=accessory_lines,
                    accessories_total=offer.accessories_total,
                    discount_amount=offer.discount_amount,
                    gross_price=offer.gross_price,
                    trade_in_value=offer.trade_in_value,
                    payable=offer.payable,
                    vat_rate=vat_rate,
                    language=language,
                )
            ),
            *_trade_in_blocks(offer, language=language),
            *_leasing_blocks(offer, language=language),
            # KAN-206: the responsible seller signs the offer — named under
            # the line, their signature image above it at print time.
            SignatureBlock(
                labels=[offer.owner_label or t(language, "signature.seller")],
                signer_user_ids=[offer.owner_user_id],
            ),
        ],
    )


def build_contract_content(
    contract: SalesContract,
    *,
    language: SwissLanguage,
    vat_rate: Decimal | None,
    accessory_lines: Sequence[tuple[str, Decimal]] = (),
    equipment: Sequence[str] = (),
    address: Sequence[str] = (),
    footer: str | None = None,
    handover: SalesContractHandover | None = None,
    terms: FrozenTerms | None = None,
    at: dt.datetime | None = None,
) -> ContentDefinition:
    """See build_offer_content's own docstring — same explicit-language,
    explicit-rate posture. `footer` is the contract's footer standard text,
    already rendered (KAN-208, `contract_footer`); None prints none.
    `handover` is the contract's agreed handover (KAN-1375), read by the
    caller: its day prints under the price when one is set (KAN-1563).
    `terms` are the contract's legal texts, already rendered or signed
    (`contract_terms.terms_of`); a place without a text prints nothing.
    `at` is the moment it is printed, now unless given: its day is in the head.
    """

    return ContentDefinition(
        title=t(language, "contract.title", number=contract.contract_number),
        metadata=[KeyValueRow(label=t(language, "date"), value=printed_day(at))],
        addressee=Addressee(lines=[contract.contact_label or "—", *address]),
        footer_text=footer,
        blocks=[
            *_vehicle_blocks(contract, language=language, equipment=equipment),
            LineItemsBlock(
                lines=_price_build_up_lines(
                    base_price=contract.base_price,
                    options_total=contract.options_total,
                    list_price=contract.list_price,
                    accessory_lines=accessory_lines,
                    accessories_total=contract.accessories_total,
                    discount_amount=contract.discount_amount,
                    gross_price=contract.gross_price,
                    trade_in_value=contract.trade_in_value,
                    payable=contract.payable,
                    vat_rate=vat_rate,
                    language=language,
                )
            ),
            *_trade_in_blocks(contract, language=language),
            *_leasing_blocks(contract, language=language),
            *_handover_blocks(handover, language=language),
            # KAN-1329 (Anto, 2026-12-22, A): what both sides sign stands above their signatures.
            *(
                ParagraphBlock(heading=t(language, f"terms.{slot.value}"), text=text)
                for slot, text in printed_terms(terms or {})
            ),
            # KAN-1563 (Anto, 24.12.2026, A): the real day of a signature on paper is
            # written on the paper — a blank «Ort, Datum» line above each signature.
            SignatureBlock(labels=[t(language, "signature.placeAndDate"), t(language, "signature.placeAndDate")]),
            # KAN-206: the buyer signs by hand; the seller's line carries the
            # responsible seller's signature image at print time (Q2 A).
            SignatureBlock(
                labels=[t(language, "signature.buyer"), t(language, "signature.seller")],
                signer_user_ids=[None, contract.owner_user_id],
            ),
        ],
    )


def _handover_blocks(handover: SalesContractHandover | None, *, language: SwissLanguage) -> list[KeyValueBlock]:
    """KAN-1563 — the agreed delivery day (KAN-1375's «Übergabe am»), with its time and the
    mark «voraussichtlich» when set; none while no day is agreed."""

    if handover is None or handover.delivery_date is None:
        return []
    value = format_date_ch(handover.delivery_date)
    if handover.delivery_time is not None:
        value = t(language, "handover.dateTime", date=value, time=handover.delivery_time.strftime("%H:%M"))
    if handover.delivery_tentative:
        value = t(language, "handover.tentative", value=value)
    return [KeyValueBlock(rows=[KeyValueRow(label=t(language, "handover.date"), value=value)])]


def _leasing_blocks(deal: PricedDeal, *, language: SwissLanguage) -> list[KeyValueBlock]:
    """KAN-943 — a leasing deal prints the leasing figures it holds, under the
    price, in the contact's language; a cash sale prints none. KAN-1329: the
    offer alike, by the one rule that makes its contract a leasing contract
    (`financing_of`: a term). The figures are free inputs (S-D03): they sit
    beside the price, never in it."""

    financing = deal.financing if isinstance(deal, SalesContract) else financing_of(deal)
    if financing != FinancingKind.LEASING:
        return []
    rows = []
    if deal.leasing_down_payment is not None:
        rows.append(
            KeyValueRow(
                label=t(language, "leasing.downPayment"), value=format_currency_chf(deal.leasing_down_payment)
            )
        )
    if deal.leasing_term_months is not None:
        rows.append(
            KeyValueRow(
                label=t(language, "leasing.term"),
                value=t(language, "leasing.termValue", months=format_number_ch(deal.leasing_term_months)),
            )
        )
    if deal.leasing_km_per_year is not None:
        rows.append(
            KeyValueRow(
                label=t(language, "leasing.kmPerYear"),
                value=t(language, "leasing.kmPerYearValue", km=format_number_ch(deal.leasing_km_per_year)),
            )
        )
    return [KeyValueBlock(heading=t(language, "leasing.heading"), boxed=True, rows=rows)] if rows else []


def _next_version(db: Session, *, tenant_id: uuid.UUID, owner_type: DocumentOwnerType, owner_id: uuid.UUID) -> int:
    current_max = db.scalar(
        select(func.max(SalesDocument.version)).where(
            SalesDocument.tenant_id == tenant_id,
            SalesDocument.owner_type == owner_type,
            SalesDocument.owner_id == owner_id,
        )
    )
    return (current_max or 0) + 1


def _included_option_lines(db: Session, *, offer: SalesOffer, language: SwissLanguage) -> list[tuple[str, Decimal]]:
    """C-F (KAN-10, FR-C-12): a configured car's price lines are itemised on
    its document. Only for an offer built in the configurator — a stock
    offer's document (Path A, out of this change's scope) is unchanged."""

    if offer.configuration_id is None:
        return []
    rows = db.scalars(
        select(SalesLineItem)
        .where(
            SalesLineItem.offer_id == offer.id,
            SalesLineItem.kind == LineItemKind.FACTORY_OPTION,
            SalesLineItem.included.is_(True),
        )
        .order_by(SalesLineItem.position, SalesLineItem.id)
    ).all()
    return [
        (_line_label(row, language), (row.unit_price * row.quantity) - (row.discount_resolved_amount or Decimal(0)))
        for row in rows
    ]


def _accessory_lines(db: Session, *, deal: PricedDeal) -> list[tuple[str, Decimal]]:
    """KAN-1329: the deal's accessories as the seller named them (one typed
    text, FR-S-21), a quantity above one in front, each after its own discount."""

    rows = db.scalars(
        select(SalesLineItem)
        .where(
            line_item_owner_clause(deal),
            SalesLineItem.kind == LineItemKind.ACCESSORY,
            SalesLineItem.included.is_(True),
        )
        .order_by(SalesLineItem.position, SalesLineItem.id)
    ).all()
    return [
        (
            f"{row.quantity} × {row.label}" if row.quantity > 1 else row.label,
            (row.unit_price * row.quantity) - (row.discount_resolved_amount or Decimal(0)),
        )
        for row in rows
    ]


def _equipment(
    db: Session, *, deal: PricedDeal, language: SwissLanguage, option_lines: Sequence[tuple[str, Decimal]] = ()
) -> list[str]:
    """KAN-1329: the options frozen with the car, in the document's language.
    Left out: one the seller took off this deal (its line is deselected,
    FR-S-07, so the paper must not promise it), and one the price lines
    already name."""

    taken_off = db.execute(
        select(SalesLineItem.code, SalesLineItem.label).where(
            line_item_owner_clause(deal),
            SalesLineItem.kind == LineItemKind.FACTORY_OPTION,
            SalesLineItem.included.is_(False),
        )
    ).all()
    codes, labels = {row.code for row in taken_off if row.code}, {row.label for row in taken_off}
    itemised = {label for label, _ in option_lines}
    printed: list[str] = []
    for entry in (deal.vehicle_snapshot or {}).get("equipment") or []:
        if entry.get("code") in codes or entry["label"][:200] in labels:
            continue
        text = (entry.get("labels") or {}).get(language.value) or entry["label"]
        if text[:200] not in itemised:
            printed.append(text)
    return printed


def _buyer_address(
    db: Session, *, deal: PricedDeal, group_id: uuid.UUID, language: SwissLanguage
) -> list[str]:
    """KAN-1329: the lines under the buyer's name — his domicile address (the
    one a contract cannot be signed without, D-20), read when the document is
    made and frozen in it. An addition, street and number, postal code and
    locality; the country, in the document's language, only abroad. None while
    Contacts holds no usable one: an offer is never blocked by it."""

    if deal.contact_id is None:
        return []
    try:
        address = domicile_address(db, group_id=group_id, contact_id=deal.contact_id)
    except NotFoundError:
        # A dangling contact is the nightly reference check's to report; the
        # deal's own copy of the name still prints.
        return []
    if address is None:
        return []
    country = None
    if address.country != "CH":
        country = (
            get_reference_value_label(db, list_code="country", value_code=address.country, language=language)
            or address.country
        )
    lines = [
        address.line2,
        f"{address.street} {address.house_number}",
        f"{address.postal_code} {address.locality}",
        country,
    ]
    return [line.strip() for line in lines if line and line.strip()]


def _contract_buyer_address(
    db: Session, *, contract: SalesContract, group_id: uuid.UUID, language: SwissLanguage
) -> list[str]:
    """KAN-1623: a pending contract names the buyer at his domicile as it is now; a signed one
    where it was on the signed paper — the confirmed version's lines — so two prints of it never
    differ by a move. A contract signed before that version held an address prints the current one."""

    if contract.status != ContractStatus.PENDING:
        signed = db.scalar(
            select(SalesContractVersion.buyer_address).where(
                SalesContractVersion.tenant_id == contract.tenant_id,
                SalesContractVersion.contract_id == contract.id,
                SalesContractVersion.kind == VersionKind.CONFIRMED,
            )
        )
        if signed is not None:
            return list(signed)
    return _buyer_address(db, deal=contract, group_id=group_id, language=language)


def printed_buyer_address(content: ContentDefinition) -> list[str]:
    """The lines a print sets under the buyer's name (the first addressee line is the name)."""

    return list(content.addressee.lines[1:]) if content.addressee is not None else []


def _line_label(row: SalesLineItem, language: SwissLanguage) -> str:
    """KAN-595 — the option's text in the document's language as the provider
    delivered it, else the delivered default (`label`). Provider text, not a
    locale key: never a loud marker."""

    return getattr(row, f"label_{language.value}", None) or row.label


def offer_placeholder_values(offer: SalesOffer) -> dict[str, str | None]:
    """The facts Sales supplies to the offer's standard texts. The seller is
    the responsible seller (none on an unassigned offer); the vehicle its
    label. Platform fills the Betrieb's name and phone itself. A token whose
    value is None fails the render, by A-RULE-4; a draft's number is not
    missing, it follows (`NUMBER_AT_PRINT`)."""

    return {
        Placeholder.DOCUMENT_NUMBER.value: offer.offer_number or NUMBER_AT_PRINT,
        Placeholder.DOCUMENT_DATE.value: printed_day(),
        Placeholder.VEHICLE_MAKE_MODEL.value: offer.vehicle_label,
        Placeholder.USER_FULL_NAME.value: offer.owner_label,
    }


def offer_standard_texts(db: Session, *, offer: SalesOffer, language: SwissLanguage) -> tuple[str | None, str | None]:
    """The offer's introduction and footer, through platform's resolver."""

    values = offer_placeholder_values(offer)
    rendered = [
        render_standard_text(
            db,
            dealership_id=offer.tenant_id,
            category=StandardTextCategory.DOCUMENT,
            applies_to=StandardTextAppliesTo.OFFER,
            slot=slot,
            language=language,
            values=values,
        )
        for slot in (StandardTextSlot.INTRO, StandardTextSlot.FOOTER)
    ]
    intro, footer = (text.text if text is not None else None for text in rendered)
    return intro, footer


def contract_footer(
    db: Session, *, contract: SalesContract, language: SwissLanguage, at: dt.datetime | None = None
) -> str | None:
    """The contract's footer (`contract` / `footer`), through platform's
    resolver — the footer the contract printed from the document template
    before KAN-208 is the Betrieb's default footer text since then. `at` is
    the moment the document is printed, now unless given."""

    rendered = render_standard_text(
        db,
        dealership_id=contract.tenant_id,
        category=StandardTextCategory.DOCUMENT,
        applies_to=StandardTextAppliesTo.CONTRACT,
        slot=StandardTextSlot.FOOTER,
        language=language,
        values=contract_text_values(contract, at=at),
    )
    return rendered.text if rendered is not None else None


def _print_location(db: Session, *, tenant_id: uuid.UUID, seller_id: uuid.UUID | None) -> uuid.UUID | None:
    """KAN-717 (Anto, 2026-11-15, B): an offer or contract prints for its
    responsible seller's primary location in this Betrieb; with no seller, or
    none there, for the seat (None). Read once, when the document is made."""

    if seller_id is None:
        return None
    return get_primary_location_id(db, dealership_id=tenant_id, user_id=seller_id)


def generate_offer_document(db: Session, *, offer: SalesOffer, actor_id: uuid.UUID | None) -> SalesDocument:
    # KAN-495 (Anto, 2026-10-29, option a): an offer with a live contract
    # prints no new offer document — the contract is the live record (ADR-083)
    # and a fresh offer print could differ from what the contact signs.
    require_no_live_contract(db, offer)
    if offer.status == OfferStatus.CANCELLED:
        # KAN-1034: a cancelled offer is closed (KAN-921) — no new print of
        # it; the ones made before stay listed. The route holds its row lock.
        raise ConflictError(
            f"{offer.named} is cancelled; no document can be generated from it.",
            details={"reason": "offer_cancelled", "offerNumber": offer.offer_number},
        )
    language = document_language(db, tenant_id=offer.tenant_id, contact_language=offer.contact_language)
    dealership = get_dealership_or_404(db, offer.tenant_id)
    # An offer is never signed: every print names the car as it is known now (KAN-1329).
    bring_car_facts_up_to_date(db, deal=offer)
    bring_trade_in_facts_up_to_date(db, deal=offer)  # KAN-1621
    intro, footer = offer_standard_texts(db, offer=offer, language=language)
    option_lines = _included_option_lines(db, offer=offer, language=language)
    content = build_offer_content(
        offer,
        language=language,
        vat_rate=dealership.vat_rate,
        option_lines=option_lines,
        accessory_lines=_accessory_lines(db, deal=offer),
        equipment=_equipment(db, deal=offer, language=language, option_lines=option_lines),
        address=_buyer_address(db, deal=offer, group_id=dealership.dealer_group_id, language=language),
        intro=intro,
        footer=footer,
    )
    document = SalesDocument(
        tenant_id=offer.tenant_id,
        owner_type=DocumentOwnerType.OFFER,
        owner_id=offer.id,
        version=_next_version(db, tenant_id=offer.tenant_id, owner_type=DocumentOwnerType.OFFER, owner_id=offer.id),
        correspondence_language=language.value,
        content_definition=content.model_dump(mode="json"),
        rendered_at=utcnow(),
        rendered_by=actor_id,
        location_id=_print_location(db, tenant_id=offer.tenant_id, seller_id=offer.owner_user_id),
    )
    db.add(document)
    db.flush()
    # FR-S-13 (KAN-928 PR-3): a version is written on generation, in the document's transaction.
    record_offer_version(db, offer=offer, actor_id=actor_id, document_id=document.id)
    # The grid's document count is the deal row's (ADR-060): a new document
    # moves it, in the same transaction (KAN-408).
    upsert_deal_projection(db, offer=offer)
    db.commit()
    db.refresh(document)
    return document


def generate_contract_document(db: Session, *, contract: SalesContract, actor_id: uuid.UUID | None) -> SalesDocument:
    if contract.status == ContractStatus.CANCELLED:
        # KAN-1047 (Anto, 2026-12-15, option A): a cancelled contract is
        # closed — no new print of it; the ones made before stay listed. The
        # same rule as KAN-1034's for a cancelled offer.
        raise ConflictError(
            f"Contract {contract.contract_number} is cancelled; no document can be generated from it.",
            details={"reason": "contract_cancelled", "contractNumber": contract.contract_number},
        )
    # KAN-67 — a contract with no vehicle or no price is refused by reason,
    # never rendered as an empty document; the same rule confirmation uses.
    require_complete(contract, action="printed")
    document = write_contract_document(db, contract=contract, actor_id=actor_id)
    upsert_deal_projection(db, contract=contract)  # the grid's document count (KAN-408)
    db.commit()
    db.refresh(document)
    return document


@dataclasses.dataclass(frozen=True)
class ContractPrint:
    """What stands on a contract's document: its content, the language it is in, and the location
    whose letterhead it prints under (KAN-717; None is the seat). Two that are equal print the
    same: an amount is compared as a number, never as its text. `terms` are the legal texts by
    place, for the version beside the document (KAN-1329); their words are compared in `content`."""

    language: SwissLanguage
    content: ContentDefinition
    location_id: uuid.UUID | None
    terms: FrozenTerms = dataclasses.field(default_factory=dict, compare=False)

    @classmethod
    def of(cls, document: SalesDocument) -> "ContractPrint":
        return cls(
            language=SwissLanguage(document.correspondence_language),
            content=ContentDefinition.model_validate(document.content_definition),
            location_id=document.location_id,
        )


def print_contract(db: Session, contract: SalesContract, *, at: dt.datetime) -> ContractPrint:
    """What the contract's document would say now if it were printed at `at` (its head and
    `{{document.date}}` name that day). Reads only. Refused here: a standard text's token nobody
    can fill (422, A-RULE-4), a legal text the Betrieb no longer has (409, `contract_terms`)."""

    language = document_language(db, tenant_id=contract.tenant_id, contact_language=contract.contact_language)
    dealership = get_dealership_or_404(db, contract.tenant_id)
    footer = contract_footer(db, contract=contract, language=language, at=at)
    terms = terms_of(db, contract, at=at)
    return ContractPrint(
        language=language,
        content=build_contract_content(
            contract,
            language=language,
            vat_rate=dealership.vat_rate,
            accessory_lines=_accessory_lines(db, deal=contract),
            equipment=_equipment(db, deal=contract, language=language),
            address=_contract_buyer_address(
                db, contract=contract, group_id=dealership.dealer_group_id, language=language
            ),
            footer=footer,
            handover=handover_of(db, contract),
            terms=terms,
            at=at,
        ),
        location_id=_print_location(db, tenant_id=contract.tenant_id, seller_id=contract.owner_user_id),
        terms=terms,
    )


def write_contract_document(db: Session, *, contract: SalesContract, actor_id: uuid.UUID | None) -> SalesDocument:
    """The contract's next document and the version beside it, in the caller's transaction: the
    caller projects the deal row and commits. `generate_contract_document` is the button's door,
    `contract_document.py` the creation's and the confirmation's (KAN-955)."""

    if contract.status == ContractStatus.PENDING:
        # KAN-1329, KAN-1621; a signed contract stays as signed.
        bring_car_facts_up_to_date(db, deal=contract)
        bring_trade_in_facts_up_to_date(db, deal=contract)
    now = utcnow()
    printed = print_contract(db, contract, at=now)
    document = SalesDocument(
        tenant_id=contract.tenant_id,
        owner_type=DocumentOwnerType.CONTRACT,
        owner_id=contract.id,
        version=_next_version(
            db, tenant_id=contract.tenant_id, owner_type=DocumentOwnerType.CONTRACT, owner_id=contract.id
        ),
        correspondence_language=printed.language.value,
        content_definition=printed.content.model_dump(mode="json"),
        rendered_at=now,
        rendered_by=actor_id,
        location_id=printed.location_id,
    )
    db.add(document)
    db.flush()
    # FR-S-13 (KAN-928 PR-3): a version is written on generation, in the document's transaction.
    record_contract_version(
        db, contract=contract, actor_id=actor_id, kind=VersionKind.GENERATED, document_id=document.id,
        terms=printed.terms,
    )
    db.flush()  # the signing counts its own version after this one
    return document


def list_documents(
    db: Session, *, tenant_id: uuid.UUID, owner_type: DocumentOwnerType, owner_id: uuid.UUID
) -> list[SalesDocument]:
    return list(
        db.scalars(
            select(SalesDocument)
            .where(
                SalesDocument.tenant_id == tenant_id,
                SalesDocument.owner_type == owner_type,
                SalesDocument.owner_id == owner_id,
            )
            .order_by(SalesDocument.version.desc())
        ).all()
    )


def get_document_or_404(db: Session, *, tenant_id: uuid.UUID, document_id: uuid.UUID) -> SalesDocument:
    from app.core.errors import NotFoundError

    document = db.scalar(
        select(SalesDocument).where(SalesDocument.id == document_id, SalesDocument.tenant_id == tenant_id)
    )
    if document is None or _owner_deleted(db, document):
        raise NotFoundError(f"Document {document_id} was not found.")
    return document


def _owner_deleted(db: Session, document: SalesDocument) -> bool:
    """KAN-928 PR-2: a deleted offer's documents are gone with it — every
    read, download, send and secure link answers as for no document."""

    if document.owner_type != DocumentOwnerType.OFFER:
        return False
    return (
        db.scalar(
            select(SalesOffer.id).where(
                SalesOffer.id == document.owner_id,
                SalesOffer.tenant_id == document.tenant_id,
                SalesOffer.deleted_at.is_(None),
            )
        )
        is None
    )


def render_document_pdf(db: Session, *, document: SalesDocument, dealership_id: uuid.UUID) -> bytes:
    """Deterministic re-render from the FROZEN content_definition — never
    from live offer/contract data. A reprint after the dealership changes
    its own letterhead is not byte-identical (stationery is current); the
    content itself never changes (Open Item O-6), but for the number of an
    offer whose document was made while it was a draft (KAN-1695).
    """

    content = ContentDefinition.model_validate(document.content_definition)
    language = SwissLanguage(document.correspondence_language)
    is_draft = False
    if document.owner_type == DocumentOwnerType.OFFER:
        is_draft, number = _offer_at_print(db, document)
        content = _with_offer_number(content, language=language, number=number)
    return render_document(
        db,
        dealership_id=dealership_id,
        correspondence_language=language,
        content=content,
        watermark=DocumentWatermark.DRAFT if is_draft else None,
        location_id=document.location_id,
    )


def _offer_at_print(db: Session, document: SalesDocument) -> tuple[bool, str | None]:
    """Whether the document's offer is a draft, and its number, read when the document is printed:
    the same document prints clean (KAN-206) and with its number (KAN-1695) once the offer is
    generated. A contract's document is never a draft and always has its number."""

    row = db.execute(
        select(SalesOffer.status, SalesOffer.offer_number).where(
            SalesOffer.id == document.owner_id, SalesOffer.tenant_id == document.tenant_id
        )
    ).one_or_none()
    return (row.status == OfferStatus.DRAFT, row.offer_number) if row is not None else (False, None)


def _with_offer_number(content: ContentDefinition, *, language: SwissLanguage, number: str | None) -> ContentDefinition:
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


def _filename(number: str | None, version: int) -> str:
    """The linked PDF's file name: the offer's or contract's number (a range
    may print `/`, which a file name cannot hold) and the document version."""

    safe = re.sub(r"[^A-Za-z0-9._-]", "-", number or "") or "document"
    return f"{safe}-v{version}.pdf"


def _linked_document(
    db: Session, tenant_id: uuid.UUID, document_id: uuid.UUID, *, owner_type: DocumentOwnerType
) -> RenderedDocument | None:
    """KAN-217 PR-4: Sales' document source for a secure link — the document
    `document_id` of `tenant_id`, of this owner type, rendered exactly as the
    signed-in download renders it; None when that Betrieb holds no such
    document (a link never reads outside the Betrieb that issued it)."""

    document = db.scalar(
        select(SalesDocument).where(
            SalesDocument.id == document_id,
            SalesDocument.tenant_id == tenant_id,
            SalesDocument.owner_type == owner_type,
        )
    )
    if document is None or _owner_deleted(db, document):
        return None
    owner_model = SalesOffer if owner_type == DocumentOwnerType.OFFER else SalesContract
    number_column = SalesOffer.offer_number if owner_type == DocumentOwnerType.OFFER else SalesContract.contract_number
    number = db.scalar(
        select(number_column).where(owner_model.id == document.owner_id, owner_model.tenant_id == tenant_id)
    )
    pdf = render_document_pdf(db, document=document, dealership_id=tenant_id)
    return RenderedDocument(pdf=pdf, filename=_filename(number, document.version))


def linked_offer_document(db: Session, tenant_id: uuid.UUID, document_id: uuid.UUID) -> RenderedDocument | None:
    return _linked_document(db, tenant_id, document_id, owner_type=DocumentOwnerType.OFFER)


def linked_contract_document(db: Session, tenant_id: uuid.UUID, document_id: uuid.UUID) -> RenderedDocument | None:
    return _linked_document(db, tenant_id, document_id, owner_type=DocumentOwnerType.CONTRACT)
