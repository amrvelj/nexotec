"""KAN-1329 slice B: the Kaufvertrag's four legal texts in the standard-text library.

- `standard_text.slot` gains `warranty`, `payment`, `title_retention` and `general_terms`,
  the contract's places for them (Anto, 2026-12-22, option A; PRD-Sales FR-S-15). The CHECK is
  replaced with the full list (tests/test_migrated_enum_checks.py).
- Eight platform seeds × four languages: three warranty lines, three payment lines, the
  reservation of ownership and the general terms — the third edition of the seed library
  (`app/platform/documents/services/contract_text_seed.py`), written out here as literals
  (ADR-133) and kept equal to it by tests/platform/test_kan1329_contract_texts.py.

Downgrade refuses while a Betrieb holds a text of its own in one of the four places — deleting
it would lose the dealer's wording; then it deletes the seeds and restores the CHECK.

Revision ID: e7b3a91d5c28
Revises: c8e4f1a2b7d9
Create Date: 2026-12-25 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import context, op
from app.core.base import utcnow
from app.core.uuid7 import uuid7

# revision identifiers, used by Alembic.
revision: str = "e7b3a91d5c28"
down_revision: str | Sequence[str] | None = "c8e4f1a2b7d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen at this revision, in enum order (enum_check_condition's wording).
_SLOTS_BEFORE = ("header", "intro", "body", "footer", "terms", "closing")
_NEW_SLOTS = ("warranty", "payment", "title_retention", "general_terms")
_SLOTS = (*_SLOTS_BEFORE, *_NEW_SLOTS)

# (code, slot, sort_order, is_default, language, title, body)
SEED_ROWS: tuple[tuple[str, str, int, bool, str, str, str], ...] = (
    (
        "contract.warranty.without_warranty",
        "warranty",
        10,
        True,
        "de",
        "Ab Platz, ohne Garantie",
        "Das Fahrzeug wird ab Platz und ohne Garantie verkauft.",
    ),
    (
        "contract.warranty.without_warranty",
        "warranty",
        10,
        True,
        "fr",
        "Départ garage, sans garantie",
        "Le véhicule est vendu départ garage et sans garantie.",
    ),
    (
        "contract.warranty.without_warranty",
        "warranty",
        10,
        True,
        "it",
        "Franco garage, senza garanzia",
        "Il veicolo è venduto franco garage e senza garanzia.",
    ),
    (
        "contract.warranty.without_warranty",
        "warranty",
        10,
        True,
        "en",
        "From our premises, without warranty",
        "The vehicle is sold from our premises, without warranty.",
    ),
    (
        "contract.warranty.twelve_months",
        "warranty",
        20,
        False,
        "de",
        "12 Monate Garantie",
        "Auf das Fahrzeug gewähren wir 12 Monate Garantie gemäss den beiliegenden Bedingungen.",
    ),
    (
        "contract.warranty.twelve_months",
        "warranty",
        20,
        False,
        "fr",
        "12 mois de garantie",
        "Le véhicule bénéficie d'une garantie de 12 mois selon les conditions ci-jointes.",
    ),
    (
        "contract.warranty.twelve_months",
        "warranty",
        20,
        False,
        "it",
        "12 mesi di garanzia",
        "Il veicolo beneficia di una garanzia di 12 mesi secondo le condizioni allegate.",
    ),
    (
        "contract.warranty.twelve_months",
        "warranty",
        20,
        False,
        "en",
        "12 months' warranty",
        "The vehicle comes with a 12-month warranty under the enclosed conditions.",
    ),
    (
        "contract.warranty.manufacturer",
        "warranty",
        30,
        False,
        "de",
        "Werksgarantie",
        "Für das Fahrzeug gilt die Werksgarantie bis zu dem Tag, der in den Garantieunterlagen des Herstellers steht.",
    ),
    (
        "contract.warranty.manufacturer",
        "warranty",
        30,
        False,
        "fr",
        "Garantie d'usine",
        "Le véhicule bénéficie de la garantie d'usine jusqu'à la date indiquée dans les documents de garantie du constructeur.",
    ),
    (
        "contract.warranty.manufacturer",
        "warranty",
        30,
        False,
        "it",
        "Garanzia di fabbrica",
        "Per il veicolo vale la garanzia di fabbrica fino alla data indicata nei documenti di garanzia del costruttore.",
    ),
    (
        "contract.warranty.manufacturer",
        "warranty",
        30,
        False,
        "en",
        "Manufacturer's warranty",
        "The vehicle is covered by the manufacturer's warranty until the date stated in the manufacturer's warranty documents.",
    ),
    (
        "contract.payment.at_handover",
        "payment",
        10,
        True,
        "de",
        "Bei Übergabe",
        "Der zu bezahlende Betrag ist bei der Übergabe des Fahrzeugs fällig.",
    ),
    (
        "contract.payment.at_handover",
        "payment",
        10,
        True,
        "fr",
        "À la remise",
        "Le montant à payer est dû à la remise du véhicule.",
    ),
    (
        "contract.payment.at_handover",
        "payment",
        10,
        True,
        "it",
        "Alla consegna",
        "L'importo da pagare è dovuto alla consegna del veicolo.",
    ),
    (
        "contract.payment.at_handover",
        "payment",
        10,
        True,
        "en",
        "At handover",
        "The amount payable is due when the vehicle is handed over.",
    ),
    (
        "contract.payment.transfer_before_handover",
        "payment",
        20,
        False,
        "de",
        "Überweisung vor der Übergabe",
        "Der zu bezahlende Betrag ist vor der Übergabe des Fahrzeugs auf unser Konto zu überweisen.",
    ),
    (
        "contract.payment.transfer_before_handover",
        "payment",
        20,
        False,
        "fr",
        "Virement avant la remise",
        "Le montant à payer doit être viré sur notre compte avant la remise du véhicule.",
    ),
    (
        "contract.payment.transfer_before_handover",
        "payment",
        20,
        False,
        "it",
        "Bonifico prima della consegna",
        "L'importo da pagare va versato sul nostro conto prima della consegna del veicolo.",
    ),
    (
        "contract.payment.transfer_before_handover",
        "payment",
        20,
        False,
        "en",
        "Bank transfer before handover",
        "The amount payable is to be transferred to our account before the vehicle is handed over.",
    ),
    (
        "contract.payment.deposit_and_rest",
        "payment",
        30,
        False,
        "de",
        "Anzahlung bei Unterzeichnung, Rest bei Übergabe",
        "Bei der Unterzeichnung dieses Vertrags ist eine Anzahlung zu leisten, der Restbetrag ist bei der Übergabe des Fahrzeugs fällig.",
    ),
    (
        "contract.payment.deposit_and_rest",
        "payment",
        30,
        False,
        "fr",
        "Acompte à la signature, solde à la remise",
        "Un acompte est à verser à la signature du présent contrat, le solde est dû à la remise du véhicule.",
    ),
    (
        "contract.payment.deposit_and_rest",
        "payment",
        30,
        False,
        "it",
        "Acconto alla firma, saldo alla consegna",
        "Alla firma del presente contratto va versato un acconto, il saldo è dovuto alla consegna del veicolo.",
    ),
    (
        "contract.payment.deposit_and_rest",
        "payment",
        30,
        False,
        "en",
        "Deposit at signing, balance at handover",
        "A deposit is payable when this contract is signed; the balance is due when the vehicle is handed over.",
    ),
    (
        "contract.title_retention.standard",
        "title_retention",
        10,
        True,
        "de",
        "Eigentumsvorbehalt",
        "Das Fahrzeug bleibt bis zur vollständigen Bezahlung Eigentum von {{dealership.name}}.",
    ),
    (
        "contract.title_retention.standard",
        "title_retention",
        10,
        True,
        "fr",
        "Réserve de propriété",
        "Le véhicule reste la propriété de {{dealership.name}} jusqu'au paiement intégral.",
    ),
    (
        "contract.title_retention.standard",
        "title_retention",
        10,
        True,
        "it",
        "Riserva di proprietà",
        "Il veicolo resta di proprietà di {{dealership.name}} fino al pagamento integrale.",
    ),
    (
        "contract.title_retention.standard",
        "title_retention",
        10,
        True,
        "en",
        "Reservation of ownership",
        "The vehicle remains the property of {{dealership.name}} until it has been paid for in full.",
    ),
    (
        "contract.general_terms.standard",
        "general_terms",
        10,
        True,
        "de",
        "Allgemeine Geschäftsbedingungen (AGB)",
        "Es gelten die Allgemeinen Geschäftsbedingungen (AGB) von {{dealership.name}} in der bei der Unterzeichnung gültigen Fassung.",
    ),
    (
        "contract.general_terms.standard",
        "general_terms",
        10,
        True,
        "fr",
        "Conditions générales (CG)",
        "Les conditions générales (CG) de {{dealership.name}} s'appliquent dans leur version en vigueur à la signature.",
    ),
    (
        "contract.general_terms.standard",
        "general_terms",
        10,
        True,
        "it",
        "Condizioni generali (CG)",
        "Si applicano le condizioni generali (CG) di {{dealership.name}} nella versione in vigore alla firma.",
    ),
    (
        "contract.general_terms.standard",
        "general_terms",
        10,
        True,
        "en",
        "General terms and conditions",
        "The general terms and conditions of {{dealership.name}} apply in the version in force at signing.",
    ),
)
SEED_CODES = tuple(dict.fromkeys(row[0] for row in SEED_ROWS))


def _in(values: tuple[str, ...]) -> str:
    return "(" + ", ".join(f"'{v}'" for v in values) + ")"


def _replace_slots(values: tuple[str, ...]) -> None:
    op.drop_constraint("ck_standard_text_slot_enum", "standard_text", type_="check")
    op.create_check_constraint("ck_standard_text_slot_enum", "standard_text", f'"slot" IN {_in(values)}')


_standard_text = sa.table(
    "standard_text",
    sa.column("id", sa.Uuid()),
    sa.column("dealership_id", sa.Uuid()),
    sa.column("location_id", sa.Uuid()),
    sa.column("scope", sa.String()),
    sa.column("code", sa.String()),
    sa.column("category", sa.String()),
    sa.column("applies_to", sa.String()),
    sa.column("slot", sa.String()),
    sa.column("language", sa.String()),
    sa.column("title", sa.String()),
    sa.column("body", sa.Text()),
    sa.column("source", sa.String()),
    sa.column("overridden_from_id", sa.Uuid()),
    sa.column("overridden_seed_version", sa.Integer()),
    sa.column("is_default", sa.Boolean()),
    sa.column("active", sa.Boolean()),
    sa.column("sort_order", sa.Integer()),
    sa.column("template_approved", sa.Boolean()),
    sa.column("provider_template_id", sa.String()),
    sa.column("version", sa.Integer()),
    sa.column("created_at", sa.DateTime(timezone=True)),
    sa.column("updated_at", sa.DateTime(timezone=True)),
    sa.column("created_by", sa.Uuid()),
    sa.column("updated_by", sa.Uuid()),
)


def upgrade() -> None:
    _replace_slots(_SLOTS)
    now = utcnow()
    op.bulk_insert(
        _standard_text,
        [
            {
                "id": uuid7(),
                "dealership_id": None,
                "location_id": None,
                "scope": "dealership",
                "code": code,
                "category": "document",
                "applies_to": "contract",
                "slot": slot,
                "language": language,
                "title": title,
                "body": body,
                "source": "platform_seed",
                "overridden_from_id": None,
                "overridden_seed_version": None,
                "is_default": is_default,
                "active": True,
                "sort_order": sort_order,
                "template_approved": False,
                "provider_template_id": None,
                "version": 1,
                "created_at": now,
                "updated_at": now,
                "created_by": None,
                "updated_by": None,
            }
            for code, slot, sort_order, is_default, language, title, body in SEED_ROWS
        ],
    )


def downgrade() -> None:
    if context.is_offline_mode():
        op.execute("-- the check for dealer texts in these places skipped: it reads rows and needs a live database")
    else:
        held = (
            op.get_bind()
            .execute(
                sa.text(
                    f"SELECT count(*) FROM standard_text WHERE dealership_id IS NOT NULL AND slot IN {_in(_NEW_SLOTS)}"
                )
            )
            .scalar_one()
        )
        if held:
            raise RuntimeError(
                f"{held} dealer standard text(s) are warranty, payment, reservation-of-ownership or general terms of "
                "the contract (KAN-1329); delete them first (they are the dealer's wording)."
            )
    op.execute(f"DELETE FROM standard_text WHERE dealership_id IS NULL AND code IN {_in(SEED_CODES)}")
    _replace_slots(_SLOTS_BEFORE)
