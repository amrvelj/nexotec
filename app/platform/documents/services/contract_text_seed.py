"""The Kaufvertrag's legal texts (KAN-1329; Anto, 2026-12-22, option A; PRD-Sales
FR-S-15): warranty lines and payment lines, of which the seller picks one each,
the reservation of ownership and the general terms (AGB), which always print —
in all four languages.

The third edition of the seed library (ADR-133): the rows ship in a migration of
their own (`e7b3a91d5c28`, as literals), and
`tests/platform/test_kan1329_contract_texts.py` keeps the two equal.

- **Neutral samples, not legal advice** (FR-A-08, «Vorlage — bitte prüfen»; the
  legal review is A-7): each says what Anto's ruling names and nothing beyond it.
  The Betrieb replaces them with its own wording in Verwaltung › Betrieb › Standardtexte,
  and a contract prints with the samples until it does.
- **The payment lines name no deposit amount.** The line with the agreed amount
  and its due day is HO-03's (KAN-1377), with placeholders of its own.
- **One default per place** (PRD «Standard texts»: one is the default and the user
  picks another): the line a contract prints until its seller picks. A Betrieb
  sets its own default. Swiss spelling, «ss» never «ß»; the generic masculine
  (A-RULE-8).
"""

from app.core.i18n import SwissLanguage
from app.platform.documents.models.standard_text import StandardTextAppliesTo, StandardTextSlot
from app.platform.identity.models.standard_text_delegation import StandardTextCategory
from app.platform.services.standard_text_seed import SeedText

_DE, _FR, _IT, _EN = SwissLanguage.DE, SwissLanguage.FR, SwissLanguage.IT, SwissLanguage.EN


def _seed(
    slot: StandardTextSlot,
    name: str,
    sort_order: int,
    *,
    is_default: bool,
    titles: tuple[str, str, str, str],
    bodies: tuple[str, str, str, str],
) -> SeedText:
    """One contract text, its titles and bodies in the order DE, FR, IT, EN."""

    languages = (_DE, _FR, _IT, _EN)
    return SeedText(
        code=f"contract.{slot.value}.{name}",
        category=StandardTextCategory.DOCUMENT,
        applies_to=StandardTextAppliesTo.CONTRACT,
        slot=slot,
        sort_order=sort_order,
        titles=dict(zip(languages, titles, strict=True)),
        bodies=dict(zip(languages, bodies, strict=True)),
        is_default=is_default,
    )


