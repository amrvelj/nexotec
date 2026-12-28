"""The offer/contract PRINTED-DOCUMENT vocabulary (KAN-23, WP-8, ADR-044).

ADR-044's tier decision, made explicit: these strings are UI chrome —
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
        # KAN-1695: a draft's document, printed before the offer has its number.
        "offer.titleWithoutNumber": "Offerte",
        "offer.numberFollows": "(Nummer folgt)",
        "contract.title": "Kaufvertrag {number}",
        "date": "Datum",
        "vehicle.heading": "Fahrzeug",
        # KAN-1329: which car it is, in the words of the Stock and vehicle screens.
        "vehicle.description": "Bezeichnung",
        "vehicle.vin": "VIN",
        "vehicle.stammnummer": "Stammnummer",
        "vehicle.firstRegistration": "Erstinverkehrsetzung",
        "vehicle.mileage": "Kilometerstand",
        "vehicle.mileageValue": "{km} km",
        "vehicle.exteriorColour": "Aussenfarbe",
        "vehicle.condition": "Zustand",
        "vehicle.equipment": "Ausstattung",
        "vehicle.condition.new": "Neu",
        "vehicle.condition.used": "Occasion",
        "vehicle.condition.demo": "Vorführwagen",
        "vehicle.condition.tagesz": "Tageszulassung",
        # KAN-1329: the car taken in trade.
        "tradeIn.heading": "Eintauschfahrzeug",
        "tradeIn.description": "Bezeichnung",
        "tradeIn.vin": "VIN",
        "tradeIn.value": "Eintauschwert",
        # KAN-206: the signature lines' labels (Q2 A).
        "signature.buyer": "Käufer",
        "signature.placeAndDate": "Ort, Datum",
        # KAN-1329: the headings of the contract's legal texts.
        "terms.warranty": "Garantie",
        "terms.payment": "Zahlung",
        "terms.title_retention": "Eigentumsvorbehalt",
        "terms.general_terms": "Allgemeine Geschäftsbedingungen (AGB)",
        "handover.date": "Übergabe am",
        "handover.dateTime": "{date}, {time} Uhr",
        "handover.tentative": "{value} (voraussichtlich)",
        "signature.seller": "Verkäufer",
        "priceBuildUp.basePrice": "Grundpreis",
        "priceBuildUp.optionsTotal": "Optionen total",
        "priceBuildUp.vehiclePrice": "Fahrzeugpreis",
        "priceBuildUp.listPrice": "Listenpreis",
        "priceBuildUp.accessoriesTotal": "Zubehör",
        "priceBuildUp.accessoriesSubtotal": "Zubehör total",
        "priceBuildUp.discountAmount": "Rabatt",
        "priceBuildUp.grossPrice": "Verkaufspreis",
        "priceBuildUp.tradeInValue": "Eintauschfahrzeug",
        "priceBuildUp.payable": "Zu bezahlen",
        # {rate} is the dealership's own dealer_settings.vat_rate,
        # formatted by the caller — never a second source of truth for it.
        "priceBuildUp.includedVat": "Enthaltene MWST ({rate}%)",
        # KAN-943, KAN-1329: the leasing figures of a leasing contract or offer.
        "leasing.heading": "Leasing",
        "leasing.downPayment": "Anzahlung",
        "leasing.term": "Laufzeit",
        "leasing.termValue": "{months} Monate",
        "leasing.kmPerYear": "Kilometer pro Jahr",
        "leasing.kmPerYearValue": "{km} km",
    },
    SwissLanguage.FR: {
        "offer.title": "Offre {number}",
        # KAN-1695: a draft's document, printed before the offer has its number.
        "offer.titleWithoutNumber": "Offre",
        "offer.numberFollows": "(numéro à venir)",
        "contract.title": "Contrat de vente {number}",
        "date": "Date",
        "vehicle.heading": "Véhicule",
        # KAN-1329: which car it is, in the words of the Stock and vehicle screens.
        "vehicle.description": "Désignation",
        "vehicle.vin": "VIN",
        "vehicle.stammnummer": "Numéro matricule",
        "vehicle.firstRegistration": "1re mise en circulation",
        "vehicle.mileage": "Kilométrage",
        "vehicle.mileageValue": "{km} km",
        "vehicle.exteriorColour": "Couleur extérieure",
        "vehicle.condition": "État",
        "vehicle.equipment": "Équipement",
        "vehicle.condition.new": "Neuf",
        "vehicle.condition.used": "Occasion",
        "vehicle.condition.demo": "Véhicule de démonstration",
        "vehicle.condition.tagesz": "Immatriculation journalière",
        # KAN-1329: the car taken in trade.
        "tradeIn.heading": "Véhicule de reprise",
        "tradeIn.description": "Désignation",
        "tradeIn.vin": "VIN",
        "tradeIn.value": "Valeur de reprise",
        # KAN-206: the signature lines' labels (Q2 A).
        "signature.buyer": "Acheteur",
        "signature.placeAndDate": "Lieu, date",
        # KAN-1329: the headings of the contract's legal texts.
        "terms.warranty": "Garantie",
        "terms.payment": "Paiement",
        "terms.title_retention": "Réserve de propriété",
        "terms.general_terms": "Conditions générales (CG)",
        "handover.date": "Remise le",
        "handover.dateTime": "{date}, {time}",
        "handover.tentative": "{value} (provisoire)",
        "signature.seller": "Vendeur",
        "priceBuildUp.basePrice": "Prix de base",
        "priceBuildUp.optionsTotal": "Total des options",
        "priceBuildUp.vehiclePrice": "Prix du véhicule",
        "priceBuildUp.listPrice": "Prix catalogue",
        "priceBuildUp.accessoriesTotal": "Accessoires",
        "priceBuildUp.accessoriesSubtotal": "Total des accessoires",
        "priceBuildUp.discountAmount": "Remise",
        "priceBuildUp.grossPrice": "Prix de vente",
        "priceBuildUp.tradeInValue": "Véhicule de reprise",
        "priceBuildUp.payable": "Montant à payer",
        "priceBuildUp.includedVat": "TVA incluse ({rate}%)",
        # KAN-943, KAN-1329: the leasing figures of a leasing contract or offer.
        "leasing.heading": "Leasing",
        "leasing.downPayment": "Acompte",
        "leasing.term": "Durée",
        "leasing.termValue": "{months} mois",
        "leasing.kmPerYear": "Kilomètres par an",
        "leasing.kmPerYearValue": "{km} km",
    },
    SwissLanguage.IT: {
        "offer.title": "Offerta {number}",
        # KAN-1695: a draft's document, printed before the offer has its number.
        "offer.titleWithoutNumber": "Offerta",
        "offer.numberFollows": "(numero in arrivo)",
        "contract.title": "Contratto di vendita {number}",
        "date": "Data",
        "vehicle.heading": "Veicolo",
        # KAN-1329: which car it is, in the words of the Stock and vehicle screens.
        "vehicle.description": "Denominazione",
        "vehicle.vin": "VIN",
        "vehicle.stammnummer": "Numero di matricola",
        "vehicle.firstRegistration": "1a immatricolazione",
        "vehicle.mileage": "Chilometraggio",
        "vehicle.mileageValue": "{km} km",
        "vehicle.exteriorColour": "Colore esterno",
        "vehicle.condition": "Condizione",
        "vehicle.equipment": "Dotazione",
        "vehicle.condition.new": "Nuovo",
        "vehicle.condition.used": "Occasione",
        "vehicle.condition.demo": "Vettura dimostrativa",
        "vehicle.condition.tagesz": "Immatricolazione giornaliera",
        # KAN-1329: the car taken in trade.
        "tradeIn.heading": "Veicolo permutato",
        "tradeIn.description": "Denominazione",
        "tradeIn.vin": "VIN",
        "tradeIn.value": "Valore di permuta",
        # KAN-206: the signature lines' labels (Q2 A).
        "signature.buyer": "Acquirente",
        "signature.placeAndDate": "Luogo, data",
        # KAN-1329: the headings of the contract's legal texts.
        "terms.warranty": "Garanzia",
        "terms.payment": "Pagamento",
        "terms.title_retention": "Riserva di proprietà",
        "terms.general_terms": "Condizioni generali (CG)",
        "handover.date": "Consegna il",
        "handover.dateTime": "{date}, ore {time}",
        "handover.tentative": "{value} (provvisoria)",
        "signature.seller": "Venditore",
        "priceBuildUp.basePrice": "Prezzo base",
        "priceBuildUp.optionsTotal": "Totale opzioni",
        "priceBuildUp.vehiclePrice": "Prezzo del veicolo",
        "priceBuildUp.listPrice": "Prezzo di listino",
        "priceBuildUp.accessoriesTotal": "Accessori",
        "priceBuildUp.accessoriesSubtotal": "Totale accessori",
        "priceBuildUp.discountAmount": "Sconto",
        "priceBuildUp.grossPrice": "Prezzo di vendita",
        "priceBuildUp.tradeInValue": "Veicolo permutato",
        "priceBuildUp.payable": "Importo da pagare",
        "priceBuildUp.includedVat": "IVA inclusa ({rate}%)",
        # KAN-943, KAN-1329: the leasing figures of a leasing contract or offer.
        "leasing.heading": "Leasing",
        "leasing.downPayment": "Acconto",
        "leasing.term": "Durata",
        "leasing.termValue": "{months} mesi",
        "leasing.kmPerYear": "Chilometri all'anno",
        "leasing.kmPerYearValue": "{km} km",
    },
    SwissLanguage.EN: {
        "offer.title": "Offer {number}",
        # KAN-1695: a draft's document, printed before the offer has its number.
        "offer.titleWithoutNumber": "Offer",
        "offer.numberFollows": "(number to follow)",
        "contract.title": "Purchase contract {number}",
        "date": "Date",
        "vehicle.heading": "Vehicle",
        # KAN-1329: which car it is, in the words of the Stock and vehicle screens.
        "vehicle.description": "Description",
        "vehicle.vin": "VIN",
        "vehicle.stammnummer": "Stammnummer",
        "vehicle.firstRegistration": "First registration",
        "vehicle.mileage": "Mileage",
        "vehicle.mileageValue": "{km} km",
        "vehicle.exteriorColour": "Exterior colour",
        "vehicle.condition": "Condition",
        "vehicle.equipment": "Equipment",
        "vehicle.condition.new": "New",
        "vehicle.condition.used": "Used",
        "vehicle.condition.demo": "Demo vehicle",
        "vehicle.condition.tagesz": "Day registration",
        # KAN-1329: the car taken in trade.
        "tradeIn.heading": "Trade-in vehicle",
        "tradeIn.description": "Description",
        "tradeIn.vin": "VIN",
        "tradeIn.value": "Trade-in value",
        # KAN-206: the signature lines' labels (Q2 A).
        "signature.buyer": "Buyer",
        "signature.placeAndDate": "Place, date",
        # KAN-1329: the headings of the contract's legal texts.
        "terms.warranty": "Warranty",
        "terms.payment": "Payment",
        "terms.title_retention": "Reservation of ownership",
        "terms.general_terms": "General terms and conditions",
        "handover.date": "Handover on",
        "handover.dateTime": "{date}, {time}",
        "handover.tentative": "{value} (provisional)",
        "signature.seller": "Seller",
        "priceBuildUp.basePrice": "Base price",
        "priceBuildUp.optionsTotal": "Options total",
        "priceBuildUp.vehiclePrice": "Vehicle price",
        "priceBuildUp.listPrice": "List price",
        "priceBuildUp.accessoriesTotal": "Accessories",
        "priceBuildUp.accessoriesSubtotal": "Accessories total",
        "priceBuildUp.discountAmount": "Discount",
        "priceBuildUp.grossPrice": "Sale price",
        "priceBuildUp.tradeInValue": "Trade-in vehicle",
        "priceBuildUp.payable": "Amount payable",
        "priceBuildUp.includedVat": "VAT included ({rate}%)",
        # KAN-943, KAN-1329: the leasing figures of a leasing contract or offer.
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
    `number=contract.contract_number`, `rate=formatted_vat_rate`). Raises,
    never falls back — a document generated with a missing key is a bug
    to fix before shipping, not a document to send with a placeholder in
    it.
    """

    try:
        template = _STRINGS[language][key]
    except KeyError as exc:
        raise KeyError(f"No document string {key!r} for language {language.value!r}") from exc
    return template.format(**kwargs)
