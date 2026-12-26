"""The Kaufvertrag's legal texts (KAN-1329; Anto, 2026-12-22, option A; PRD-Sales FR-S-15;
ADR-437).

Four texts, all the Betrieb's standard texts (Verwaltung › Betrieb › Standardtexte, A-RULE-0; Nexotec ships
neutral samples): the seller picks one **warranty** line and one **payment** line from the Betrieb's
short lists; the **reservation of ownership** and the **general terms** always print.

- The contract row holds the seller's pick as a `code` and nothing else (no wording: ADR-051). No
  pick means the Betrieb's default line, read when the contract is printed or signed.
- **Signing freezes the wording** in the contract's confirmed version (`SalesContractVersion.terms`),
  in the language of the contract. A signed contract prints those words from then on, whatever
  the Betrieb changes later. A contract signed before these texts existed holds none and prints
  none: a term nobody signed is never added.
- A picked line the Betrieb has since switched off or deleted refuses the print and the signing by
  reason (`contract_text_unavailable`); another line is never printed in its place.
- The reservation of ownership and the general terms are **always** on the contract (Anto): the
  library refuses to switch either off (KAN-1670), and a Betrieb that has no default text for one
  of them all the same can neither print nor sign a pending contract (`contract_text_missing`). A
  warranty or payment place without any line prints nothing.
"""

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.i18n import SwissLanguage
from app.platform.public import (
    Placeholder,
    StandardTextAppliesTo,
    StandardTextCategory,
    StandardTextChoice,
    StandardTextSlot,
    list_standard_text_choices,
    render_standard_text,
)
from app.sales.models.contract import ContractStatus, SalesContract
from app.sales.models.version import SalesContractVersion, VersionKind
from app.sales.services.document_basics import document_language, printed_day

# The order they print in, each with the contract column that holds the seller's pick (None: a
# fixed text, nothing to pick).
CONTRACT_TERM_SLOTS: tuple[tuple[StandardTextSlot, str | None], ...] = (
    (StandardTextSlot.WARRANTY, "warranty_text_code"),
    (StandardTextSlot.PAYMENT, "payment_text_code"),
    (StandardTextSlot.TITLE_RETENTION, None),
    (StandardTextSlot.GENERAL_TERMS, None),
)
# The Betrieb has no text for a place every contract states (409).
CONTRACT_TEXT_MISSING = "contract_text_missing"
CHOICE_FIELDS = frozenset(column for _slot, column in CONTRACT_TERM_SLOTS if column is not None)

# {slot: {"code", "language", "text"}} — what `SalesContractVersion.terms` holds.
FrozenTerms = dict[str, dict[str, str]]


@dataclass(frozen=True)
class ContractTerm:
    """One of the four places as the contract page shows it."""

    slot: StandardTextSlot
    # What prints (or was signed): None when the place prints nothing, or cannot print.
    code: str | None
    text: str | None
    # The seller's own pick; None is «the Betrieb's default».
    chosen_code: str | None = None
    # The picked line is no longer in the Betrieb's list: choose again.
    chosen_unavailable: bool = False
    choices: list[StandardTextChoice] = field(default_factory=list)


def contract_text_values(contract: SalesContract, *, at: dt.datetime | None = None) -> dict[str, str | None]:
    """The facts Sales supplies to the contract's standard texts — the same the offer
    supplies, the contract's own, dated `at` (now unless given). Platform fills the Betrieb's name
    and phone itself."""

    return {
        Placeholder.DOCUMENT_NUMBER.value: contract.contract_number,
        Placeholder.DOCUMENT_DATE.value: printed_day(at),
        Placeholder.VEHICLE_MAKE_MODEL.value: contract.vehicle_label,
        Placeholder.USER_FULL_NAME.value: contract.owner_label,
    }


def _language(db: Session, contract: SalesContract) -> SwissLanguage:
    return document_language(db, tenant_id=contract.tenant_id, contact_language=contract.contact_language)


def _choices(db: Session, contract: SalesContract, slot: StandardTextSlot) -> list[StandardTextChoice]:
    return list_standard_text_choices(
        db,
        dealership_id=contract.tenant_id,
        category=StandardTextCategory.DOCUMENT,
        applies_to=StandardTextAppliesTo.CONTRACT,
        slot=slot,
        language=_language(db, contract),
        values=contract_text_values(contract),
    )