CONTRACT_SEED_TEXTS: tuple[SeedText, ...] = (
    _seed(
        StandardTextSlot.WARRANTY,
        "without_warranty",
        10,
        is_default=True,
        titles=(
            "Ab Platz, ohne Garantie",
            "Départ garage, sans garantie",
            "Franco garage, senza garanzia",
            "From our premises, without warranty",
        ),
        bodies=(
            "Das Fahrzeug wird ab Platz und ohne Garantie verkauft.",
            "Le véhicule est vendu départ garage et sans garantie.",
            "Il veicolo è venduto franco garage e senza garanzia.",
            "The vehicle is sold from our premises, without warranty.",
        ),
    ),
    _seed(
        StandardTextSlot.WARRANTY,
        "twelve_months",
        20,
        is_default=False,
        titles=("12 Monate Garantie", "12 mois de garantie", "12 mesi di garanzia", "12 months' warranty"),
        bodies=(
            "Auf das Fahrzeug gewähren wir 12 Monate Garantie gemäss den beiliegenden Bedingungen.",
            "Le véhicule bénéficie d'une garantie de 12 mois selon les conditions ci-jointes.",
            "Il veicolo beneficia di una garanzia di 12 mesi secondo le condizioni allegate.",
            "The vehicle comes with a 12-month warranty under the enclosed conditions.",
        ),
    ),
    _seed(
        StandardTextSlot.WARRANTY,
        "manufacturer",
        30,
        is_default=False,
        titles=("Werksgarantie", "Garantie d'usine", "Garanzia di fabbrica", "Manufacturer's warranty"),
        bodies=(
            ("Für das Fahrzeug gilt die Werksgarantie bis zu dem Tag, der in den Garantieunterlagen des "
            "Herstellers steht."),
            ("Le véhicule bénéficie de la garantie d'usine jusqu'à la date indiquée dans les documents de "
            "garantie du constructeur."),
            ("Per il veicolo vale la garanzia di fabbrica fino alla data indicata nei documenti di garanzia "
            "del costruttore."),
            ("The vehicle is covered by the manufacturer's warranty until the date stated in the manufacturer's "
            "warranty documents."),
        ),
    ),
    _seed(
        StandardTextSlot.PAYMENT,
        "at_handover",
        10,
        is_default=True,
        titles=("Bei Übergabe", "À la remise", "Alla consegna", "At handover"),
        bodies=(
            "Der zu bezahlende Betrag ist bei der Übergabe des Fahrzeugs fällig.",
            "Le montant à payer est dû à la remise du véhicule.",
            "L'importo da pagare è dovuto alla consegna del veicolo.",
            "The amount payable is due when the vehicle is handed over.",
        ),
    ),
    _seed(
        StandardTextSlot.PAYMENT,
        "transfer_before_handover",
        20,
        is_default=False,
        titles=(
            "Überweisung vor der Übergabe",
            "Virement avant la remise",
            "Bonifico prima della consegna",
            "Bank transfer before handover",
        ),
        bodies=(
            "Der zu bezahlende Betrag ist vor der Übergabe des Fahrzeugs auf unser Konto zu überweisen.",
            "Le montant à payer doit être viré sur notre compte avant la remise du véhicule.",
            "L'importo da pagare va versato sul nostro conto prima della consegna del veicolo.",
            "The amount payable is to be transferred to our account before the vehicle is handed over.",
        ),
    ),
    _seed(
        StandardTextSlot.PAYMENT,
        "deposit_and_rest",
        30,
        is_default=False,
        titles=(
            "Anzahlung bei Unterzeichnung, Rest bei Übergabe",
            "Acompte à la signature, solde à la remise",
            "Acconto alla firma, saldo alla consegna",
            "Deposit at signing, balance at handover",
        ),
        bodies=(
            ("Bei der Unterzeichnung dieses Vertrags ist eine Anzahlung zu leisten, der Restbetrag ist bei der "
            "Übergabe des Fahrzeugs fällig."),
            "Un acompte est à verser à la signature du présent contrat, le solde est dû à la remise du véhicule.",
            "Alla firma del presente contratto va versato un acconto, il saldo è dovuto alla consegna del veicolo.",
            "A deposit is payable when this contract is signed; the balance is due when the vehicle is handed over.",
        ),
    ),
    _seed(
        StandardTextSlot.TITLE_RETENTION,
        "standard",
        10,
        is_default=True,
        titles=("Eigentumsvorbehalt", "Réserve de propriété", "Riserva di proprietà", "Reservation of ownership"),
        bodies=(
            "Das Fahrzeug bleibt bis zur vollständigen Bezahlung Eigentum von {{dealership.name}}.",
            "Le véhicule reste la propriété de {{dealership.name}} jusqu'au paiement intégral.",
            "Il veicolo resta di proprietà di {{dealership.name}} fino al pagamento integrale.",
            "The vehicle remains the property of {{dealership.name}} until it has been paid for in full.",
        ),
    ),
    _seed(
        StandardTextSlot.GENERAL_TERMS,
        "standard",
        10,
        is_default=True,
        titles=(
            "Allgemeine Geschäftsbedingungen (AGB)",
            "Conditions générales (CG)",
            "Condizioni generali (CG)",
            "General terms and conditions",
        ),
        bodies=(
            ("Es gelten die Allgemeinen Geschäftsbedingungen (AGB) von {{dealership.name}} in der bei der "
            "Unterzeichnung gültigen Fassung."),
            ("Les conditions générales (CG) de {{dealership.name}} s'appliquent dans leur version en vigueur à la "
            "signature."),
            "Si applicano le condizioni generali (CG) di {{dealership.name}} nella versione in vigore alla firma.",
            "The general terms and conditions of {{dealership.name}} apply in the version in force at signing.",
        ),
    ),
)
