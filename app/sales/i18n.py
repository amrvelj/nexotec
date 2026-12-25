"""The offer/contract PRINTED-DOCUMENT vocabulary (KAN-23, WP-8, ADR-044).

ADR-044's tier decision, made explicit: these ~14 strings are UI chrome —
fixed, identical for every dealership, never admin-editable — not
canonical reference data (the `reference_list`/`reference_value` DB
tables) and not per-dealership wording (the header note on
`app.platform.documents.models.document_template.DocumentTemplate`, and since KAN-208
the standard-text library — the offer's introduction and footer — which a
dealer DOES customize per language). UI chrome
lives in the code repository as static data, same tier the frontend's own
`frontend/apps/dms/src/i18n/locales/{de,en,fr,it}/` already occupies
— this is that same convention's backend, sales-owned counterpart, not a
new pattern.

Consumed by app.sales.services.document at GENERATION time (never at
render time) — the contact's correspondence language, never the
generating seller's own UI language, and the result is frozen into
SalesDocument.content_definition permanently (ADR-041's own "frozen
once" posture, applied here to document TEXT rather than a vehicle
snapshot). A later change to this file never alters an already-generated
document.
"""

from app.core.i18n import SwissLanguage

DocumentStrings = dict[str, str]

_STRINGS: dict[SwissLanguage, DocumentStrings] = {
    SwissLanguage.DE: {
        "offer.title": "Offerte {number}",
        "contract.title": "Kaufvertrag {number}",
        "date": "Datum",
        "vehicle.heading": "Fahrzeug",
        # KAN-206: the signature lines' labels (Q2 A).
        "signature.buyer": "Käufer",
        "signature.placeAndDate": "Ort, Datum",
        "handover.date": "Übergabe am",
        "handover.dateTime": "{date}, {time} Uhr",
        "handover.tentative": "{value} (voraussichtlich)",
        "signature.seller": "Verkäufer",
        "priceBuildUp.basePrice": "Grundpreis",
        "priceBuildUp.optionsTotal": "Optionen total",
        "priceBuildUp.listPrice": "Listenpreis",
        "priceBuildUp.accessoriesTotal": "Zubehör",
        "priceBuildUp.discountAmount": "Rabatt",
        "priceBuildUp.grossPrice": "Verkaufspreis",
        "priceBuildUp.tradeInValue": "Eintauschfahrzeug",
        "priceBuildUp.payable": "Zu bezahlen",
        # {rate} is the dealership's own dealer_settings.vat_rate,
        # formatted by the caller — never a second source of truth for it.
        "priceBuildUp.includedVat": "Enthaltene MWST ({rate}%)",
        # KAN-943: the leasing figures, printed on a leasing contract only.
        "leasing.heading": "Leasing",
        "leasing.downPayment": "Anzahlung",
        "leasing.term": "Laufzeit",
        "leasing.termValue": "{months} Monate",
        "leasing.kmPerYear": "Kilometer pro Jahr",
        "leasing.kmPerYearValue": "{km} km",
    },
    SwissLanguage.FR: {
        "offer.title": "Offre {number}",
        "contract.title": "Contrat de vente {number}",
        "date": "Date",
        "vehicle.heading": "Véhicule",
        # KAN-206: the signature lines' labels (Q2 A).
        "signature.buyer": "Acheteur",
        "signature.placeAndDate": "Lieu, date",
        "handover.date": "Remise le",
        "handover.dateTime": "{date}, {time}",
        "handover.tentative": "{value} (provisoire)",
        "signature.seller": "Vendeur",
        "priceBuildUp.basePrice": "Prix de base",
        "priceBuildUp.optionsTotal": "Total des options",
        "priceBuildUp.listPrice": "Prix catalogue",
        "priceBuildUp.accessoriesTotal": "Accessoires",
        "priceBuildUp.discountAmount": "Remise",
        "priceBuildUp.grossPrice": "Prix de vente",
        "priceBuildUp.tradeInValue": "Véhicule de reprise",
        "priceBuildUp.payable": "Montant à payer",
        "priceBuildUp.includedVat": "TVA incluse ({rate}%)",
        # KAN-943: the leasing figures, printed on a leasing contract only.
        "leasing.heading": "Leasing",
        "leasing.downPayment": "Acompte",
        "leasing.term": "Durée",
        "leasing.termValue": "{months} mois",
        "leasing.kmPerYear": "Kilomètres par an",
        "leasing.kmPerYearValue": "{km} km",
    },
    SwissLanguage.IT: {
        "offer.title": "Offerta {number}",
        "contract.title": "Contratto di vendita {number}",
        "date": "Data",
        "vehicle.heading": "Veicolo",
        # KAN-206: the signature lines' labels (Q2 A).
        "signature.buyer": "Acquirente",
        "signature.placeAndDate": "Luogo, data",
        "handover.date": "Consegna il",
        "handover.dateTime": "{date}, ore {time}",
        "handover.tentative": "{value} (provvisoria)",
        "signature.seller": "Venditore",
        "priceBuildUp.basePrice": "Prezzo base",
        "priceBuildUp.optionsTotal": "Totale opzioni",
        "priceBuildUp.listPrice": "Prezzo di listino",
        "priceBuildUp.accessoriesTotal": "Accessori",
        "priceBuildUp.discountAmount": "Sconto",
        "priceBuildUp.grossPrice": "Prezzo di vendita",
        "priceBuildUp.tradeInValue": "Veicolo permutato",
        "priceBuildUp.payable": "Importo da pagare",
        "priceBuildUp.includedVat": "IVA inclusa ({rate}%)",
        # KAN-943: the leasing figures, printed on a leasing contract only.
        "leasing.heading": "Leasing",
        "leasing.downPayment": "Acconto",
        "leasing.term": "Durata",
        "leasing.termValue": "{months} mesi",
        "leasing.kmPerYear": "Chilometri all'anno",
        "leasing.kmPerYearValue": "{km} km",
    },
    SwissLanguage.EN: {
        "offer.title": "Offer {number}",
        "contract.title": "Purchase contract {number}",
        "date": "Date",
        "vehicle.heading": "Vehicle",
        # KAN-206: the signature lines' labels (Q2 A).
        "signature.buyer": "Buyer",
        "signature.placeAndDate": "Place, date",
        "handover.date": "Handover on",
        "handover.dateTime": "{date}, {time}",
        "handover.tentative": "{value} (provisional)",
        "signature.seller": "Seller",
        "priceBuildUp.basePrice": "Base price",
        "priceBuildUp.optionsTotal": "Options total",
        "priceBuildUp.listPrice": "List price",
        "priceBuildUp.accessoriesTotal": "Accessories",
        "priceBuildUp.discountAmount": "Discount",
        "priceBuildUp.grossPrice": "Sale price",
        "priceBuildUp.tradeInValue": "Trade-in vehicle",
        "priceBuildUp.payable": "Amount payable",
        "priceBuildUp.includedVat": "VAT included ({rate}%)",
        # KAN-943: the leasing figures, printed on a leasing contract only.
        "leasing.heading": "Leasing",
        "leasing.downPayment": "Down payment",
        "leasing.term": "Term",
        "leasing.termValue": "{months} months",
        "leasing.kmPerYear": "Kilometres per year",
        "leasing.kmPerYearValue": "{km} km",
    },
}

# Every language must define exactly the same key set — a missing key is
# a build-time bug (this module's own test asserts it), never a runtime
# fallback to German (CLAUDE.md's own i18n rule: "a missing key renders a
# loud marker and never a German fallback" — for a document that goes to
# a contact, the loud marker IS the ValueError from t() below, since
# there is no on-screen UI to render a marker into).
_KEYS = set(_STRINGS[SwissLanguage.DE])


def t(language: SwissLanguage, key: str, **kwargs: str) -> str:
    """Look up one document string, formatted with kwargs (e.g.
    `number=offer.offer_number`, `rate=formatted_vat_rate`). Raises,
    never falls back — a document generated with a missing key is a bug
    to fix before shipping, not a document to send with a placeholder in
    it.
    """

    try:
        template = _STRINGS[language][key]
    except KeyError as exc:
        raise KeyError(f"No document string {key!r} for language {language.value!r}") from exc
    return template.format(**kwargs)