def apply_choices(db: Session, *, contract: SalesContract, changes: dict[str, Any]) -> None:
    """Takes the seller's picks out of a PATCH and sets them; null goes back to the Betrieb's
    default. A code that is not in the Betrieb's list for that place is 422
    `contract_text_unknown`. The caller holds the editability rules and commits."""

    for slot, column in CONTRACT_TERM_SLOTS:
        if column is None or column not in changes:
            continue
        code = changes.pop(column)
        if code is not None and all(choice.code != code for choice in _choices(db, contract, slot)):
            raise UnprocessableEntityError(
                f"The business has no {slot.value} text {code!r} for a contract.",
                details={"reason": "contract_text_unknown", "slot": slot.value, "code": code},
            )
        setattr(contract, column, code)


def _render(db: Session, contract: SalesContract, *, at: dt.datetime | None) -> FrozenTerms:
    language, values = _language(db, contract), contract_text_values(contract, at=at)
    terms: FrozenTerms = {}
    for slot, column in CONTRACT_TERM_SLOTS:
        code = getattr(contract, column) if column is not None else None
        rendered = render_standard_text(
            db,
            dealership_id=contract.tenant_id,
            category=StandardTextCategory.DOCUMENT,
            applies_to=StandardTextAppliesTo.CONTRACT,
            slot=slot,
            language=language,
            values=values,
            code=code,
        )
        if rendered is None and code is not None:
            raise ConflictError(
                f"The {slot.value} text chosen for contract {contract.contract_number} is no longer in the "
                f"business's list. Choose another one.",
                details={"reason": "contract_text_unavailable", "slot": slot.value, "code": code},
            )
        if rendered is None and column is None:
            raise ConflictError(
                f"The business has no {slot.value} text, and contract {contract.contract_number} must state one.",
                details={"reason": CONTRACT_TEXT_MISSING, "slot": slot.value},
            )
        if rendered is not None:
            terms[slot.value] = {"code": rendered.code, "language": rendered.language.value, "text": rendered.text}
    return terms


def _signed_terms(db: Session, contract: SalesContract) -> FrozenTerms:
    return (
        db.scalar(
            select(SalesContractVersion.terms).where(
                SalesContractVersion.tenant_id == contract.tenant_id,
                SalesContractVersion.contract_id == contract.id,
                SalesContractVersion.kind == VersionKind.CONFIRMED,
            )
        )
        or {}
    )


def terms_of(db: Session, contract: SalesContract, *, at: dt.datetime | None = None) -> FrozenTerms:
    """The texts the contract states: rendered now while it is pending, the signed words after.
    `at` is the moment a rendered `{{document.date}}` names, now unless given."""

    return _render(db, contract, at=at) if contract.status == ContractStatus.PENDING else _signed_terms(db, contract)


def printed_terms(terms: Mapping[str, Mapping[str, str]]) -> list[tuple[StandardTextSlot, str]]:
    """The texts in the order a contract prints them."""

    return [(slot, terms[slot.value]["text"]) for slot, _column in CONTRACT_TERM_SLOTS if slot.value in terms]


def read_terms(db: Session, *, contract: SalesContract) -> list[ContractTerm]:
    """The four places for the contract page: a pending contract's lists with what would print
    now, any other contract's signed words. Never refuses — a line that cannot print has no text."""

    if contract.status != ContractStatus.PENDING:
        signed = _signed_terms(db, contract)
        return [
            ContractTerm(slot=slot, code=signed[slot.value]["code"], text=signed[slot.value]["text"])
            for slot, _column in CONTRACT_TERM_SLOTS
            if slot.value in signed
        ]
    terms = []
    for slot, column in CONTRACT_TERM_SLOTS:
        chosen: str | None = getattr(contract, column) if column is not None else None
        choices = _choices(db, contract, slot)
        printing = next((c for c in choices if (c.code == chosen if chosen is not None else c.is_default)), None)
        terms.append(
            ContractTerm(
                slot=slot,
                code=printing.code if printing is not None else None,
                text=printing.text if printing is not None else None,
                chosen_code=chosen,
                chosen_unavailable=chosen is not None and printing is None,
                choices=choices,
            )
        )
    return terms
